"""Accounts for hiApp: register, admin approval, login sessions.

The first account registered becomes the admin and can log in at once; it needs the one-time
setup code the server prints at start, so a stranger who finds the page first cannot take it.
Every later account waits until an admin approves it. Users and login sessions live in one JSON file, so a restart keeps
people logged in. Passwords are stored as scrypt hashes; session ids only as SHA-256 digests.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

COOKIE = "hiapp_session"
#: A login lasts this long without being used again (seconds).
SESSION_TTL = 30 * 24 * 3600
#: This many failed logins for one name within FAIL_WINDOW seconds lock that name out for the
#: rest of the window.
MAX_FAILS = 5
FAIL_WINDOW = 300.0

NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
MIN_PASSWORD = 8
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}


class AuthError(Exception):
    """A request the store refuses.

    ``status`` is the HTTP status to answer with, ``code`` a stable machine-readable key the
    front end translates, ``params`` the values its message is filled with (the JSON ``args``).
    """

    def __init__(self, status: int, code: str, message: str, **params):
        super().__init__(message)
        self.status = status
        self.code = code
        self.params = params


def _hash_password(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT).hex()


def _digest(sid: str) -> str:
    return hashlib.sha256(sid.encode()).hexdigest()


class UserStore:
    """Accounts and login sessions, kept in ``path`` (created on first write, mode 0600)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._fails: Dict[str, List[float]] = {}
        self._data = {"users": {}, "sessions": {}}
        #: Needed to register the first account (the admin); printed by the CLI.
        self.setup_code = secrets.token_hex(4)
        if self.path.exists():
            self._data = json.loads(self.path.read_text())
            self._data.setdefault("users", {})
            self._data.setdefault("sessions", {})

    # ------------------------------------------------------------- storage

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self._data, f, indent=1)
        os.replace(tmp, self.path)

    @property
    def has_users(self) -> bool:
        return bool(self._data["users"])

    # ------------------------------------------------------------- accounts

    def register(self, name: str, password: str, setup_code: str = "") -> dict:
        """Add an account. The first one (needs ``setup_code``) is an approved admin; later ones
        wait for approval."""
        if not NAME_RE.match(name or ""):
            raise AuthError(400, "bad_name", "Username: 1 to 32 letters, digits, or _ . -")
        if len(password or "") < MIN_PASSWORD:
            raise AuthError(400, "short_password",
                            f"Password must be at least {MIN_PASSWORD} characters",
                            min=MIN_PASSWORD)
        salt = secrets.token_bytes(16)
        hashed = _hash_password(password, salt)
        with self._lock:
            users = self._data["users"]
            if name.lower() in (u.lower() for u in users):
                raise AuthError(409, "name_taken", "That username is taken")
            first = not users
            if first and not hmac.compare_digest(setup_code or "", self.setup_code):
                raise AuthError(403, "setup_code", "The first account is the admin; enter the setup "
                                "code printed in the server terminal")
            users[name] = {"salt": salt.hex(), "hash": hashed, "admin": first,
                           "approved": first, "created": time.time()}
            self._save()
            return self.public(name)

    def public(self, name: str) -> dict:
        u = self._data["users"][name]
        return {"name": name, "admin": u["admin"], "approved": u["approved"],
                "created": u["created"]}

    def users(self) -> List[dict]:
        with self._lock:
            return [self.public(n) for n in self._data["users"]]

    def approve(self, name: str) -> dict:
        with self._lock:
            if name not in self._data["users"]:
                raise AuthError(404, "no_user", "No such user")
            self._data["users"][name]["approved"] = True
            self._save()
            return self.public(name)

    def delete(self, name: str, by: str) -> None:
        with self._lock:
            if name not in self._data["users"]:
                raise AuthError(404, "no_user", "No such user")
            if name == by:
                raise AuthError(400, "delete_self", "You can't delete yourself")
            del self._data["users"][name]
            self._data["sessions"] = {k: v for k, v in self._data["sessions"].items()
                                      if v["user"] != name}
            self._save()

    # ------------------------------------------------------------- sessions

    def login(self, name: str, password: str) -> str:
        """Check the password; return a new session id for the cookie."""
        now = time.time()
        key = (name or "").lower()
        with self._lock:
            fails = [t for t in self._fails.get(key, []) if now - t < FAIL_WINDOW]
            self._fails[key] = fails
            if len(fails) >= MAX_FAILS:
                raise AuthError(429, "rate_limited",
                                "Too many failed attempts; try again in a few minutes")
            u = self._data["users"].get(name)
        # Hash even for an unknown name, so the answer time does not tell which names exist.
        salt = bytes.fromhex(u["salt"]) if u else b"\0" * 16
        ok = hmac.compare_digest(_hash_password(password or "", salt), u["hash"] if u else "")
        if not ok or u is None:
            with self._lock:
                self._fails.setdefault(key, []).append(now)
            raise AuthError(401, "bad_login", "Wrong username or password")
        if not u["approved"]:
            raise AuthError(403, "pending", "This account is waiting for admin approval")
        sid = secrets.token_urlsafe(32)
        with self._lock:
            self._fails.pop(key, None)
            sessions = self._data["sessions"]
            for k in [k for k, v in sessions.items() if now - v["seen"] > SESSION_TTL]:
                del sessions[k]
            sessions[_digest(sid)] = {"user": name, "seen": now}
            self._save()
        return sid

    def user_for(self, sid: Optional[str]) -> Optional[dict]:
        """The approved user a session id belongs to, or None."""
        if not sid:
            return None
        now = time.time()
        with self._lock:
            s = self._data["sessions"].get(_digest(sid))
            if s is None or now - s["seen"] > SESSION_TTL:
                return None
            u = self._data["users"].get(s["user"])
            if u is None or not u["approved"]:
                return None
            if now - s["seen"] > 3600:  # refresh the expiry, but not on every request
                s["seen"] = now
                self._save()
            return self.public(s["user"])

    def logout(self, sid: Optional[str]) -> None:
        if not sid:
            return
        with self._lock:
            if self._data["sessions"].pop(_digest(sid), None) is not None:
                self._save()
