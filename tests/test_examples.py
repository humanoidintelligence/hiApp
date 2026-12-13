"""Every example in examples/ loads and answers --help (no server, no hiWBC)."""

import runpy
import sys
from pathlib import Path

import pytest

EXAMPLES = sorted((Path(__file__).resolve().parents[1] / "examples").glob("*.py"))


def test_there_are_examples():
    assert EXAMPLES


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_example_help(path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [path.name, "--help"])
    with pytest.raises(SystemExit) as e:
        runpy.run_path(str(path), run_name="__main__")
    assert e.value.code == 0
    assert "usage:" in capsys.readouterr().out


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_example_listed_in_readme(path):
    assert f"]({path.name})" in (path.parent / "README.md").read_text()


def test_walk_example_says_why_it_cannot_connect(capsys):
    """No server on the port: a one-line reason, not a traceback."""
    walk = runpy.run_path(str(EXAMPLES[[p.name for p in EXAMPLES].index("walk_over_http.py")]))
    with pytest.raises(SystemExit, match="cannot reach hiApp"):
        walk["main"](["--url", "http://127.0.0.1:9"])


def test_walk_example_picks_a_ready_controller():
    walk = runpy.run_path(str(EXAMPLES[[p.name for p in EXAMPLES].index("walk_over_http.py")]))
    facts = {"base": "b", "options": [
        {"id": "none", "missing_files": [], "model_missing": ""},
        {"id": "a", "missing_files": ["policy.onnx"], "model_missing": ""},
        {"id": "c", "missing_files": [], "model_missing": ""}]}
    assert walk["pick_motion"](facts, None) == "c"
    assert walk["pick_motion"](facts, "a") == "a"
    with pytest.raises(SystemExit, match="no motion 'x'"):
        walk["pick_motion"](facts, "x")
    with pytest.raises(SystemExit, match="no walking controller"):
        walk["pick_motion"]({"base": "b", "options": facts["options"][:1]}, None)
