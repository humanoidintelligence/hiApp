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

#: Walk limits ``[vx, vy, wz]`` (m/s, m/s, rad/s) for a robot that does not report its own
#: (``robot.base_velocity_limits``). Conservative for the G1 under hiWBC's controllers.
VELOCITY_LIMITS = (0.5, 0.3, 0.6)

#: A walk command from the page older than this (s) is dropped: the page sends one about
#: every 0.1 s while a key is held, so a closed tab or a lost network stops the walk.
VELOCITY_TIMEOUT = 0.3

#: How often the control thread reads ``get_status()`` and ``command_events()`` (s).
STATUS_PERIOD = 1.0

#: Slider range (rad/s) of a velocity-driven joint (a wheel); hiRobot gives none (its
#: ``Joint`` has no velocity limit, Open-Beni only an effort limit of 0.6 N·m). Beni's
#: wheel radius is 0.038 m (``LW_collision`` in beni_hirobot.xml), so 10 rad/s is
#: 0.38 m/s on the ground, a quarter of the 1.5 m/s hiWBC's Beni walking was tested at
#: (hiWBC 45ee599). Measured in hiRobot's MuJoCo with the body hung (2026-12-12):
#: commands of 5 and 10 rad/s settle at 3.75 and 8.75 rad/s (kd 0.004 against
#: frictionloss 0.005 costs 1.25 rad/s), so the steady torque is about
#: 0.004 x 1.25 = 0.005 N·m, far from the 0.6 limit. Chosen low: in joint control Beni
#: has no balance controller and tips over on the ground, so the wheels are for checking
#: that they turn.
JOINT_VELOCITY_LIMIT = 10.0

#: ``Observation.extra`` entries the snapshot carries: numbers, or arrays of at most this
#: many numbers (a head gyro, a contact flag), not images or other large arrays.
EXTRA_MAX_VALUES = 16

#: ``status()`` before the first ``get_status()`` has been read: every field, nothing reported.
EMPTY_STATUS: Dict[str, Any] = {
    "t": None, "battery": None, "max_joint_temperature": None, "joint_temperature": None,
    "board_temperature": {}, "joint_faults": {}, "fault": None, "audit": None, "safety": {},
    "command": None, "extra": {}, "skill_running": False,
}


#: Weight of the newest loop period in the smoothed one (``loop_hz``).
LOOP_EMA = 0.1


def loop_period(ema: Optional[float], dt: float) -> float:
    """The smoothed loop period after one of ``dt`` s (the first one starts it)."""
    dt = max(float(dt), 1e-6)
    return dt if ema is None else (1.0 - LOOP_EMA) * ema + LOOP_EMA * dt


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


def velocity_driven(joint: Any) -> bool:
    """Whether ``joint`` takes a velocity target (a wheel) rather than a position.

    hiRobot's ``Joint.drive == "velocity"`` (0.0.15; Beni's LW/RW, which hiRobot checks
    have kp 0).
    """
    return joint.drive == "velocity"


def _extra(extra: Any) -> Dict[str, Any]:
    """The numeric entries of ``Observation.extra`` as JSON: numbers and arrays of at most
    ``EXTRA_MAX_VALUES`` numbers; images, strings and the like are left out."""
    out: Dict[str, Any] = {}
    for k, v in (extra or {}).items():
        if isinstance(v, (bool, np.bool_)):
            out[str(k)] = bool(v)
        elif isinstance(v, (int, float, np.integer, np.floating)):
            out[str(k)] = _jsonable(v)
        elif isinstance(v, (np.ndarray, list, tuple)) and 0 < np.size(v) <= EXTRA_MAX_VALUES:
            a = np.asarray(v)
            if a.dtype.kind in "biuf":
                out[str(k)] = _floats(a)
    return out


def _velocity_limits(limits: Any) -> np.ndarray:
    """``limits`` as a ``(3, 2)`` array of per-axis ``(min, max)``, min <= max.

    Accepts the robot's ``[(min, max)] * 3`` or three symmetric bounds. An axis may be
    one-sided (``(0, 0.8)``: forward only), ``(0, 0)`` (the robot does not move that way),
    or exclude 0 (hiWBC bde4df7: PM01's ``(0.4, 0.8)``, it does not walk below 0.4; 0 still
    means stand), but some axis must allow motion. Anything else (``None``, wrong shape,
    NaN, min > max) gives ``VELOCITY_LIMITS`` as ``(-x, x)``.
    """
    try:
        a = np.asarray(limits, dtype=float)
        if a.shape == (3,):
            a = np.stack([-np.abs(a), np.abs(a)], axis=1)
        if a.shape == (3, 2) and np.all(np.isfinite(a)) and np.all(a[:, 0] <= a[:, 1]) \
                and np.any((a[:, 1] > 0) | (a[:, 0] < 0)):
            return a
    except (TypeError, ValueError):
        pass
    v = np.asarray(VELOCITY_LIMITS, dtype=float)
    return np.stack([-v, v], axis=1)


def _clip_velocity(v: np.ndarray, limits: np.ndarray) -> np.ndarray:
    """Walk command ``v`` inside ``limits`` (see :func:`_velocity_limits`), axis by axis.

    0 stays 0 (stand). A range without 0, such as ``(0.4, 0.8)``, takes commands of its
    sign into the range (0.2 becomes 0.4, which the robot walks at) and the other sign to 0.
    """
    lo, hi = limits[:, 0], limits[:, 1]
    out = np.clip(v, lo, hi)
    pos, neg = lo > 0, hi < 0      # the axis only moves forward / only backward
    out = np.where(pos & (v <= 0), 0.0, out)
    out = np.where(neg & (v >= 0), 0.0, out)
    return np.where(v == 0, 0.0, out)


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
                 robot_factory: Optional[Callable[..., Any]] = None,
                 name: Optional[str] = None) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
        self.config = config
        #: The picker's name of the config (``config`` may be the file a plugin name maps to).
        self.name = name or config
        #: The motion control this session runs (:func:`hiapp.motion.active`); the server sets it.
        self.motion: Optional[str] = None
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
        self._walk_facts()
        self._velocity_joint_facts(emb)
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
        self._dt_ema: Optional[float] = None  # smoothed loop period (s), see _run
        # Read on the control thread, served from here (each replaced whole, never mutated).
        self._sources: Dict[str, Dict[str, Any]] = {}   # name -> {age, seq}
        self._seq_changed: Dict[str, Any] = {}          # name -> (seq, monotonic when it changed)
        self._source_hz: Dict[str, Optional[float]] = {}
        self._cameras_seen: Tuple[str, ...] = ()       # cameras that gave an image, sorted
        self._depth_seen: Tuple[str, ...] = ()         # cameras that gave a depth image, sorted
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

    def _walk_facts(self) -> None:
        """How this robot is commanded: joint targets, or walk commands (a whole-body
        controller such as hiWBC's ``wbc`` layer, which owns the joints).

        A robot that takes ``BASE_VELOCITY`` but not ``POSITION`` is a walking robot: the
        page sends walk commands, and only its ``direct_joints`` (joints the controller
        leaves free) get sliders, sent along with each command.
        """
        from hirobot import ControlMode

        modes = tuple(getattr(self.robot, "action_modes", ()) or ())
        self.joint_control = ControlMode.POSITION in modes
        self.walking = ControlMode.BASE_VELOCITY in modes and not self.joint_control
        direct = list(getattr(self.robot, "direct_joints", ()) or ()) if self.walking else []
        limits = getattr(self.robot, "base_velocity_limits", None) if self.walking else None
        #: An assembly with a ``wbc`` layer on one top-level part (hiRobot 0.0.9's
        #: ``PartView.layer``): that part walks, the other parts take joint targets.
        self.walk_part: Optional[str] = None
        self._joint_parts: List[Tuple[str, List[int]]] = []   # (part, robot joint indices)
        if not modes:
            found = self._find_walk_part()
            if found is not None:
                self.walk_part, layer, self._joint_parts = found
                self.walking = True
                prefix = self.walk_part + "/"
                direct = [prefix + n for n in layer.direct_joints]
                direct += [self.joint_names[i] for _, idx in self._joint_parts for i in idx]
                limits = layer.get("base_velocity_limits")
        self.direct_joints: List[str] = [n for n in direct if n in self.joint_names]
        self._direct_idx = [self.joint_names.index(n) for n in self.direct_joints]
        # Per axis (min, max), in the unit the robot's base_velocity takes (hiWBC 0.0.4's
        # WbcRobot.base_velocity_limits); a robot that reports none gets VELOCITY_LIMITS.
        self.velocity_limits = _velocity_limits(limits)
        self._velocity: Optional[np.ndarray] = None   # the page's walk command
        self._velocity_at = 0.0                        # monotonic when it arrived
        self._was_walking = False                      # the last tick sent a walk command

    def _velocity_joint_facts(self, emb: Any) -> None:
        """The joints the page drives by velocity (:func:`velocity_driven`), with their
        slider limit: joint control only (a walking controller owns the wheels), and only
        on a robot that takes ``Action.joint_velocity``."""
        #: name -> limit (rad/s), in joint order
        self.velocity_joints: Dict[str, float] = {}
        if self.joint_control and not self.walking and bool(
                getattr(self.robot, "accepts_joint_velocity", False)):
            for j in emb.joints:
                if velocity_driven(j):
                    lim = getattr(j, "velocity_limit", None)
                    self.velocity_joints[j.name] = float(lim) if lim else JOINT_VELOCITY_LIMIT
        self._vel_idx = [self.joint_names.index(n) for n in self.velocity_joints]
        self._joint_vel: Optional[np.ndarray] = None   # the page's wheel command, per _vel_idx
        self._joint_vel_at = 0.0                        # monotonic when it arrived

    def _find_walk_part(self) -> Optional[Tuple[str, Any, List[Tuple[str, List[int]]]]]:
        """``(part, layer view, joint parts)`` of an assembly hiApp can walk, else ``None``.

        Walkable: exactly one top-level part carries a ``wbc`` layer that takes
        ``BASE_VELOCITY``, and every other top-level part takes ``POSITION``. Anything
        else (nested layers, a part hiApp cannot command) stays read-only.
        """
        from hirobot import ControlMode

        parts = getattr(self.robot.embodiment, "parts", None) or {}
        part = getattr(self.robot, "part", None)
        if not getattr(self.robot, "accepts_parts", False) or not callable(part):
            return None
        top = [p for p in parts if p and "/" not in p]
        walk: List[Tuple[str, Any]] = []
        joint_parts: List[Tuple[str, List[int]]] = []
        covered = 0
        for path in top:
            a, b = parts[path].joints
            covered += b - a
            view = part(path)
            layer = getattr(view, "layer", None)
            if layer is not None:
                if layer.type != "wbc" or ControlMode.BASE_VELOCITY not in layer.action_modes:
                    return None
                walk.append((path, layer))
            elif ControlMode.POSITION in tuple(view.action_modes or ()):
                joint_parts.append((path, list(range(a, b))))
            else:
                return None
        if len(walk) != 1 or covered != len(self.joint_names):
            return None
        return walk[0][0], walk[0][1], joint_parts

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
        self._walk_facts()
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
            self._velocity = self._joint_vel = None
        if lease is not None and lease.active:
            try:
                lease.hold()
            finally:
                lease.release()

    def _preempted(self, lease: Any) -> None:
        self.lease_note = f"preempted by {lease.preempted_by}"
        with self._lock:
            self._target = self._sent = None
            self._velocity = self._joint_vel = None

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
            self._velocity = self._joint_vel = None

    def align(self) -> None:
        self._need_control()
        self._align()

    def set_targets(self, targets: Mapping[str, float]) -> None:
        self._need_control()
        unknown = [n for n in targets if n not in self.joint_names]
        if unknown:
            raise KeyError(f"unknown joints: {', '.join(unknown)}")
        if not self.joint_control:
            owned = [n for n in targets if n not in self.direct_joints]
            if owned:
                raise PermissionError(
                    f"the whole-body controller drives {', '.join(owned)}; walk it instead "
                    f"(free joints: {', '.join(self.direct_joints) or 'none'})")
        with self._lock:
            for name, value in targets.items():
                self._target[self.joint_names.index(name)] = float(value)

    def _need_control(self) -> None:
        if self.estopped:
            raise PermissionError("e-stopped: reset the robot first")
        if not self.has_control:
            raise PermissionError("take control first")

    def set_velocity(self, velocity: Any) -> None:
        """The page's walk command ``[vx, vy, wz]`` (body frame), clipped to the limits.

        Lasts ``VELOCITY_TIMEOUT``: the page repeats it while a key is held. All zeros
        stops the walk at once (the robot stands).
        """
        self._need_control()
        if not self.walking:
            raise PermissionError("this robot takes joint targets, not walk commands")
        v = np.asarray(velocity, dtype=float).reshape(-1)
        if v.shape != (3,) or not np.all(np.isfinite(v)):
            raise KeyError("velocity must be 3 finite numbers [vx, vy, wz]")
        v = _clip_velocity(v, self.velocity_limits)
        with self._lock:
            self._velocity = None if not np.any(v) else v
            self._velocity_at = time.monotonic()

    def set_joint_velocity(self, velocities: Mapping[str, float]) -> None:
        """The page's velocity targets (rad/s) for velocity-driven joints (``velocity_joints``),
        clipped to their limits; the others keep theirs.

        Lasts ``VELOCITY_TIMEOUT`` like a walk command: the page repeats it while a slider
        is held, and a joint goes back to 0 when it stops.
        """
        self._need_control()
        if self.walking:
            raise PermissionError("the whole-body controller drives the wheels; walk it instead")
        if not self.velocity_joints:
            raise PermissionError("this robot has no velocity-driven joints")
        bad = [n for n in velocities if n not in self.velocity_joints]
        if bad:
            raise KeyError(f"not velocity-driven joints: {', '.join(bad)}")
        vals = {n: float(v) for n, v in velocities.items()}
        if not all(np.isfinite(v) for v in vals.values()):
            raise KeyError("velocities must be finite numbers")
        names = list(self.velocity_joints)
        with self._lock:
            fresh = (self._joint_vel is not None
                     and time.monotonic() - self._joint_vel_at <= VELOCITY_TIMEOUT)
            cur = self._joint_vel.copy() if fresh else np.zeros(len(names))
            for n, v in vals.items():
                lim = self.velocity_joints[n]
                cur[names.index(n)] = min(max(v, -lim), lim)
            self._joint_vel = cur if np.any(cur) else None
            self._joint_vel_at = time.monotonic()

    def estop(self) -> None:
        self.estopped = True
        self.robot.estop()
        with self._lock:
            self._target = self._sent = None
            self._velocity = self._joint_vel = None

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
            # Smooth the period, not its inverse: on an uneven loop (a slow tick, then a
            # short wait) the mean of 1/dt is above the real rate (Jensen), 1/mean(dt) is not.
            self._dt_ema = loop_period(self._dt_ema, now - last)
            self.loop_hz = 1.0 / self._dt_ema
            last = now
            self._stop.wait(max(0.0, period - (now - t0)))

    def _tick(self, period: float) -> None:
        while self._calls:
            self._calls.popleft()()
        if self.walking:
            self._walk_tick(period)
            self._read_obs()
            return
        action = dq = None
        if self.has_control and not self.estopped:
            with self._lock:
                if self._target is not None:
                    step = self.max_speed * period
                    self._sent = self._sent + np.clip(self._target - self._sent, -step, step)
                    action = self._sent.copy()
                wv = self._joint_vel
                if wv is not None and time.monotonic() - self._joint_vel_at > VELOCITY_TIMEOUT:
                    wv = self._joint_vel = None     # the page stopped repeating it
            if action is not None and wv is not None:
                dq = np.zeros(len(action))
                dq[self._vel_idx] = wv
        if action is not None:
            from hirobot import Action, ControlMode

            # A velocity-driven joint (Joint.drive) follows dq*; the others get dq* = 0.
            self.lease.send_action(Action(mode=ControlMode.POSITION, joint_target=action,
                                          joint_velocity=dq))
        self._read_obs()

    def _walk_tick(self, period: float) -> None:
        """One tick of a walking robot (control thread).

        With a fresh walk command from the page: send ``BASE_VELOCITY``, the free joints'
        rate-limited targets riding along. When the command lapses or is zeroed: ``hold()``
        once, which a whole-body controller takes as "stand" (hiWBC: its stand reference;
        a zero velocity is not "stand" for every controller). Standing with free joints
        still moving: ``BASE_VELOCITY`` with only their targets. Otherwise nothing is sent,
        and a simulated robot gets ``idle_step()`` so its world, and a running layer skill,
        keep going.
        """
        from hirobot import Action, ControlMode

        sent = False
        if self.has_control and not self.estopped:
            now = time.monotonic()
            with self._lock:
                v = self._velocity
                if v is not None and now - self._velocity_at > VELOCITY_TIMEOUT:
                    v = self._velocity = None
                direct = None
                if self._target is not None and self._direct_idx:
                    step = self.max_speed * period
                    before = self._sent[self._direct_idx].copy()
                    self._sent = self._sent + np.clip(self._target - self._sent, -step, step)
                    direct = self._sent[self._direct_idx].copy()
                    if v is None and np.array_equal(direct, before):
                        direct = None   # standing and the free joints are where they go
            if self.walk_part is not None:
                sent = self._send_parts(v, direct)
            else:
                kw: Dict[str, Any] = {}
                if direct is not None:
                    kw = {"joint_names": list(self.direct_joints), "joint_target": direct}
                if v is not None:
                    self.lease.send_action(Action(mode=ControlMode.BASE_VELOCITY,
                                                  base_velocity=v, **kw))
                    self._was_walking = sent = True
                elif self._was_walking:
                    self._was_walking = False
                    self.lease.hold()       # the walk ended: stand
                    sent = True
                elif kw:
                    # Standing: free joints alone. hiWBC (d1609ec) takes BASE_VELOCITY
                    # without base_velocity as "update the free joints, keep the reference".
                    self.lease.send_action(Action(mode=ControlMode.BASE_VELOCITY, **kw))
                    sent = True
        if not sent and getattr(self.robot, "simulated", False):
            self._idle()

    def _send_parts(self, v: Optional[np.ndarray], direct: Optional[np.ndarray]) -> bool:
        """One walking tick of an assembly (see ``_find_walk_part``); whether it sent.

        One ``Action.parts`` from the root lease, so the gate and the arbiter see it:
        ``BASE_VELOCITY`` for the walking part (its free joints in its own names), and
        ``POSITION`` with all its joints for each other part. The walk ending is the
        whole lease's ``hold()``: the controller stands, the other parts keep their pose
        and the next tick sends their targets again.
        """
        from hirobot import Action, ControlMode

        if v is None and self._was_walking:
            self._was_walking = False
            self.lease.hold()
            return True
        if v is None and direct is None:
            return False
        values = {} if direct is None else dict(zip(self.direct_joints, direct))
        prefix = self.walk_part + "/"
        free = [n for n in self.direct_joints if n.startswith(prefix)]
        walk: Dict[str, Any] = {}
        if v is not None:
            walk["base_velocity"] = v
        if free and values:
            walk.update(joint_names=[n[len(prefix):] for n in free],
                        joint_target=np.array([values[n] for n in free]))
        actions: Dict[str, Any] = {}
        if walk:
            actions[self.walk_part] = Action(mode=ControlMode.BASE_VELOCITY, **walk)
        if values:
            for path, idx in self._joint_parts:
                actions[path] = Action(mode=ControlMode.POSITION, joint_target=np.array(
                    [values[self.joint_names[i]] for i in idx]))
        if not actions:
            return False
        self.lease.send_action(Action(parts=actions))
        self._was_walking = v is not None
        return True

    def _idle(self) -> None:
        """Let a simulated robot's time pass one period under its last command.

        ``robot.idle_step()`` (hiRobot 0.0.9): not a command, so it skips the arbiter and
        works whoever holds the robot (hiApp, or a layer skill such as ``dance``); no safety
        check, no audit entry. With an older hiRobot the simulated world waits until the
        next walk command.
        """
        idle = getattr(self.robot, "idle_step", None)
        if not callable(idle):
            return
        try:
            idle()
        except Exception as e:  # noqa: BLE001 - e.g. another holder steps it itself
            logger.debug("idle_step: %s", e)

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
        depth = getattr(obs, "depth", None) or {}
        if not set(depth) <= set(self._depth_seen):
            self._depth_seen = tuple(sorted(set(self._depth_seen) | set(depth)))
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

    def latest_depth(self, camera: str) -> Optional[np.ndarray]:
        """``camera``'s latest depth image (HxW metres, registered to its colour image)."""
        obs = self._obs
        return None if obs is None else (getattr(obs, "depth", None) or {}).get(camera)

    def depth_seen(self, camera: str) -> bool:
        """Whether ``camera`` has given at least one depth image since the session connected."""
        return camera in self._depth_seen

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
            "velocity": None if self._velocity is None else [float(x) for x in self._velocity],
        }
        if self.velocity_joints:
            wv = self._joint_vel
            if wv is not None and time.monotonic() - self._joint_vel_at > VELOCITY_TIMEOUT:
                wv = None
            out["joint_velocity_cmd"] = {n: 0.0 if wv is None else float(wv[k])
                                         for k, n in enumerate(self.velocity_joints)}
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
            depth=sorted(getattr(obs, "depth", None) or {}),
            extra=_extra(getattr(obs, "extra", None)),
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
            # The picker's name, and the motion control it runs ("none": joint control).
            "config_name": self.name,
            "motion": self.motion,
            "kind": getattr(emb.kind, "value", str(emb.kind)),
            "floating_base": bool(emb.floating_base), "control_hz": self.hz,
            "joints": joints, "parts": parts,
            "cameras": [c.name for c in emb.cameras],
            # The cameras that have given an image so far (a toy body's stand-ins never do).
            "cameras_with_frames": list(self._cameras_seen),
            # Cameras declared RGB-D (``depth: true``), and those that have given a depth image.
            "depth_cameras": [c.name for c in emb.cameras if getattr(c, "depth", False)],
            "cameras_with_depth": list(self._depth_seen),
            "end_effectors": [e.name for e in emb.end_effectors],
            "action_modes": [getattr(m, "value", str(m))
                             for m in getattr(self.robot, "action_modes", ())],
            "skills": skills, "simulated": bool(getattr(self.robot, "simulated", False)),
            "sim_backend": self.sim_backend, "sim_error": self.sim_error,
            "max_speed": self.max_speed,
            # A walking robot (whole-body control): walk commands, sliders only for its free joints.
            "joint_control": self.joint_control, "walking": self.walking,
            "direct_joints": list(self.direct_joints),
            # Joints driven by velocity (wheels) in joint control: name -> slider limit (rad/s).
            "velocity_joints": dict(self.velocity_joints),
            "velocity_limits": [[float(lo), float(hi)] for lo, hi in self.velocity_limits],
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
