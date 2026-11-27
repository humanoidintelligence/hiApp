"""The robot's 3D model for the web view: its model file's visual geoms, meshes and body poses.

hiApp loads the body's model file (the ``model:`` of the robot config's one body, an MJCF
or a URDF — MuJoCo's ``from_xml_path`` compiles either) into a MuJoCo model of its own,
used only for forward kinematics (``mj_kinematics``). It never
touches the robot or its simulator: the joint positions come from the session's latest
observation, matched by name the way hiRobot's MuJoCo driver matches them (``name`` or
``name_joint``). Joints the model lacks are skipped; joints with no reading keep the
model's default position. A free joint takes the observed base orientation; its
position stays where the model puts it.

A config with several bodies (two arms) has no one model file: hiApp composes them the way
the simulation world does (:func:`hirobot.sim.world_spec.world_spec`: each body at its
placement, its names prefixed ``left/``), without the simulation's floor or light. Its
joints match the robot's prefixed names. With more than one free joint the observation's
base orientation belongs to no one of them, so each stays at its placed pose.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import re
import struct
import threading
import weakref
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

logger = logging.getLogger(__name__)

#: MuJoCo geom types the web view draws (mjtGeom values), by name.
GEOM_TYPES = {0: "plane", 2: "sphere", 3: "capsule", 4: "ellipsoid", 5: "cylinder", 6: "box",
              7: "mesh"}
#: A geom's rgba when the MJCF does not set it; a material's rgba then applies.
DEFAULT_RGBA = (0.5, 0.5, 0.5, 1.0)
#: MuJoCo's viewer hides geom groups from this one up by default (collision geoms, mostly).
HIDDEN_GROUP = 3


#: Longest ``detail`` the UI gets; the log keeps the whole text.
DETAIL_MAX = 200
# A file path (absolute, or from ~): the UI gets its last part only.
_PATH = re.compile(r"(?<![\w.~-])(?:~|\.\.?)?/(?:[^\s'\"/:,;()\[\]{}]+/)*([^\s'\"/:,;()\[\]{}]*)")


def safe_detail(text: str) -> str:
    """``text`` for the browser: file paths cut to their base names, at most ``DETAIL_MAX``."""
    text = _PATH.sub(lambda m: m.group(1), str(text)).strip()
    return text if len(text) <= DETAIL_MAX else text[:DETAIL_MAX - 1] + "…"


class Unavailable:
    """No model for this session; ``reason`` is a short code for the UI and logs.

    ``detail`` is the full text for the log; ``/api/model`` sends ``shown`` when given, else
    :func:`safe_detail` of it.
    """

    def __init__(self, reason: str, detail: str = "", shown: Optional[str] = None) -> None:
        self.reason = reason
        self.detail = detail
        self.shown = shown

    def describe(self) -> Dict[str, Any]:
        shown = self.shown if self.shown is not None else self.detail
        return {"available": False, "reason": self.reason, "detail": safe_detail(shown)}


def _error(e: BaseException) -> str:
    return f"{type(e).__name__}: {e}"


#: Model file kinds MuJoCo's ``from_xml_path`` compiles directly, so the web view can draw them.
DRAWABLE_KINDS = ("mjcf", "urdf")


def model_file(config: str) -> Union[str, Unavailable]:
    """The drawable model file of ``config``'s one body (an MJCF or URDF), or why there is none.

    A URDF that points at meshes with ``package://`` needs its ``ref.package_roots`` to resolve
    them; the built-in URDF bodies use relative paths, so that case is not handled yet. Such a
    URDF would reach :class:`Model` and fail there with ``load_failed`` (a missing mesh).
    """
    import hirobot

    try:
        hirobot.load_embodiment(config)
    except Exception as e:  # noqa: BLE001 - a config that loads for make_robot loads here
        return Unavailable("config", _error(e))
    try:
        ref = hirobot.model_path(config)
    except ValueError as e:  # none, or more than one body
        return Unavailable("multi_body", _error(e))
    if ref is None:
        return Unavailable("no_model")
    if ref.kind not in DRAWABLE_KINDS:  # some other model format MuJoCo cannot read here
        return Unavailable("no_model", f"{ref.kind} only")
    path = ref.path
    if not os.path.isfile(path):
        return Unavailable("missing_file", path, shown=os.path.basename(path))
    return path


def load(config: str, joint_names: Sequence[str]) -> Union["Model", Unavailable]:
    """The model of ``config``'s body, or :class:`Unavailable` (never raises)."""
    try:
        import mujoco  # noqa: F401
    except ImportError as e:
        return Unavailable("no_mujoco", _error(e))
    path = model_file(config)
    if isinstance(path, Unavailable) and path.reason == "multi_body":
        return _load_world(config, joint_names, path)
    if isinstance(path, Unavailable):
        return path
    try:
        return Model(path, joint_names)
    except Exception as e:  # noqa: BLE001 - a missing mesh file, a bad MJCF
        return Unavailable("load_failed", _error(e))


def _load_world(config: str, joint_names: Sequence[str],
                why: Unavailable) -> Union["Model", Unavailable]:
    """Every body of a multi-body ``config`` in one model, or why not (``why`` when it has
    no bodies or one without a model, as before)."""
    try:
        from hirobot.sim.world_spec import world_spec
    except ImportError:  # a hiRobot without it
        return why
    try:
        spec, _ = world_spec(config)
    except FileNotFoundError as e:
        name = os.path.basename(getattr(e, "filename", None) or "") or ""
        return Unavailable("missing_file", _error(e), shown=name or None)
    except Exception as e:  # noqa: BLE001 - no body, a body without a model, a bad placement
        return Unavailable(why.reason, f"{why.detail}; {_error(e)}")
    try:
        return Model(spec.compile(), joint_names)
    except Exception as e:  # noqa: BLE001 - a missing mesh file, a bad MJCF
        return Unavailable("load_failed", _error(e))


class Model:
    """A model file (MJCF or URDF) compiled for drawing: visual geoms, meshes, and body poses.

    ``source`` is the file's path, or an already compiled ``mujoco.MjModel`` (several bodies
    composed into one).
    """

    def __init__(self, source: Any, joint_names: Sequence[str]) -> None:
        import mujoco

        self._mj = mujoco
        m = self.m = (mujoco.MjModel.from_xml_path(source) if isinstance(source, (str, os.PathLike))
                      else source)
        self._d = mujoco.MjData(m)
        self._lock = threading.Lock()
        self.joint_names = list(joint_names)
        # Embodiment joint index -> qpos address, for the 1-DoF joints the model has.
        one_dof = (int(mujoco.mjtJoint.mjJNT_HINGE), int(mujoco.mjtJoint.mjJNT_SLIDE))
        pairs = []
        for i, name in enumerate(self.joint_names):
            for cand in (name, f"{name}_joint"):
                jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, cand)
                if jid >= 0:
                    break
            if jid >= 0 and int(m.jnt_type[jid]) in one_dof:
                pairs.append((i, int(m.jnt_qposadr[jid])))
        self._idx = np.array([p[0] for p in pairs], dtype=int)
        self._qadr = np.array([p[1] for p in pairs], dtype=int)
        matched = {p[0] for p in pairs}
        #: Embodiment joints the model has no joint for.
        self.unmatched = [n for i, n in enumerate(self.joint_names) if i not in matched]
        free = [j for j in range(m.njnt) if int(m.jnt_type[j]) == int(mujoco.mjtJoint.mjJNT_FREE)]
        #: qpos address of the free joint the base orientation drives: the only one, else none.
        self._fq: Optional[int] = int(m.jnt_qposadr[free[0]]) if len(free) == 1 else None
        self._geoms = self._visual_geoms()
        self.bodies: List[int] = sorted({int(m.geom_bodyid[g]) for g in self._geoms})
        self._meshes: List[bytes] = [self._encode_mesh(i) for i in range(m.nmesh)]
        self._gz: Dict[int, bytes] = {}
        self._desc = self._describe()
        h = hashlib.sha1(json.dumps(self._desc, sort_keys=True).encode())
        for b in self._meshes:
            h.update(b)
        #: Changes whenever the drawing would: mesh URLs carry it so browsers may cache them.
        self.key = h.hexdigest()[:16]

    # ----------------------------------------------------------------- geometry

    def _visual_geoms(self) -> List[int]:
        """Geoms to draw: the visual-only ones (no collisions) when the MJCF marks any.

        Many MJCFs carry each part twice, a visual mesh with ``contype`` and
        ``conaffinity`` 0 and a collision copy; drawing both doubles every part.
        Without visual-only geoms, the groups MuJoCo's viewer shows by default.
        """
        m = self.m
        cand = [g for g in range(m.ngeom)
                if m.geom_bodyid[g] != 0 and int(m.geom_type[g]) in GEOM_TYPES
                and m.geom_rgba[g][3] > 0]
        visual = [g for g in cand if m.geom_contype[g] == 0 and m.geom_conaffinity[g] == 0]
        if visual:
            return visual
        shown = [g for g in cand if m.geom_group[g] < HIDDEN_GROUP]
        return shown or cand

    def _rgba(self, g: int) -> List[float]:
        m = self.m
        rgba = m.geom_rgba[g]
        mat = int(m.geom_matid[g])
        if mat >= 0 and np.allclose(rgba, DEFAULT_RGBA):
            rgba = m.mat_rgba[mat]
        return [round(float(v), 4) for v in rgba]

    def _encode_mesh(self, i: int) -> bytes:
        """``<u4 nvert, <u4 nface``, then ``nvert*3`` float32 and ``nface*3`` uint32, little-endian."""
        m = self.m
        va, vn = int(m.mesh_vertadr[i]), int(m.mesh_vertnum[i])
        fa, fn = int(m.mesh_faceadr[i]), int(m.mesh_facenum[i])
        verts = np.ascontiguousarray(m.mesh_vert[va:va + vn], dtype="<f4")
        faces = np.ascontiguousarray(m.mesh_face[fa:fa + fn], dtype="<u4")
        return struct.pack("<II", vn, fn) + verts.tobytes() + faces.tobytes()

    def _describe(self) -> Dict[str, Any]:
        m = self.m
        slot = {b: k for k, b in enumerate(self.bodies)}
        geoms = []
        for g in self._geoms:
            kind = GEOM_TYPES[int(m.geom_type[g])]
            geoms.append({
                "body": slot[int(m.geom_bodyid[g])], "type": kind,
                "size": [round(float(v), 6) for v in m.geom_size[g]],
                "pos": [round(float(v), 6) for v in m.geom_pos[g]],
                "quat": [round(float(v), 6) for v in m.geom_quat[g]],  # [w, x, y, z]
                "rgba": self._rgba(g),
                "mesh": int(m.geom_dataid[g]) if kind == "mesh" else None,
            })
        return {"available": True,
                "bodies": [m.body(b).name or f"body{b}" for b in self.bodies],
                "geoms": geoms, "meshes": int(m.nmesh)}

    def describe(self) -> Dict[str, Any]:
        """``/api/model``: bodies, the geoms on them (in body frames), the mesh count, the key."""
        return {**self._desc, "key": self.key, "unmatched_joints": self.unmatched}

    def mesh(self, i: int, compressed: bool = False) -> bytes:
        """Mesh ``i`` encoded for the browser (gzip-compressed when ``compressed``)."""
        if not 0 <= i < len(self._meshes):
            raise IndexError(f"no mesh {i}; the model has {len(self._meshes)}")
        if not compressed:
            return self._meshes[i]
        with self._lock:
            if i not in self._gz:
                self._gz[i] = gzip.compress(self._meshes[i], compresslevel=6, mtime=0)
            return self._gz[i]

    # ----------------------------------------------------------------- pose

    def pose(self, joint_pos: Optional[Sequence[Optional[float]]],
             base_orientation: Optional[Sequence[float]] = None) -> np.ndarray:
        """Each drawn body's ``[x, y, z, qw, qx, qy, qz]`` in the world, one row per body.

        ``joint_pos`` is in the embodiment's joint order (``None`` / NaN: no reading);
        ``base_orientation`` is ``[x, y, z, w]`` like hiRobot's observation.
        """
        m, d, mj = self.m, self._d, self._mj
        with self._lock:
            d.qpos[:] = m.qpos0
            if joint_pos is not None and len(self._idx):
                q = np.array([np.nan if v is None else v for v in joint_pos], dtype=float)
                if len(q) == len(self.joint_names):
                    vals = q[self._idx]
                    ok = np.isfinite(vals)
                    d.qpos[self._qadr[ok]] = vals[ok]
            if self._fq is not None and base_orientation is not None:
                b = np.asarray(base_orientation, dtype=float)
                n = np.linalg.norm(b)
                if b.shape == (4,) and np.isfinite(n) and n > 0:
                    d.qpos[self._fq + 3:self._fq + 7] = b[[3, 0, 1, 2]] / n  # MuJoCo [w, x, y, z]
            mj.mj_kinematics(m, d)
            return np.hstack([d.xpos[self.bodies], d.xquat[self.bodies]])


def quat_from_rpy(rpy: Optional[Sequence[float]]) -> Optional[List[float]]:
    """``[x, y, z, w]`` of roll, pitch, yaw (rad), the inverse of the session's ``base_rpy``."""
    if rpy is None or any(v is None for v in rpy):
        return None
    r, p, y = (float(v) / 2 for v in rpy)
    cr, sr, cp, sp, cy, sy = np.cos(r), np.sin(r), np.cos(p), np.sin(p), np.cos(y), np.sin(y)
    return [sr * cp * cy - cr * sp * sy, cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy, cr * cp * cy + sr * sp * sy]


Entry = Union[Model, Unavailable]


class Cache:
    """The model of the current session, built on first use and dropped with the session."""

    def __init__(self, build=load) -> None:
        self._build = build
        self._lock = threading.Lock()
        self._ref: Optional[Tuple[Any, Entry]] = None  # (weakref to the session, its entry)

    def get(self, session: Any) -> Entry:
        with self._lock:
            if self._ref is not None and self._ref[0]() is session:
                return self._ref[1]
            self._ref = None  # let the last session's model go before building the next
            entry = self._build(session.config, session.joint_names)
            if isinstance(entry, Unavailable):  # built once per session, so logged once
                logger.warning("no 3D model for %s (%s): %s", session.config, entry.reason,
                               entry.detail or "-")
            self._ref = (weakref.ref(session), entry)
            return entry

    def drop(self) -> None:
        with self._lock:
            self._ref = None
