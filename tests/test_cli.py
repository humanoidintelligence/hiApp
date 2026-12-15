"""``hiui.cli`` process setup."""

import os
import subprocess
import sys

PROBE = (
    "import hiui.cli, numpy, os\n"
    "try:\n"
    "    from numpy._core import multiarray as m\n"
    "except ImportError:\n"
    "    from numpy.core import multiarray as m\n"
    "g = getattr(m, '_get_madvise_hugepage', None)\n"
    "print(os.environ['NUMPY_MADVISE_HUGEPAGE'], g() if g else 'n/a')\n"
)


def _probe(value=None):
    env = {k: v for k, v in os.environ.items() if k != "NUMPY_MADVISE_HUGEPAGE"}
    if value is not None:
        env["NUMPY_MADVISE_HUGEPAGE"] = value
    out = subprocess.run([sys.executable, "-c", PROBE], env=env, capture_output=True,
                         text=True, check=True).stdout.split()
    return out[0], out[1]


def test_cli_disables_numpy_hugepage_madvise():
    var, state = _probe()
    assert var == "0"
    assert state in ("False", "n/a")


def test_cli_keeps_explicit_hugepage_setting():
    var, state = _probe("1")
    assert var == "1"
    assert state in ("True", "n/a")


# ------------------------------------------------------------------ the accounts file

import pytest  # noqa: E402

from hiui import cli  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A fake home directory, with HIUI_HOME unset."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("HIUI_HOME", raising=False)
    monkeypatch.delenv("HIAPP_HOME", raising=False)
    return tmp_path / "home"


def test_accounts_default_to_the_cache_dir(home):
    assert cli.users_file(None) == (home / ".cache" / "hiui" / "users.json", "")


def test_hiui_home_moves_the_accounts_file(home, tmp_path, monkeypatch):
    monkeypatch.setenv("HIUI_HOME", str(tmp_path / "dev"))
    assert cli.data_home() == tmp_path / "dev"
    assert cli.users_file(None) == (tmp_path / "dev" / "users.json", "")


def test_an_old_accounts_file_is_kept_until_moved(home):
    old = home / ".hiapp" / "users.json"
    old.parent.mkdir(parents=True)
    old.write_text("{}")
    path, note = cli.users_file(None)
    new = home / ".cache" / "hiui" / "users.json"
    assert path == old
    assert str(old) in note and str(new) in note
    new.parent.mkdir(parents=True)
    new.write_text("{}")  # once the new default exists, it is used
    assert cli.users_file(None) == (new, "")


def test_the_hiapp_cache_file_is_kept_until_moved(home):
    """hiUI was called hiApp before 0.0.7; its ~/.cache/hiapp accounts file still works."""
    old = home / ".cache" / "hiapp" / "users.json"
    old.parent.mkdir(parents=True)
    old.write_text("{}")
    assert cli.users_file(None)[0] == old


def test_hiapp_home_is_read_when_hiui_home_is_unset(home, tmp_path, monkeypatch):
    monkeypatch.setenv("HIAPP_HOME", str(tmp_path / "old"))
    assert cli.data_home() == tmp_path / "old"
    monkeypatch.setenv("HIUI_HOME", str(tmp_path / "new"))
    assert cli.data_home() == tmp_path / "new"


def test_explicit_users_wins(home, tmp_path, monkeypatch):
    monkeypatch.setenv("HIUI_HOME", str(tmp_path / "dev"))
    (home / ".hiapp").mkdir(parents=True)
    (home / ".hiapp" / "users.json").write_text("{}")
    assert cli.users_file(tmp_path / "mine.json") == (tmp_path / "mine.json", "")


def test_login_prints_and_uses_the_resolved_file(home, monkeypatch, capsys):
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    old = home / ".hiapp" / "users.json"
    old.parent.mkdir(parents=True)
    old.write_text("{}")
    assert cli.main(["--login", "--no-browser", "--port", "8699"]) == 0
    out = capsys.readouterr().out
    assert f"using the old file {old}" in out
    assert f"hiUI accounts: {old}\n" in out
    assert not (home / ".cache").exists()  # nothing written to the new place


def test_help_names_the_default(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert "$HIUI_HOME/users.json" in capsys.readouterr().out
