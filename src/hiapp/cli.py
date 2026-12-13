"""``hiapp``: start the web app."""

from __future__ import annotations

import os

# numpy's madvise(MADV_HUGEPAGE) on big arrays can trigger transparent-huge-page compaction
# that stalls the control loop for > 20 ms while recordings are saved. Must be set before numpy
# is first imported; set NUMPY_MADVISE_HUGEPAGE=1 yourself to keep numpy's default.
os.environ.setdefault("NUMPY_MADVISE_HUGEPAGE", "0")

import argparse  # noqa: E402
import socket  # noqa: E402
import webbrowser  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import List, Optional, Tuple  # noqa: E402

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
ALL_HOSTS = ("0.0.0.0", "::")
#: Pages ``--page`` can open: the web UI's ``data-page`` names.
PAGES = ("overview", "motion", "info", "cameras", "joints", "skills", "log")


def lan_address() -> Optional[str]:
    """This machine's address on the network its default route uses (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


def loopback_url(host: str, port: int) -> str:
    """The address another process on this machine reaches a server listening on ``host`` at.

    A wildcard maps to the loopback of its family (``0.0.0.0`` to ``127.0.0.1``, ``::`` to
    ``::1``); one specific address is used as is. IPv6 addresses go in brackets.
    """
    local = {"0.0.0.0": "127.0.0.1", "localhost": "127.0.0.1", "::": "::1"}.get(host, host)
    return f"http://[{local}]:{port}" if ":" in local else f"http://{local}:{port}"


def data_home() -> Path:
    """hiApp's data folder: ``$HIAPP_HOME``, else ``~/.cache/hiapp``."""
    env = os.environ.get("HIAPP_HOME")
    return Path(env).expanduser() if env else Path.home() / ".cache" / "hiapp"


#: Where the accounts file was before 0.0.6; still used when the new default does not exist.
OLD_USERS = Path("~/.hiapp/users.json")


def users_file(explicit: Optional[Path]) -> Tuple[Path, str]:
    """The accounts file to use, and a note to print (``""`` when there is none).

    ``--users`` wins. Otherwise ``data_home()/users.json``; when that does not exist yet but
    the old ``~/.hiapp/users.json`` does, the old file is kept so its accounts still work.
    """
    if explicit is not None:
        return explicit, ""
    new = data_home() / "users.json"
    old = OLD_USERS.expanduser()
    if not new.exists() and old.is_file():
        return old, (f"hiApp accounts: using the old file {old}; the default is now {new} "
                     "(move it there, or pass --users)")
    return new, ""


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hiapp", description="An app for hi-Series agentic robot software stacks."
    )
    parser.add_argument("--config", help="Connect to this robot config at start "
                        "(a built-in name such as unitree_g1_mujoco, or a file).")
    parser.add_argument("--mode", default="sim", choices=("sim", "view", "control"),
                        help="How to connect with --config (default: sim).")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Address to listen on (default: this machine only).")
    parser.add_argument("--port", type=int, default=8600)
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser.")
    parser.add_argument("--page", choices=PAGES,
                        help="Page the browser opens on (default: overview).")
    parser.add_argument("--login", action="store_true",
                        help="Require an account even on this machine only (use behind a tunnel). "
                        "Listening on any other address always requires one.")
    parser.add_argument("--users", type=Path, default=None,
                        help="Accounts file (default: $HIAPP_HOME/users.json, "
                        "$HIAPP_HOME defaulting to ~/.cache/hiapp).")
    # The Data page and its visualizer are not documented yet (unverified): hidden from --help.
    # --data: a directory of recorded datasets, one per subdirectory (env HIAPP_DATA).
    # --viz: a dataset visualizer build to run behind /viz (env HIAPP_VIZ).
    parser.add_argument("--data", type=Path, default=os.environ.get("HIAPP_DATA") or None,
                        help=argparse.SUPPRESS)
    parser.add_argument("--viz", type=Path, default=os.environ.get("HIAPP_VIZ") or None,
                        help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.data is not None and not args.data.expanduser().is_dir():
        parser.error(f"--data {args.data}: not a directory")

    import uvicorn

    from hiapp.auth import UserStore
    from hiapp.datasets import DataRoot
    from hiapp.server import create_app
    from hiapp.session import Session
    from hiapp.viz import Visualizer

    # Anyone who can open the page can move the robot: off this machine, ask for an account.
    users = None
    if args.login or args.host not in LOCAL_HOSTS:
        args.users, note = users_file(args.users)
        if note:
            print(note)
        users = UserStore(args.users)
    data = DataRoot(args.data) if args.data is not None else None
    # The visualizer's server reads dataset files from this server over loopback (or, when it
    # listens on one other address only, there).
    visualizer = (Visualizer(args.viz, loopback_url(args.host, args.port) + "/datasets")
                  if args.viz is not None else None)
    app = create_app(users=users, data=data, visualizer=visualizer)
    if args.config:
        from hiapp import motion
        from hiapp.server import _config_ref, _motion_index

        s = Session(_config_ref(args.config), args.mode, name=args.config)
        s.motion = motion.active(args.config, _motion_index())
        s.start()
        app.state.sessions["session"] = s

    url = f"http://{'127.0.0.1' if args.host in ALL_HOSTS else args.host}:{args.port}/"
    print(f"hiApp: {url}")
    lan = lan_address() if args.host in ALL_HOSTS else None
    if lan:  # the address to open on a phone or another computer
        print(f"hiApp on the network: http://{lan}:{args.port}/")
    if users is not None:
        print(f"hiApp accounts: {args.users}")
        if not users.has_users:
            print(f"hiApp setup code: {users.setup_code}  "
                  "(no accounts yet: register the admin with this code)")
    if data is not None:
        print(f"hiApp data: {data.root}")
    try:
        if visualizer is not None:
            if visualizer.start():
                print(f"hiApp visualizer: {url}viz/ (Node server on 127.0.0.1:{visualizer.port})")
            else:
                print(f"hiApp visualizer not started: {visualizer.problem() or 'see the log'}")
        if not args.no_browser:
            webbrowser.open(url + (f"#{args.page}" if args.page else ""))
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    finally:
        if visualizer is not None:
            visualizer.stop()
        s = app.state.sessions.get("session")
        if s is not None:
            s.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
