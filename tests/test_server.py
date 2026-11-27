"""The API on hiRobot's toy body: connect, take control, move a joint, stop."""

import time

import pytest
from fastapi.testclient import TestClient

from hiapp.server import create_app


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c
        c.delete("/api/session")


def _wait(pred, timeout=3.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_configs_lists_robots(client):
    names = [c["name"] for c in client.get("/api/configs").json()]
    assert "unitree_g1" in names


def test_sim_session_moves_a_joint_at_limited_speed(client):
    r = client.post("/api/session", json={"config": "unitree_g1", "mode": "sim"})
    assert r.status_code == 200, r.text
    app = client.app
    s = app.state.sessions["session"]
    assert s.has_control
    i = s.joint_names.index("left_elbow")
    start = s.snapshot()["sent"][i]
    assert client.post("/api/targets", json={"targets": {"left_elbow": start + 1.0}}).status_code == 200
    time.sleep(0.5)
    sent = s.snapshot()["sent"][i]
    # 0.5 rad/s for about 0.5 s: well short of the 1 rad step.
    assert 0.05 < sent - start < 0.5


def test_unknown_joint_and_no_control(client):
    client.post("/api/session", json={"config": "unitree_g1", "mode": "sim"})
    assert client.post("/api/targets", json={"targets": {"nope": 0}}).status_code == 400
    client.post("/api/release")
    assert client.post("/api/targets", json={"targets": {"left_elbow": 0}}).status_code == 403


def test_estop_then_reset(client):
    client.post("/api/session", json={"config": "unitree_g1", "mode": "sim"})
    assert client.post("/api/estop").json() == {"estopped": True}
    assert client.post("/api/targets", json={"targets": {"left_elbow": 0}}).status_code == 403
    assert client.post("/api/reset").status_code == 200
    s = client.app.state.sessions["session"]
    assert _wait(lambda: not s.estopped and s.has_control)


def _client_with(factory):
    from hiapp.session import Session

    return TestClient(create_app(session_factory=lambda c, m, o: Session(
        c, m, o, robot_factory=factory)))


def _toy_with_images(images):
    """A toy-body factory whose observations carry ``images()`` (camera name -> array)."""
    from hirobot import make_robot

    def factory(config, mode, overrides):
        robot = make_robot(config)
        inner = robot.get_observation

        def observe():
            obs = inner()
            obs.images = {**obs.images, **images()}
            return obs
        robot.get_observation = observe
        return robot
    return factory


def test_cameras_without_frames_are_reported_and_not_streamed():
    # The toy body's stand-in cameras deliver nothing: listed in cameras, not in
    # cameras_with_frames, and their MJPEG URL answers 204 instead of an endless empty stream.
    with _client_with(_toy_with_images(dict)) as c:
        info = c.post("/api/session", json={"config": "agibot_g1", "mode": "sim"}).json()
        assert info["cameras"] and info["cameras_with_frames"] == []
        assert c.get("/api/session").json()["cameras_with_frames"] == []
        for cam in info["cameras"] + ["no_such_camera"]:
            r = c.get(f"/api/cameras/{cam}.mjpg")
            assert r.status_code == 204 and r.content == b""
        c.delete("/api/session")


def test_a_camera_that_gave_one_frame_stays_reported():
    import numpy as np

    frames = {"head": np.zeros((4, 4, 3), dtype=np.uint8)}
    with _client_with(_toy_with_images(lambda: dict(frames))) as c:
        c.post("/api/session", json={"config": "unitree_g1", "mode": "sim"})
        s = c.app.state.sessions["session"]
        assert _wait(lambda: c.get("/api/session").json()["cameras_with_frames"] == ["head"])
        assert s.camera_seen("head") and not s.camera_seen("left_wrist")
        frames.clear()  # it stops delivering: it still has had a frame
        time.sleep(0.1)
        assert c.get("/api/session").json()["cameras_with_frames"] == ["head"]
        assert c.get("/api/cameras/left_wrist.mjpg").status_code == 204
        c.delete("/api/session")
