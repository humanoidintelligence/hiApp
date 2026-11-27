"""One robot session: the robot, a control thread, the web lease and the latest readings.

HTTP handlers never command the robot directly (``estop`` aside). They set joint
targets or queue a call; the control thread runs at the embodiment's
``control_hz``, reads an observation, moves the sent target toward the requested
one at no more than ``max_speed`` rad/s, and sends it through the lease. Every
command goes through ``make_robot``'s whole stack (arbiter, safety gate, driver).
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from enum import Enum
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Tuple

import numpy as np

from hiapp import monitor

logger = logging.getLogger(__name__)

#: Connection modes. ``view`` opens a real robot read-only; ``control`` may command it.
MODES = ("sim", "view", "control")

#: Default joint speed limit for slider targets (rad/s).
MAX_SPEED = 0.5

#: Name the web lease shows in the robot's audit.
LEASE_NAME = "hiapp"

#: How often the control thread reads ``get_status()`` and ``command_events()`` (s).
STATUS_PERIOD = 1.0

#: ``status()`` before the first ``get_status()`` has been read: every field, nothing reported.
EMPTY_STATUS: Dict[str, Any] = {
    "t": None, "battery": None, "max_joint_temperature": None, "joint_temperature": None,
    "board_temperature": {}, "joint_faults": {}, "fault": None, "audit": None, "safety": {},
    "command": None, "extra": {}, "skill_running": False,
}


def _floats(a: Any) -> Optional[List[float]]:
    if a is None:
        return None
    return [None if not np.isfinite(x) else float(x) for x in np.asarray(a, dtype=float).ravel()]


def _jsonable(x: Any) -> Any:
    """``x`` as plain JSON: numpy to lists / numbers, NaN and inf to ``None``, enums to str."""
    if x is None or isinstance(x, (bool, str)):
        return x
    if isinstance(x, Enum):
        return str(x.value)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return float(x) if np.isfinite(x) else None
    if isinstance(x, np.bool_):
        return bool(x)
    if isinstance(x, np.ndarray):
        return [_jsonable(v) for v in x.tolist()]
    if isinstance(x, Mapping):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set, frozenset, deque)):
        return [_jsonable(v) for v in x]
    dump = getattr(x, "model_dump", None)
    if callable(dump):
        return _jsonable(dump())
    return str(x)


def _rpy(q: Any) -> Optional[List[float]]:
    """Roll, pitch, yaw (rad) of an ``[x, y, z, w]`` quaternion."""
    if q is None:
        return None
    x, y, z, w = (float(v) for v in q)
    roll = np.arctan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = np.arcsin(np.clip(2 * (w * y - z * x), -1.0, 1.0))
    yaw = np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return [float(roll), float(pitch), float(yaw)]


class Session:
    """A connected robot and the thread that drives it."""

    def __init__(self, config: str, mode: str = "sim",
                 overrides: Optional[Mapping[str, Any]] = None,
                 max_speed: float = MAX_SPEED,
                 robot_factory: Optional[Callable[..., Any]] = None) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
        self.config = config
        self.mode = mode
        self.max_speed = float(max_speed)
        self.overrides = overrides
        #: "sim" mode only: "mujoco" or "toy", and why it is not MuJoCo when it could be.
        self.sim_backend: Optional[str] = None
        self.sim_error = ""
        self._fallback = False  # a toy may replace a MuJoCo build that fails to connect
        if robot_factory is not None:
            self.robot = robot_factory(config, mode, overrides)
            if mode == "sim":
                self.sim_backend = ("mujoco" if type(self.robot).__name__ != "ToyRobot"
                                    else "toy")
        elif mode == "sim":
            self.robot = self._build_sim(config, overrides)
        else:
            self.robot = _build(config, mode, overrides)
        emb = self.robot.embodiment
        self.joint_names: List[str] = list(emb.joint_names)
        self.hz = float(emb.control_hz or 50)
        self.lease: Any = None
        self.lease_note = ""  # why the lease went away (preempted by ...)
        self.estopped = False
        self.last_error = ""
        self._obs: Any = None
        self._obs_t = 0.0
        self._target: Optional[np.ndarray] = None  # what the user asked for
        self._sent: Optional[np.ndarray] = None    # what the loop sends, rate-limited
        self._calls: Deque[Callable[[], None]] = deque()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._started = threading.Event()
        self._start_error: Optional[BaseException] = None
        self.loop_hz = 0.0
        # Read on the control thread, served from here (each replaced whole, never mutated).
        self._sources: Dict[str, Dict[str, Any]] = {}   # name -> {age, seq}
        self._seq_changed: Dict[str, Any] = {}          # name -> (seq, monotonic when it changed)
        self._source_hz: Dict[str, Optional[float]] = {}
        self._cameras_seen: Tuple[str, ...] = ()       # cameras that gave an image, sorted
        self._hz_window: Dict[str, Any] = {}            # name -> (monotonic, seq) at the last poll
        # (current, previous) get_status() reading, swapped as one so a reader never mixes them
        self._statuses: Tuple[Dict[str, Any], Dict[str, Any]] = (dict(EMPTY_STATUS), dict(EMPTY_STATUS))
        self._events: List[Any] = []
        self._skills: List[Dict[str, Any]] = []
        self._status_at = 0.0                           # monotonic of the last poll
        self._t0 = time.monotonic()                     # when the loop started
        self._limits = monitor.limits(
            self.hz, [e.name for e in emb.end_effectors],
            {c.name: getattr(c, "fps", None) for c in emb.cameras})

    def _build_sim(self, config: str, overrides: Optional[Mapping[str, Any]]) -> Any:
        """The robot of "sim" mode: MuJoCo when the config can have it, else hiRobot's toy."""
        backend, sim, why = sim_plan(config)
        if backend == "preset":
            self.sim_backend = "mujoco"
            return _build(config, "sim", overrides)
        if backend == "mujoco":
            try:
                robot = _build(config, "sim", overrides, sim=sim)
                self.sim_backend, self._fallback = "mujoco", True
                return robot
            except Exception as e:  # noqa: BLE001 - run the toy instead, say why
                why = f"{type(e).__name__}: {e}"
                logger.warning("%s: no MuJoCo simulation (%s); using the toy body", config, why)
        self.sim_backend, self.sim_error = "toy", why
        return _build(config, "sim", overrides)

    # ----------------------------------------------------------------- life cycle

    def start(self) -> None:
        """Connect (and reset a simulator) on the control thread, then take control in sim.

        Every robot call but ``estop`` runs on that one thread: a simulator's
        renderer belongs to the thread that created it.
        """
        self._thread = threading.Thread(target=self._run, name="hiapp-session", daemon=True)
        self._thread.start()
        if not self._started.wait(timeout=60.0):
            raise TimeoutError(f"{self.config} did not connect within 60 s")
        if self._start_error is not None:
            self._thread.join(timeout=2.0)
            raise self._start_error
        if self.mode == "sim":
            self.claim()

    def _connect_or_fall_back(self) -> None:
        """Connect; a MuJoCo world hiApp turned on itself that fails to start (a model
        missing joints the config names) is replaced by the toy body, on this thread."""
        if not self._fallback:
            self.robot.connect()
            return
        try:
            self.robot.connect()
            return
        except Exception as e:  # noqa: BLE001 - shown in the UI as the reason
            why = f"{type(e).__name__}: {e}"
        logger.warning("%s: MuJoCo did not start (%s); using the toy body", self.config, why)
        try:
            self.robot.disconnect()
        except Exception:  # noqa: BLE001 - it never started
            pass
        self.robot = _build(self.config, "sim", self.overrides)
        self.sim_backend, self.sim_error = "toy", why
        self.robot.connect()

    def _connect(self) -> bool:
        try:
            self._connect_or_fall_back()
            if self.mode == "sim":
                self.robot.reset()
            self._read_obs()
            try:
                self._skills = [s.model_dump() for s in self.robot.list_robot_skills()]
            except Exception:  # noqa: BLE001 - a robot without skills
                self._skills = []
            self._poll_status()
            self._t0 = time.monotonic()
            return True
        except BaseException as e:  # noqa: BLE001 - handed to start()
            self._start_error = e
            return False
        finally:
            self._started.set()

    def close(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            try:
                self.run_on_loop(self._shutdown, timeout=10.0)
            except Exception:  # noqa: BLE001 - closing anyway
                logger.exception("shutdown failed")
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _shutdown(self) -> None:
        self._release()
        try:
            self.robot.disconnect()
        except Exception:  # noqa: BLE001 - closing anyway
            logger.exception("disconnect failed")

    # ----------------------------------------------------------------- lease

    def claim(self) -> None:
        if self.mode == "view":
            raise PermissionError("read-only connection: reconnect in control mode to command")
        if self.lease is not None and self.lease.active:
            return
        self.lease = self.robot.claim(LEASE_NAME, on_preempt=self._preempted)
        self.lease_note = ""
        self._align()

    def release(self) -> None:
        """Hold the robot and give the lease back (on the control thread when it runs)."""
        if (self._thread is not None and self._thread.is_alive()
                and threading.current_thread() is not self._thread):
            self.run_on_loop(self._release, timeout=10.0)
        else:
            self._release()

    def _release(self) -> None:
        lease, self.lease = self.lease, None
        with self._lock:
            self._target = self._sent = None
        if lease is not None and lease.active:
            try:
                lease.hold()
            finally:
                lease.release()

    def _preempted(self, lease: Any) -> None:
        self.lease_note = f"preempted by {lease.preempted_by}"
        with self._lock:
            self._target = self._sent = None

    @property
    def has_control(self) -> bool:
        return self.lease is not None and self.lease.active

    # ----------------------------------------------------------------- commands

    def _align(self) -> None:
        """Make the target the measured pose (no jump when control starts).

        Uses the control thread's latest observation: only that thread reads the
        robot, since a simulator's renderer belongs to the thread that made it.
        """
        obs = self._obs
        q = np.asarray(obs.joint_pos, dtype=float).copy()
        with self._lock:
            self._target = q.copy()
            self._sent = q.copy()

    def align(self) -> None:
        self._need_control()
        self._align()

    def set_targets(self, targets: Mapping[str, float]) -> None:
        self._need_control()
        unknown = [n for n in targets if n not in self.joint_names]
        if unknown:
            raise KeyError(f"unknown joints: {', '.join(unknown)}")
        with self._lock:
            for name, value in targets.items():
                self._target[self.joint_names.index(name)] = float(value)

    def _need_control(self) -> None:
        if self.estopped:
            raise PermissionError("e-stopped: reset the robot first")
        if not self.has_control:
            raise PermissionError("take control first")

    def estop(self) -> None:
        self.estopped = True
        self.robot.estop()
        with self._lock:
            self._target = self._sent = None

    def reset(self) -> None:
        """Clear an e-stop (``reset`` on the lease) and line the target up again."""
        if self.mode == "view":
            raise PermissionError("read-only connection")
        if not self.has_control:
            self.claim()

        def do() -> None:
            self.lease.reset()
            self._read_obs()
            self.estopped = False
            self._align()
        self.run_on_loop(do)

    def hold(self) -> None:
        """``hold()`` through the lease, then make the held pose the target."""
        self._need_control()

        def do() -> None:
            self.lease.hold()
            self._read_obs()
            self._align()
        self.run_on_loop(do)

    def run_on_loop(self, fn: Callable[[], Any], timeout: float = 30.0) -> Any:
        """Run ``fn`` on the control thread and wait for it; re-raise what it raised."""
        done = threading.Event()
        box: Dict[str, Any] = {}

        def call() -> None:
            try:
                box["value"] = fn()
            except BaseException as e:  # noqa: BLE001 - handed back to the caller
                box["error"] = e
            finally:
                done.set()
        self._calls.append(call)
        if not done.wait(timeout):
            raise TimeoutError("the control loop did not run the call in time")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    # ----------------------------------------------------------------- loop

    def _run(self) -> None:
        if not self._connect():
            return
        period = 1.0 / self.hz
        last = time.monotonic()
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                self._tick(period)
                self.last_error = ""
            except Exception as e:  # noqa: BLE001 - shown in the UI, the loop goes on
                self.last_error = f"{type(e).__name__}: {e}"
                logger.debug("tick failed", exc_info=True)
            if time.monotonic() - self._status_at >= STATUS_PERIOD:
                self._poll_status()  # also when the tick failed: a fault shows up here
            now = time.monotonic()
            self.loop_hz = 0.9 * self.loop_hz + 0.1 / max(now - last, 1e-6)
            last = now
            self._stop.wait(max(0.0, period - (now - t0)))

    def _tick(self, period: float) -> None:
        while self._calls:
            self._calls.popleft()()
        action = None
        if self.has_control and not self.estopped:
            with self._lock:
                if self._target is not None:
                    step = self.max_speed * period
                    self._sent = self._sent + np.clip(self._target - self._sent, -step, step)
                    action = self._sent.copy()
        if action is not None:
            from hirobot import Action, ControlMode

            self.lease.send_action(Action(mode=ControlMode.POSITION, joint_target=action))
        self._read_obs()

    def _read_obs(self) -> None:
        """Read an observation (control thread) and note each source's age and reading number."""
        obs = self.robot.get_observation()
        now, mono = self.robot.now(), time.monotonic()
        stamps = dict(getattr(obs, "stamps", None) or {})
        changed = dict(self._seq_changed)
        for name, st in stamps.items():
            seen = changed.get(name)
            if seen is None or seen[0] != st.seq:
                changed[name] = (st.seq, mono)
        images = getattr(obs, "images", None) or {}
        if not set(images) <= set(self._cameras_seen):
            self._cameras_seen = tuple(sorted(set(self._cameras_seen) | set(images)))
        self._obs = obs
        self._obs_t = time.time()
        self._sources = {name: {"age": float(now - st.t), "seq": int(st.seq)}
                         for name, st in stamps.items()}
        self._seq_changed = changed

    def _poll_status(self) -> None:
        """Read ``get_status()`` and the audit on the control thread, and cache them."""
        mono = time.monotonic()
        self._status_at = mono
        hz, window = {}, {}
        for name, src in self._sources.items():
            last = self._hz_window.get(name)
            if last is not None and mono > last[0]:
                hz[name] = (src["seq"] - last[1]) / (mono - last[0])
            else:
                hz[name] = None
            window[name] = (mono, src["seq"])
        self._source_hz, self._hz_window = hz, window
        try:
            st = self.robot.get_status()
            events = list(self.robot.command_events())
            running = bool(self.robot.robot_skill_running)
        except Exception:  # noqa: BLE001 - keep the last reading, the loop goes on
            logger.debug("reading the robot status failed", exc_info=True)
            return
        temps = st.joint_temperature
        joint_temp = None
        if temps is not None:
            joint_temp = {n: _jsonable(v) for n, v in
                          zip(self.joint_names, np.asarray(temps, dtype=float).ravel())}
        known = [v for v in (joint_temp or {}).values() if v is not None]
        safety = _jsonable(st.safety or {})
        cur = {
            "t": time.time(),
            "battery": None if st.battery is None else _jsonable(st.battery.model_dump()),
            "max_joint_temperature": max(known) if known else None,
            "joint_temperature": joint_temp,
            "board_temperature": _jsonable(dict(st.board_temperature)),
            "joint_faults": _jsonable(dict(st.joint_faults)),
            "fault": st.fault,
            "audit": safety.get("audit"),
            "safety": safety,
            "command": None if st.command is None else _jsonable(st.command.model_dump()),
            "extra": _jsonable(dict(st.extra)),
            "skill_running": running,
        }
        self._statuses, self._events = (cur, self._statuses[0]), events

    # ----------------------------------------------------------------- readings

    def latest_image(self, camera: str) -> Optional[np.ndarray]:
        obs = self._obs
        return None if obs is None else obs.images.get(camera)

    def camera_seen(self, camera: str) -> bool:
        """Whether ``camera`` has given at least one image since the session connected."""
        return camera in self._cameras_seen

    def snapshot(self) -> Dict[str, Any]:
        """The latest observation as JSON, joints by name."""
        obs = self._obs
        with self._lock:
            target = None if self._target is None else self._target.tolist()
            sent = None if self._sent is None else self._sent.tolist()
        out: Dict[str, Any] = {
            "t": self._obs_t, "loop_hz": round(self.loop_hz, 1),
            "control_hz": self.hz, "obs_age": time.time() - self._obs_t,
            "sources": self._sources,
            "control": self.has_control, "lease_note": self.lease_note,
            "estopped": self.estopped, "error": self.last_error,
            "target": target, "sent": sent,
        }
        if obs is None:
            return out
        out.update(
            joint_pos=_floats(obs.joint_pos), joint_vel=_floats(obs.joint_vel),
            joint_torque=_floats(obs.joint_torque),
            base_rpy=_rpy(obs.base_orientation),
            base_position=_floats(obs.base_position),
            gripper={k: float(v) for k, v in obs.gripper.items()},
            ee_poses={k: _floats(v) for k, v in obs.ee_poses.items()},
            cameras=sorted(obs.images),
        )
        return out

    def status(self) -> Dict[str, Any]:
        """The robot's health, freshness of each source and the alerts, from the caches.

        The control thread reads ``get_status()`` every ``STATUS_PERIOD``; this never
        calls the robot.
        """
        cur, prev = self._statuses
        mono = time.monotonic()
        snap = self.snapshot()
        hz = self._source_hz
        sources = {name: {**src, "hz": hz.get(name)} for name, src in snap["sources"].items()}
        unchanged = {name: mono - since for name, (_, since) in self._seq_changed.items()}
        if bool(getattr(self.robot, "simulated", False)) and not (
                self.has_control and not self.estopped):
            # A simulator only steps when it is sent an action: its sources stand still
            # while nobody commands it, which is not a fault.
            unchanged = {}
        out = dict(cur)
        out.update(
            sources=sources, limits=dict(self._limits),
            alerts=monitor.alerts(snap, cur, prev, self._limits, unchanged,
                                  check_loop_hz=mono - self._t0 >= monitor.LOOP_HZ_GRACE_S),
        )
        return out

    def events(self, since: int = 0) -> List[Dict[str, Any]]:
        """Audit events from index ``since`` on, from the control thread's last read."""
        out = []
        for e in self._events[since:]:
            out.append({"t": e.wall, "kind": e.kind, "lease": e.lease, "priority": e.priority,
                        "call": e.call, "detail": e.detail, "parts": e.parts})
        return out

    def describe(self) -> Dict[str, Any]:
        """Static facts for the UI: joints, parts, cameras, skills, modes."""
        emb = self.robot.embodiment
        joints = [{"name": j.name, "limit": list(j.position_limit) if j.position_limit else None}
                  for j in emb.joints]
        parts = {path or "(root)": {"joints": list(p.joints), "cameras": p.cameras,
                                    "end_effectors": p.end_effectors, "children": p.children}
                 for path, p in (emb.parts or {}).items()}
        skills = list(self._skills)
        return {
            "config": self.config, "mode": self.mode, "name": emb.name,
            "kind": getattr(emb.kind, "value", str(emb.kind)),
            "floating_base": bool(emb.floating_base), "control_hz": self.hz,
            "joints": joints, "parts": parts,
            "cameras": [c.name for c in emb.cameras],
            # The cameras that have given an image so far (a toy body's stand-ins never do).
            "cameras_with_frames": list(self._cameras_seen),
            "end_effectors": [e.name for e in emb.end_effectors],
            "action_modes": [getattr(m, "value", str(m))
                             for m in getattr(self.robot, "action_modes", ())],
            "skills": skills, "simulated": bool(getattr(self.robot, "simulated", False)),
            "sim_backend": self.sim_backend, "sim_error": self.sim_error,
            "max_speed": self.max_speed,
        }


def sim_plan(config: str) -> Tuple[str, Optional[Dict[str, Any]], str]:
    """How "sim" mode runs ``config``: ``(backend, sim options, why not MuJoCo)``.

    ``backend`` is ``"preset"`` for a config with its own ``sim:`` section (the
    ``*_mujoco`` configs: MuJoCo with the config's tuning), ``"mujoco"`` when every body
    has a model MuJoCo can load (an MJCF, or a URDF whose meshes need no
    ``package_roots``; hiApp turns the simulation on, floating bases welded in place
    like the presets' "hung on a gantry", since hiRobot's default floor is drawn only),
    or ``"toy"`` (hiRobot's kinematic stand-in) with the reason.
    """
    from hirobot.loading.tree import DeviceSpec, load_robot

    try:
        spec = load_robot(config)
    except Exception as e:  # noqa: BLE001 - an old-format config or one that does not load
        return "toy", None, f"{type(e).__name__}: {e}"
    if spec.sim is not None:
        return "preset", None, ""
    bodies = [(p, d.fields) for p, d in spec.root.walk()
              if isinstance(d, DeviceSpec) and d.kind == "body"]
    if not bodies:
        return "toy", None, "no body"
    for path, fields in bodies:
        model = fields.get("model") or {}
        if not model:
            return "toy", None, f"{path}: no model"
        if not model.get("mjcf") and model.get("package_roots"):
            return "toy", None, f"{path}: a URDF with package_roots, MuJoCo needs an MJCF"
    return "mujoco", {"fixed_base": [p for p, f in bodies if f.get("floating_base")]}, ""


def _build(config: str, mode: str, overrides: Optional[Mapping[str, Any]],
           sim: Optional[Dict[str, Any]] = None) -> Any:
    if mode == "view":
        from hirobot.sim.view import open_read_only

        return open_read_only(config)
    from hirobot import make_robot

    return make_robot(config, overrides=dict(overrides) if overrides else None, sim=sim)
