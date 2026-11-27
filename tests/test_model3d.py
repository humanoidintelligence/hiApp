"""The 3D model view's backend: an MJCF's visual geoms, meshes and poses from joint positions."""

import gzip
import os
import struct
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from hiapp import model3d
from hiapp.server import create_app
from hiapp.session import _rpy

mujoco = pytest.importorskip("mujoco")

# A tetrahedron (4 vertices, 4 faces), written as binary STL: MuJoCo reads no ASCII STL.
TET = [((0, 0, 0), (0, 0.1, 0), (0.1, 0, 0)), ((0, 0, 0), (0.1, 0, 0), (0, 0, 0.1)),
       ((0, 0, 0), (0, 0, 0.1), (0, 0.1, 0)), ((0.1, 0, 0), (0, 0.1, 0), (0, 0, 0.1))]


def _stl(tris):
    out = b"\0" * 80 + struct.pack("<I", len(tris))
    for tri in tris:
        out += struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *v) for v in tri) + b"\0\0"
    return out

# Two bodies under a free joint: a box (visual) with its collision copy, and an arm on
# a hinge named "elbow_joint" (the embodiment calls it "elbow") carrying a mesh and a
# slide "lift" matched by its bare name.
MJCF = """<mujoco model="tiny">
  <asset><mesh name="tet" file="tet.stl"/></asset>
  <worldbody>
    <body name="base" pos="0 0 1">
      <freejoint name="root"/>
      <geom type="box" size="0.1 0.2 0.3" contype="0" conaffinity="0" rgba="1 0 0 1"/>
      <geom type="box" size="0.1 0.2 0.3"/>
      <body name="arm" pos="0 0 0.3">
        <joint name="elbow_joint" type="hinge" axis="0 1 0"/>
        <geom type="mesh" mesh="tet" pos="0.5 0 0" contype="0" conaffinity="0"/>
        <body name="tip" pos="0.5 0 0">
          <joint name="lift" type="slide" axis="0 0 1"/>
          <geom type="sphere" size="0.05" contype="0" conaffinity="0"/>
        </body>
      </body>
    </body>
  </worldbody>
</mujoco>
"""


@pytest.fixture
def tiny(tmp_path):
    (tmp_path / "tet.stl").write_bytes(_stl(TET))
    path = tmp_path / "tiny.xml"
    path.write_text(MJCF)
    return model3d.Model(str(path), ["lift", "elbow", "not_in_model"])


def test_visual_geoms_only_and_joint_names(tiny):
    d = tiny.describe()
    assert d["available"] and d["bodies"] == ["base", "arm", "tip"]
    # The box's collision copy is not drawn.
    assert [g["type"] for g in d["geoms"]] == ["box", "mesh", "sphere"]
    box = d["geoms"][0]
    assert box["size"] == [0.1, 0.2, 0.3] and box["rgba"] == [1.0, 0.0, 0.0, 1.0]
    assert d["geoms"][1]["mesh"] == 0 and d["meshes"] == 1
    # "elbow" matched "elbow_joint", "lift" its own name.
    assert d["unmatched_joints"] == ["not_in_model"]


def test_pose_follows_joints_and_base(tiny):
    rest = tiny.pose(None)
    assert rest.shape == (3, 7)
    np.testing.assert_allclose(rest[0], [0, 0, 1, 1, 0, 0, 0], atol=1e-9)
    np.testing.assert_allclose(rest[2, :3], [0.5, 0, 1.3], atol=1e-9)
    # Elbow +90 deg about y swings the tip from +x to -z; lift raises it along the arm's z.
    bent = tiny.pose([0.0, np.pi / 2, 7.0])
    np.testing.assert_allclose(bent[2, :3], [0, 0, 0.8], atol=1e-9)
    lifted = tiny.pose([0.1, None, None])  # None: no reading, the elbow keeps its default
    np.testing.assert_allclose(lifted[2, :3], [0.5, 0, 1.4], atol=1e-9)
    nan = tiny.pose([float("nan"), float("nan"), 0.0])
    np.testing.assert_allclose(nan, rest, atol=1e-9)
    # Base yawed 90 deg ([x, y, z, w]): the tip goes to +y; the base stays where it was.
    s = np.sqrt(0.5)
    yawed = tiny.pose(None, [0, 0, s, s])
    np.testing.assert_allclose(yawed[0, :3], [0, 0, 1], atol=1e-9)
    np.testing.assert_allclose(yawed[2, :3], [0, 0.5, 1.3], atol=1e-9)
    np.testing.assert_allclose(yawed[0, 3:], [s, 0, 0, s], atol=1e-9)  # MuJoCo [w, x, y, z]


def test_mesh_bytes(tiny):
    raw = tiny.mesh(0)
    nv, nf = struct.unpack_from("<II", raw)
    assert (nv, nf) == (int(tiny.m.mesh_vertnum[0]), int(tiny.m.mesh_facenum[0]))
    assert nf == 4 and nv >= 4
    assert len(raw) == 8 + nv * 12 + nf * 12
    faces = np.frombuffer(raw, dtype="<u4", offset=8 + nv * 12)
    assert faces.max() < nv
    assert gzip.decompress(tiny.mesh(0, compressed=True)) == raw
    with pytest.raises(IndexError):
        tiny.mesh(1)


def test_rpy_round_trip():
    q0 = np.array([0.1, -0.2, 0.3, 0.927]) / np.linalg.norm([0.1, -0.2, 0.3, 0.927])
    q = model3d.quat_from_rpy(_rpy(q0))
    assert abs(abs(np.dot(q, q0)) - 1) < 1e-9
    assert model3d.quat_from_rpy(None) is None


def _body(**model):
    body = {"device": "body", "joints": [{"name": "j"}]}
    if model:
        body["model"] = model
    return {"assembly": {"parts": {"body": body}}}


def test_no_model_is_not_an_error(tmp_path):
    d = model3d.load("not_a_config", []).describe()
    assert d["available"] is False and d["reason"] == "config"
    assert "not_a_config" in d["detail"]
    # A body whose MJCF is not there.
    gone = str(tmp_path / "gone.xml")
    assert model3d.model_file(_body(mjcf=gone)).reason == "missing_file"
    # An MJCF that does not compile (a mesh that is not defined).
    bad = tmp_path / "bad.xml"
    bad.write_text("<mujoco><worldbody><body><geom type='mesh' mesh='x'/></body></worldbody></mujoco>")
    with pytest.raises(Exception):
        model3d.Model(str(bad), [])


@pytest.mark.parametrize("config, reason, ext", [
    ("unitree_g1", None, ".xml"),     # an MJCF, once downloaded
    ("fourier_gr1t1", None, ".urdf"), # a URDF body: MuJoCo compiles it directly
    ("ur5e_dual", "multi_body", None),
    ("agibot_g1", "no_model", None),  # a config hirobot has no body model for
    ("no_such_config", "config", None),
])
def test_model_file_of_built_in_configs(config, reason, ext):
    got = model3d.model_file(config)
    if reason is None:
        if isinstance(got, model3d.Unavailable) and got.reason == "missing_file":
            pytest.skip(f"the {config} model is not downloaded")
        assert isinstance(got, str) and got.endswith(ext) and os.path.isfile(got)
    else:
        assert isinstance(got, model3d.Unavailable) and got.reason == reason


def test_urdf_body_is_drawable(tmp_path):
    # A body given only a URDF is still drawable: MuJoCo reads URDF as well as MJCF, so model_file
    # returns its path (not an Unavailable). An unreadable URDF would fail later, in Model.
    urdf = tmp_path / "body.urdf"
    urdf.write_text("<robot name='b'><link name='base'/></robot>")
    got = model3d.model_file(_body(urdf=str(urdf)))
    assert got == str(urdf)


def test_unknown_model_kind_is_no_model(monkeypatch, tmp_path):
    # A model file in some format MuJoCo cannot read here is reported as no_model, with the kind
    # in the detail but no path leaking to the browser.
    import hirobot

    class Ref:
        kind, path, package_roots = "sdf", str(tmp_path / "body.sdf"), {}

    monkeypatch.setattr(hirobot, "load_embodiment", lambda c: None)
    monkeypatch.setattr(hirobot, "model_path", lambda c: Ref())
    got = model3d.model_file("whatever")
    assert got.reason == "no_model" and got.detail == "sdf only"
    assert str(tmp_path) not in got.describe()["detail"]


def test_unavailable_json_says_why_without_paths(tmp_path):
    home = os.path.expanduser("~")
    # A missing file: its base name only.
    gone = tmp_path / "deep" / "gone.xml"
    d = model3d.load(_body(mjcf=str(gone)), []).describe()
    assert d == {"available": False, "reason": "missing_file", "detail": "gone.xml"}
    # No MJCF in the config.
    assert model3d.load(_body(), []).describe() == {"available": False, "reason": "no_model",
                                                    "detail": ""}
    # An MJCF whose mesh file is missing: the error class and message, paths cut.
    bad = tmp_path / "bad.xml"
    bad.write_text(f"<mujoco><asset><mesh name='m' file='{tmp_path}/nope.stl'/></asset>"
                   "<worldbody><body><geom type='mesh' mesh='m'/></body></worldbody></mujoco>")
    u = model3d.load(_body(mjcf=str(bad)), [])
    d = u.describe()
    assert d["reason"] == "load_failed" and "nope.stl" in d["detail"]
    assert str(tmp_path) in u.detail  # the log keeps the whole text
    for v in (d["detail"], model3d.safe_detail(u.detail)):
        assert str(tmp_path) not in v and home not in v and "/" not in v
    # Long texts are cut; words with a slash that are not paths stay.
    assert len(model3d.safe_detail("x" * 1000)) == model3d.DETAIL_MAX
    assert model3d.safe_detail("['left/body', 'right/body'] 1/2") == "['left/body', 'right/body'] 1/2"
    assert model3d.safe_detail(f"see {home}/.hiapp/a.yaml and ~/b/c.xml") == "see a.yaml and c.xml"


def test_unavailable_logged_once_per_session(caplog):
    class S:
        config, joint_names = "cfg", []

    cache = model3d.Cache(build=lambda c, j: model3d.Unavailable("load_failed", "/x/y/z.stl"))
    s = S()
    with caplog.at_level("WARNING", logger="hiapp.model3d"):
        cache.get(s), cache.get(s), cache.get(s)
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 1 and "load_failed" in lines[0] and "/x/y/z.stl" in lines[0]


def test_cache_is_per_session():
    built = []

    class S:
        def __init__(self, config):
            self.config, self.joint_names = config, []

    cache = model3d.Cache(build=lambda c, j: built.append(c) or model3d.Unavailable(c))
    a, b = S("a"), S("b")
    assert cache.get(a) is cache.get(a) and built == ["a"]
    cache.get(b)
    assert built == ["a", "b"]
    cache.drop()
    cache.get(b)
    assert built == ["a", "b", "b"]


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c
        c.delete("/api/session")


def test_api_without_session(client):
    assert client.get("/api/model").status_code == 409
    assert client.get("/api/model/pose").status_code == 409


def test_api_says_why_there_is_no_model(client):
    # agibot_g1 is a config hirobot has no body model for: the API says so without a model or pose.
    assert client.post("/api/session", json={"config": "agibot_g1", "mode": "sim"}).status_code == 200
    assert client.get("/api/model").json() == {"available": False, "reason": "no_model",
                                               "detail": ""}
    assert client.get("/api/model/pose").status_code == 404


def test_api_on_toy_session(client):
    assert client.post("/api/session", json={"config": "unitree_g1", "mode": "sim"}).status_code == 200
    info = client.get("/api/model").json()
    if not info["available"]:  # the G1 MJCF is not downloaded here
        assert info["reason"] == "missing_file" and "/" not in info["detail"]
        assert client.get("/api/model/pose").status_code == 404
        assert client.get("/api/model/mesh/0").status_code == 404
        return
    pose = client.get("/api/model/pose").json()
    assert pose["key"] == info["key"] and len(pose["pose"]) == len(info["bodies"])
    r = client.get(f"/api/model/mesh/0?k={info['key']}")
    assert r.headers["content-type"] == "application/octet-stream"
    nv, nf = struct.unpack_from("<II", r.content)
    assert len(r.content) == 8 + 12 * (nv + nf)
    etag = r.headers["etag"]
    assert client.get("/api/model/mesh/0", headers={"if-none-match": etag}).status_code == 304
    assert client.get("/api/model/mesh/0?k=stale").status_code == 409
    assert client.get(f"/api/model/mesh/{info['meshes']}").status_code == 404


def test_auth_guards_model_routes(tmp_path):
    from hiapp.auth import UserStore

    with TestClient(create_app(users=UserStore(tmp_path / "users.json"))) as c:
        for path in ("/api/model", "/api/model/pose", "/api/model/mesh/0"):
            assert c.get(path).status_code == 401


G1_MJCF = os.path.expanduser(
    "~/.cache/hirobot/assets/unitree_ros/robots/g1_description/g1_29dof_rev_1_0.xml")


@pytest.mark.skipif(not os.path.isfile(G1_MJCF), reason="G1 MJCF not downloaded")
def test_g1_model_moves_with_the_elbow(client):
    assert client.post("/api/session",
                       json={"config": "unitree_g1_mujoco", "mode": "sim"}).status_code == 200
    info = client.get("/api/model").json()
    assert info["available"] and info["unmatched_joints"] == []
    assert len(info["geoms"]) == info["meshes"] == 35  # visual meshes only, no collision copies
    hand = info["bodies"].index("left_wrist_yaw_link")
    before = client.get("/api/model/pose").json()["pose"][hand]
    s = client.app.state.sessions["session"]
    q = s.snapshot()["joint_pos"][s.joint_names.index("left_elbow")]
    client.post("/api/targets", json={"targets": {"left_elbow": q - 0.6}})
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5:
        after = client.get("/api/model/pose").json()["pose"][hand]
        if np.linalg.norm(np.subtract(after[:3], before[:3])) > 0.05:
            break
        time.sleep(0.1)
    assert np.linalg.norm(np.subtract(after[:3], before[:3])) > 0.05


GR1_URDF = os.path.expanduser(
    "~/.cache/hirobot/assets/fourier/Wiki-GRx-Models/GRX/GR1/gr1t1/urdf/"
    "gr1t1_fourier_hand_6dof.urdf")


@pytest.mark.skipif(not os.path.isfile(GR1_URDF), reason="GR1 URDF not downloaded")
def test_urdf_body_renders_over_the_api(client):
    # A URDF-only body (Fourier GR1) renders like an MJCF one: MuJoCo compiles the URDF, so the
    # model has geoms, meshes and a mesh payload, with every joint matched.
    assert client.post("/api/session",
                       json={"config": "fourier_gr1t1", "mode": "sim"}).status_code == 200
    info = client.get("/api/model").json()
    assert info["available"] and info["unmatched_joints"] == []
    assert info["geoms"] and info["meshes"]
    r = client.get(f"/api/model/mesh/0?k={info['key']}")
    assert r.headers["content-type"] == "application/octet-stream"
    nv, nf = struct.unpack_from("<II", r.content)
    assert len(r.content) == 8 + 12 * (nv + nf)


TWO_FREE = """<mujoco model="two">
  <worldbody>
    <body name="a" pos="0 1 0"><freejoint name="fa"/><geom type="sphere" size="0.1"/></body>
    <body name="b" pos="0 -1 0"><freejoint name="fb"/><geom type="sphere" size="0.1"/></body>
  </worldbody>
</mujoco>
"""


def test_several_free_joints_keep_their_placed_pose(tmp_path):
    # Two floating bodies: the observed base orientation belongs to neither, so both stay put
    # (before, the first one alone took it).
    path = tmp_path / "two.xml"
    path.write_text(TWO_FREE)
    m = model3d.Model(str(path), [])
    turned = m.pose(None, base_orientation=[0.0, 0.0, 1.0, 0.0])  # half a turn about z
    np.testing.assert_allclose(turned, m.pose(None), atol=1e-12)
    np.testing.assert_allclose(turned[:, 3:], [[1, 0, 0, 0]] * 2, atol=1e-12)


def test_model_from_a_compiled_model(tiny):
    # Model also takes an MjModel (several bodies composed by hirobot's world_spec).
    m = model3d.Model(tiny.m, ["lift", "elbow"])
    assert m.describe()["bodies"] == ["base", "arm", "tip"] and m.unmatched == []


UR5E_MJCF = os.path.expanduser("~/.cache/hirobot/assets/menagerie/universal_robots_ur5e/ur5e.xml")
FR3_MJCF = os.path.expanduser("~/.cache/hirobot/assets/menagerie/franka_fr3/fr3_hirobot.xml")


@pytest.mark.parametrize("config, needs", [
    ("ur5e_dual", [UR5E_MJCF]),
    ("franka_ur5e_dual", [UR5E_MJCF, FR3_MJCF]),
])
def test_multi_body_config_draws_every_body(config, needs):
    pytest.importorskip("hirobot.sim.world_spec")
    if not all(os.path.isfile(p) for p in needs):
        pytest.skip(f"the {config} models are not downloaded")
    import hirobot

    names = hirobot.load_embodiment(config).joint_names
    m = model3d.load(config, names)
    assert isinstance(m, model3d.Model), m.describe()
    d = m.describe()
    assert d["available"] and d["unmatched_joints"] == [] and d["geoms"] and d["meshes"]
    # Both arms are drawn, under the robot's part names.
    assert {b.split("/")[0] for b in d["bodies"]} == {"left", "right"}
    # A left joint moves a left body only.
    rest = m.pose([0.0] * len(names))
    q = [0.0] * len(names)
    q[names.index(next(n for n in names if n.startswith("left/")))] = 1.0
    moved = np.linalg.norm(m.pose(q)[:, :3] - rest[:, :3], axis=1) > 1e-6
    sides = {d["bodies"][i].split("/")[0] for i in np.flatnonzero(moved)}
    assert sides == {"left"}


def test_multi_body_without_world_spec_keeps_the_reason(monkeypatch):
    # A body without a model in a multi-body config: still multi_body, the cause in the detail.
    import hirobot.sim.world_spec as ws

    def refuse(config):
        raise ValueError("left/body: a body needs a model")
    monkeypatch.setattr(ws, "world_spec", refuse)
    u = model3d.load("ur5e_dual", [])
    assert isinstance(u, model3d.Unavailable) and u.reason == "multi_body"
    assert "needs a model" in u.detail
