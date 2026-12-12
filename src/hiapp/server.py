"""The hiApp web server: the HTTP API, the live WebSocket and the static UI."""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from hiapp import datasets, model3d, motion, viz
from hiapp import depth as depth_mod
from hiapp.auth import COOKIE, SESSION_TTL, AuthError, UserStore
from hiapp.model3d import safe_detail
from hiapp.session import MODES, Session, sim_plan

logger = logging.getLogger(__name__)

WEB = Path(__file__).parent / "web"

#: How often the WebSocket pushes observations / status (Hz).
STREAM_HZ = 20.0
STATUS_HZ = 1.0
#: Camera frames wider than this are scaled down before JPEG encoding.
CAMERA_WIDTH = 640


class ConnectRequest(BaseModel):
    config: str
    mode: str = "sim"
    overrides: Dict[str, Any] = Field(default_factory=dict)


class TargetsRequest(BaseModel):
    targets: Dict[str, float]


class VelocityRequest(BaseModel):
    #: ``[vx, vy, wz]`` in the robot's body frame (m/s, m/s, rad/s); all zeros stops.
    velocity: List[float]


class JointVelocityRequest(BaseModel):
    #: Velocity-driven joint (a wheel) -> rad/s; the page repeats it while a slider is held.
    velocities: Dict[str, float]


class MotionRequest(BaseModel):
    #: A motion control of the session's base config, or ``"none"`` (joint control).
    id: str


class Credentials(BaseModel):
    name: str
    password: str
    setup_code: str = ""


class SkillRequest(BaseModel):
    args: Dict[str, Any] = Field(default_factory=dict)


class ModelMissing(Exception):
    """A sim config's model file is not installed; ``str()`` is :func:`missing_model`'s text."""


def model_hint(path: str) -> str:
    """How to put the missing model file ``path`` in place, in one sentence.

    hiRobot's ``hirobot.assets.fetch_hint`` (hand-placed models such as RoboParty RP1 get
    their setup steps), else, if it fails, a generic hint.
    """
    from hirobot.assets import fetch_hint

    try:
        return str(fetch_hint(path))
    except Exception:  # noqa: BLE001 - a hint must not break the picker
        pass
    return "Download it with `hirobot assets fetch`, or see `hirobot assets list`."


def missing_model(config: str) -> str:
    """Why ``config`` (a ``*_mujoco`` preset) cannot start: a body's model file is not
    there, with :func:`model_hint`; ``""`` when every file is there. Reads the config
    only, so it is as quick as listing it."""
    from hirobot.loading.tree import DeviceSpec, load_robot

    try:
        spec = load_robot(config)
    except Exception:  # noqa: BLE001 - the embodiment error is reported already
        return ""
    for path, dev in spec.root.walk():
        if not (isinstance(dev, DeviceSpec) and dev.kind == "body"):
            continue
        model = dev.fields.get("model") or {}
        f = model.get("mjcf") or model.get("urdf")
        if not f or str(f).startswith("pkg://"):
            continue   # a package's model: hiRobot says which package when it starts
        f = os.path.expanduser(str(f))
        if not os.path.isfile(f):
            # The file by its base name (no local path for the browser); the hint whole,
            # since its clone command and URL are what to copy.
            return f"model of {path} not installed: {os.path.basename(f)}. {model_hint(f)}"
    return ""


@functools.lru_cache(maxsize=None)
def _sim_facts(config: str) -> Dict[str, Any]:
    """What "sim" mode gives ``config``: ``sim`` (MuJoCo), ``sim_only`` (a config with its
    own ``sim:``, a simulator only) and ``sim_why`` (why it runs the toy body instead).

    The MuJoCo robot is built (not connected) to catch a config the simulation rejects;
    that takes milliseconds. A model that fails only when the world starts is caught at
    connect time, where the session falls back to the toy body.
    """
    backend, sim, why = sim_plan(config)
    if backend == "mujoco":
        from hirobot import make_robot

        try:
            make_robot(config, sim=sim)
        except Exception as e:  # noqa: BLE001 - listed as the toy, with the reason
            backend, why = "toy", f"{type(e).__name__}: {e}"
    return {"sim": backend != "toy", "sim_only": backend == "preset",
            "sim_why": safe_detail(why) if why else ""}


def _model_missing(config: str) -> str:
    """:func:`missing_model` for a ``*_mujoco`` preset (other configs fall back to the toy
    body), checked each time: a model installed while hiApp runs is seen at once."""
    if not _sim_facts(config)["sim_only"]:
        return ""
    return missing_model(config)


def _layer_types(config: str) -> list:
    """The ``type`` of each layer in ``config``'s ``layers:`` (``["wbc"]`` for hiWBC)."""
    from hirobot.loading.tree import load_robot

    try:
        return [str(s.get("type", "?")) for s in load_robot(config).layers]
    except Exception:  # noqa: BLE001 - the embodiment error is reported already
        return []


def _plugin_configs() -> Dict[str, str]:
    """Name -> file of robot configs other packages ship: hiWBC's ``robot_configs()``.

    A stand-in until hiRobot 0.0.9 lists them itself (its ``hirobot.configs`` entry
    point); a name hiRobot already lists is skipped here.
    """
    try:
        from hiwbc import robot_configs
    except ImportError:
        return {}
    try:
        return {str(k): str(v) for k, v in robot_configs().items()}
    except Exception as e:  # noqa: BLE001 - a broken plugin must not hide the built-ins
        logger.warning("hiwbc.robot_configs() failed: %s", e)
        return {}


def _config_ref(name: str) -> str:
    """What to build for the config ``name`` from the picker: a plugin config's file."""
    return _plugin_configs().get(name, name)


def _picker_refs() -> motion.Refs:
    """``(name, ref)`` of each robot config hiRobot lists, then those plugins ship."""
    from hirobot import available_configs

    refs = {n.split("/", 1)[1]: n.split("/", 1)[1] for n in available_configs("robots")}
    for n, path in _plugin_configs().items():
        refs.setdefault(n, path)
    return tuple(refs.items())


def _motion_index() -> Dict[str, List[Dict[str, Any]]]:
    """:func:`hiapp.motion.motion_index` of the picker's configs."""
    return motion.motion_index(_picker_refs())


def _robot_configs() -> list:
    """The picker: each robot config with a short summary, its motion controls folded in.

    A motion control of a listed config (:mod:`hiapp.motion`) is not listed itself; its
    base lists it under ``motion``. A ``wbc`` config with no listed base stays.
    """
    from hirobot import load_embodiment

    index = _motion_index()
    out = []
    for short, ref in _picker_refs():
        if short not in index:
            continue
        try:
            emb = load_embodiment(ref)
        except Exception as e:  # noqa: BLE001 - list it, say why it does not load
            out.append({"name": short, "error": str(e), "motion": []})
            continue
        out.append({
            "name": short, "robot": emb.name, "layers": _layer_types(ref),
            "kind": getattr(emb.kind, "value", str(emb.kind)),
            "dofs": emb.num_dofs, "floating_base": bool(emb.floating_base),
            "cameras": [c.name for c in emb.cameras],
            "end_effectors": [e.name for e in emb.end_effectors],
            **_sim_facts(ref), "missing": _model_missing(ref),
            "motion": [o["id"] for o in index[short]],
        })
    return out


def _motion_facts(s: Session) -> Dict[str, Any]:
    """``GET /api/motion`` for the session ``s``."""
    index = _motion_index()
    name = getattr(s, "name", s.config)
    base = motion.base_of(name, index)
    options: List[Dict[str, Any]] = []
    sibling = None
    if base is not None:
        refs = _picker_refs()
        options = [motion.joint_option(motion.joint_names(dict(refs)[base])), *index[base]]
        # A body model that is not installed (RP1's): no option of it can connect.
        missing = _model_missing(dict(refs)[base])
        options = [{**o, "model_missing": missing} for o in options]
        sibling = motion.sibling(base, index, motion.robot_names(refs))
    real = s.mode != "sim"
    return {"base": base, "active": motion.active(name, index), "options": options,
            "sibling": sibling, "switchable": not real, "reason": "real" if real else None,
            "why": ("real robot: motion control switches only in simulation in this version"
                    if real else "")}


#: API paths open without logging in (the login page needs them).
OPEN_PATHS = ("/api/auth/me", "/api/auth/login", "/api/auth/register", "/api/auth/logout")
#: Path prefixes that need a login besides /api/: recorded data and the visualizer.
LOGIN_PREFIXES = ("/api/", "/datasets/", "/viz/")
LOGIN_PATHS = ("/datasets", "/viz")


def create_app(users: Optional[UserStore] = None, session_factory=Session,
               data: Optional[datasets.DataRoot] = None, visualizer=None) -> FastAPI:
    """Build the app. With ``users``, every API call needs a logged-in, approved account.

    ``data`` is the directory of recorded datasets served under ``/datasets``; ``visualizer``
    (a :class:`hiapp.viz.Visualizer`) is proxied under ``/viz``. Both need a login too.
    """
    app = FastAPI(title="hiApp", docs_url="/api/docs", redoc_url=None)
    state: Dict[str, Any] = {"session": None}
    lock = threading.Lock()
    models = model3d.Cache()  # the 3D model of the current session, built on first use

    def session() -> Session:
        s = state["session"]
        if s is None:
            raise HTTPException(409, "no robot connected")
        return s

    def checked(fn):
        try:
            return fn()
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except KeyError as e:
            raise HTTPException(400, str(e))

    def current_user(cookies) -> Optional[dict]:
        return users.user_for(cookies.get(COOKIE)) if users else None

    def needs_login(request: Request) -> bool:
        path = request.url.path
        if not (path.startswith(LOGIN_PREFIXES) or path in LOGIN_PATHS) or path in OPEN_PATHS:
            return False
        # The visualizer's own server reads dataset files without a browser cookie.
        token = getattr(visualizer, "token", None)
        return not (path.startswith("/datasets/") and datasets.token_ok(request, token))

    @app.middleware("http")
    async def require_login(request: Request, call_next):
        path = request.url.path
        if users and needs_login(request):
            user = current_user(request.cookies)
            if user is None:
                return JSONResponse({"detail": "Please log in first", "code": "login_required",
                                     "args": {}}, status_code=401)
            if path.startswith("/api/auth/users") and not user["admin"]:
                return JSONResponse({"detail": "Only admins can manage users",
                                     "code": "admin_only", "args": {}}, status_code=403)
            request.state.user = user
        return await call_next(request)

    @app.exception_handler(AuthError)
    async def auth_errors(request: Request, exc: AuthError):
        return JSONResponse({"detail": str(exc), "code": exc.code, "args": exc.params},
                            status_code=exc.status)

    @app.exception_handler(ModelMissing)
    async def model_missing(request: Request, exc: ModelMissing):
        why = str(exc)
        return JSONResponse({"detail": why, "code": "model_missing", "args": {"why": why}},
                            status_code=409)

    @app.exception_handler(Exception)
    async def robot_errors(request: Request, exc: Exception):
        # SafetyError, RobotBusyError, RobotFaultError: say what the robot said.
        return JSONResponse({"detail": f"{type(exc).__name__}: {exc}"}, status_code=500)

    # ------------------------------------------------------------- accounts

    @app.get("/api/auth/me")
    def me(request: Request):
        if users is None:
            return {"required": False, "user": None}
        return {"required": True, "user": current_user(request.cookies),
                "first": not users.has_users}

    @app.post("/api/auth/register")
    def register(req: Credentials):
        if users is None:
            raise HTTPException(404, "this server has no accounts")
        return users.register(req.name, req.password, req.setup_code)

    @app.post("/api/auth/login")
    def login(req: Credentials, request: Request, response: Response):
        if users is None:
            raise HTTPException(404, "this server has no accounts")
        sid = users.login(req.name, req.password)
        # Behind an HTTPS tunnel the app sees plain HTTP; the tunnel says so in a header.
        https = (request.url.scheme == "https"
                 or request.headers.get("x-forwarded-proto") == "https")
        response.set_cookie(COOKIE, sid, max_age=SESSION_TTL, httponly=True,
                            samesite="strict", secure=https)
        return users.user_for(sid)

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        if users is not None:
            users.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/auth/users")
    def list_users():
        return users.users()

    @app.post("/api/auth/users/{name}/approve")
    def approve_user(name: str):
        return users.approve(name)

    @app.delete("/api/auth/users/{name}")
    def delete_user(name: str, request: Request):
        users.delete(name, by=request.state.user["name"])
        return {"ok": True}

    # ------------------------------------------------------------- configs / session

    @app.get("/api/configs")
    def configs():
        return _robot_configs()

    @app.get("/api/session")
    def get_session():
        s = state["session"]
        return {"connected": False} if s is None else {"connected": True, **s.describe()}

    def reconnect(name: str, mode: str, overrides: Optional[Dict[str, Any]]) -> Session:
        """Close the session there is and connect to the picker config ``name``.

        A sim config whose model file is not installed is refused first (409
        ``model_missing``, the text the picker shows), not a 500 from deep in MuJoCo,
        and the session there is stays.
        """
        missing = _model_missing(_config_ref(name)) if mode == "sim" else ""
        if missing:
            raise ModelMissing(missing)
        with lock:
            if state["session"] is not None:
                state["session"].close()
                state["session"] = None
            models.drop()
            s = session_factory(_config_ref(name), mode, overrides)
            s.name, s.motion = name, motion.active(name, _motion_index())
            s.start()
            state["session"] = s
        return s

    @app.post("/api/session")
    def connect(req: ConnectRequest):
        if req.mode not in MODES:
            raise HTTPException(400, f"mode must be one of {MODES}")
        s = reconnect(req.config, req.mode, req.overrides or None)
        return {"connected": True, **s.describe()}

    @app.get("/api/motion")
    def get_motion():
        """The motion controls of the session's robot and whether the page may switch."""
        return _motion_facts(session())

    @app.post("/api/motion")
    def set_motion(req: MotionRequest):
        """Reconnect to the base config (``"none"``) or one of its motion controls, in sim."""
        s = session()
        facts = _motion_facts(s)
        if not facts["switchable"]:
            raise HTTPException(403, facts["why"])
        if req.id not in [o["id"] for o in facts["options"]]:
            raise HTTPException(400, f"{facts['base']!r} has no motion control {req.id!r}")
        target = facts["base"] if req.id == motion.NONE else req.id
        s = reconnect(target, s.mode, s.overrides)
        return {"connected": True, **s.describe()}

    @app.delete("/api/session")
    def disconnect():
        with lock:
            s, state["session"] = state["session"], None
            models.drop()
        if s is not None:
            s.close()
        return {"connected": False}

    # ------------------------------------------------------------- commands

    @app.post("/api/claim")
    def claim():
        checked(lambda: session().claim())
        return {"control": True}

    @app.post("/api/release")
    def release():
        session().release()
        return {"control": False}

    @app.post("/api/targets")
    def targets(req: TargetsRequest):
        checked(lambda: session().set_targets(req.targets))
        return {"ok": True}

    @app.post("/api/velocity")
    def velocity(req: VelocityRequest):
        """Walk a whole-body-controlled robot; the page repeats it while a key is held."""
        checked(lambda: session().set_velocity(req.velocity))
        return {"ok": True}

    @app.post("/api/joint_velocity")
    def joint_velocity(req: JointVelocityRequest):
        """Spin a velocity-driven joint (a wheel) in joint control; 0 or silence stops it."""
        checked(lambda: session().set_joint_velocity(req.velocities))
        return {"ok": True}

    @app.post("/api/align")
    def align():
        checked(lambda: session().align())
        return {"ok": True}

    @app.post("/api/hold")
    def hold():
        checked(lambda: session().hold())
        return {"ok": True}

    @app.post("/api/reset")
    def reset():
        checked(lambda: session().reset())
        return {"ok": True}

    @app.post("/api/estop")
    def estop():
        session().estop()
        return {"estopped": True}

    @app.post("/api/skills/{name}")
    def run_skill(name: str, req: SkillRequest):
        s = session()
        checked(s._need_control)
        result = s.run_on_loop(lambda: s.lease.run_robot_skill(name, req.args or None),
                               timeout=120.0)
        dump = getattr(result, "model_dump", None)
        return {"result": dump() if dump else result}

    @app.delete("/api/skills")
    def stop_skill():
        session().robot.stop_robot_skill()
        return {"ok": True}

    @app.get("/api/events")
    def events(since: int = 0):
        return session().events(since)

    @app.get("/api/status")
    def status():
        """The same JSON as the WebSocket's ``status`` message, without ``events``."""
        return session().status()

    # ------------------------------------------------------------- live data

    @app.websocket("/api/stream")
    async def stream(ws: WebSocket):
        if users and current_user(ws.cookies) is None:
            await ws.close(code=4401)
            return
        await ws.accept()
        n = 0
        seen_events = 0
        try:
            while True:
                status_tick = n % int(STREAM_HZ / STATUS_HZ) == 0
                if status_tick and users and current_user(ws.cookies) is None:
                    await ws.close(code=4401)  # logged out, or an admin removed the account
                    raise WebSocketDisconnect(4401)
                s = state["session"]
                if s is None:
                    await ws.send_json({"type": "idle"})
                else:
                    await ws.send_json({"type": "obs", **s.snapshot()})
                    if status_tick:
                        ev = s.events(seen_events)
                        seen_events += len(ev)
                        await ws.send_json({"type": "status", **s.status(), "events": ev})
                n += 1
                await asyncio.sleep(1.0 / STREAM_HZ)
        except (WebSocketDisconnect, RuntimeError):
            # The page went away: give the lease back and keep the robot still.
            s = state["session"]
            if s is not None and s.has_control and s.mode != "sim":
                s.release()

    @app.get("/api/cameras/{name}.mjpg")
    def camera(name: str):
        """The camera's images as MJPEG; 204 when it has never given one in this session."""
        s = session()
        if not s.camera_seen(name):
            return Response(status_code=204)
        try:
            import cv2
        except ImportError:
            raise HTTPException(501, "camera view needs opencv-python (pip install 'hiapp[camera]')")

        def frames():
            import time
            while state["session"] is s:
                img = s.latest_image(name)
                if img is not None:
                    if img.shape[1] > CAMERA_WIDTH:  # the browser shows a thumbnail, not 1080p
                        h = round(img.shape[0] * CAMERA_WIDTH / img.shape[1])
                        img = cv2.resize(img, (CAMERA_WIDTH, h), interpolation=cv2.INTER_AREA)
                    ok, jpg = cv2.imencode(".jpg", img[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok:
                        yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                               + jpg.tobytes() + b"\r\n")
                time.sleep(1 / 15)
        return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame")

    def depth_range(near: float, far: float):
        if not (0 <= near < far <= depth_mod.INVALID_AT):
            raise HTTPException(400, f"depth range needs 0 <= near < far <= "
                                     f"{depth_mod.INVALID_AT:g} m, got {near:g}..{far:g}")
        return near, far

    @app.get("/api/cameras/{name}/depth.mjpg")
    def camera_depth(name: str, near: float = depth_mod.NEAR, far: float = depth_mod.FAR):
        """The camera's depth in false colour as MJPEG: ``near`` m and nearer blue, ``far`` m
        and farther red, no reading black. 204 when it has never given a depth image."""
        near, far = depth_range(near, far)
        s = session()
        if not s.depth_seen(name):
            return Response(status_code=204)
        try:
            import cv2
        except ImportError:
            raise HTTPException(501, "camera view needs opencv-python (pip install 'hiapp[camera]')")

        def frames():
            import time
            while state["session"] is s:
                d = s.latest_depth(name)
                if d is not None:
                    if d.shape[1] > CAMERA_WIDTH:
                        # Nearest: an average would blend "no reading" (0) into its neighbours.
                        h = round(d.shape[0] * CAMERA_WIDTH / d.shape[1])
                        d = cv2.resize(d, (CAMERA_WIDTH, h), interpolation=cv2.INTER_NEAREST)
                    ok, jpg = cv2.imencode(".jpg", depth_mod.colorize(d, near, far),
                                           [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok:
                        yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                               + jpg.tobytes() + b"\r\n")
                time.sleep(1 / 15)
        return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame")

    @app.get("/api/cameras/{name}/depth")
    def camera_depth_stats(name: str):
        """The latest depth image's nearest and farthest reading (m), the share of pixels with
        a reading, and the colour scale's default ends. 404 for a camera with no depth image."""
        s = session()
        if not s.depth_seen(name):
            raise HTTPException(404, f"camera {name!r} has given no depth image")
        return {**depth_mod.stats(s.latest_depth(name)),
                "near": depth_mod.NEAR, "far": depth_mod.FAR}

    # ------------------------------------------------------------- 3D model (read-only)
    # hiApp's own MuJoCo model of the body, for drawing only: it never touches the robot.
    # Poses come from the session's latest snapshot, so no robot call leaves its thread.

    def model_of(s: Session) -> model3d.Model:
        m = models.get(s)
        if isinstance(m, model3d.Unavailable):
            raise HTTPException(404, f"no 3D model: {m.reason}")
        return m

    @app.get("/api/model")
    def model_info():
        m = models.get(session())
        return m.describe()

    @app.get("/api/model/mesh/{i}")
    def model_mesh(i: int, request: Request, k: str = ""):
        """Mesh ``i``: ``<u4 nvert, <u4 nface``, float32 vertices, uint32 faces.

        ``k`` is the model's key from ``/api/model``; the browser caches by URL, so a
        mesh asked for under another model's key is refused rather than cached wrong.
        """
        m = model_of(session())
        if k and k != m.key:
            raise HTTPException(409, "the robot's model changed; reload /api/model")
        if not 0 <= i < m.describe()["meshes"]:
            raise HTTPException(404, f"no mesh {i}")
        etag = f'"{m.key}-{i}"'
        headers = {"Cache-Control": "private, max-age=86400", "ETag": etag,
                   "Vary": "Accept-Encoding"}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        gz = "gzip" in request.headers.get("accept-encoding", "")
        if gz:
            headers["Content-Encoding"] = "gzip"
        return Response(m.mesh(i, compressed=gz), media_type="application/octet-stream",
                        headers=headers)

    @app.get("/api/model/pose")
    def model_pose():
        s = session()
        m = model_of(s)
        snap = s.snapshot()
        pose = m.pose(snap.get("joint_pos"), model3d.quat_from_rpy(snap.get("base_rpy")),
                      snap.get("base_position"))
        return {"key": m.key, "t": snap["t"],
                "pose": [[round(float(v), 5) for v in row] for row in pose]}

    # ------------------------------------------------------------- recorded data
    # Read-only: the files of each dataset under the data root, and the visualizer.

    datasets.register(app, data, lambda: getattr(visualizer, "url", None))
    viz.register(app, visualizer)

    # ------------------------------------------------------------- UI

    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/")
    def index():
        return FileResponse(WEB / "index.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():  # browsers ask for it without reading the page
        return FileResponse(WEB / "img" / "favicon-32.png", media_type="image/png")

    app.state.sessions = state
    return app
