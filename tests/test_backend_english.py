"""The backend speaks English only: no CJK text in src/hiapp/*.py, comments included.

The front end translates by the machine-readable codes the backend sends with each message.
"""

import re
from pathlib import Path

import hiapp

#: CJK unified ideographs, CJK symbols and punctuation, full-width forms.
CJK = re.compile("[一-鿿　-〿＀-￯]")

PACKAGE = Path(hiapp.__file__).parent


def test_backend_sources_have_no_cjk():
    files = sorted(PACKAGE.glob("*.py"))
    assert files
    found = []
    for path in files:
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if CJK.search(line):
                found.append(f"{path.name}:{no}: {line.strip()}")
    assert not found, "CJK text in the backend:\n" + "\n".join(found)
