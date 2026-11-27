"""``hiapp.cli`` process setup."""

import os
import subprocess
import sys

PROBE = (
    "import hiapp.cli, numpy, os\n"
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
