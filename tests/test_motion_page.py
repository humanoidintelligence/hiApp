"""The motion control page in web/: its section, nav item, script hooks and strings."""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "hiapp" / "web"


def _read(name):
    return (WEB / name).read_text(encoding="utf-8")


def _keys(lang):
    src = _read("i18n.js")
    start = src.index(f"  {lang}: {{")
    end = src.index("\n  },", start)
    return set(re.findall(r'^\s*"([^"]+)":', src[start:end], re.M))


def test_page_section_and_nav_item():
    html = _read("index.html")
    page = html[html.index('id="page-motion"'):]
    page = page[:page.index("</section>")]
    for el in ('id="motion-sub"', 'id="motion-banners"', 'id="motion-cards"',
               'data-i18n="motion.title"'):
        assert el in page
    nav = re.search(r'<a data-page="motion" class="([^"]+)">.*?</a>', html)
    assert nav and 'data-i18n="nav.motion"' in nav.group(0)
    # Hidden until GET /api/motion says the robot has motion controls.
    assert {"needs-session", "motion-off"} <= set(nav.group(1).split())


def test_script_hooks():
    js = _read("app.js")
    assert re.search(r"^// -+ motion control page$", js, re.M)
    assert 'if (page === "motion")' in js
    assert 'api("/api/motion", { method: "POST"' in js
    assert 'api("/api/motion")' in js
    # The switch, the hung robot's sibling and the picker share one post-connect path.
    assert js.count("onSession(); go(") >= 3
    assert "connect.motion_n" in js
    css = _read("app.css")
    assert 'a[data-page="motion"].motion-off' in css
    assert "repeat(auto-fill, minmax(300px, 1fr))" in css


def test_strings_in_both_languages():
    want = {"nav.motion", "connect.motion_n", "motion.title", "motion.sub", "motion.none_title",
            "motion.current", "motion.drives", "motion.free", "motion.limits", "motion.files",
            "motion.config", "motion.files_ok", "motion.files_missing", "motion.in_use",
            "motion.switch", "motion.switching", "motion.confirm", "motion.hung",
            "motion.to_sibling", "motion.real"}
    for lang in ("zh", "en"):
        assert want <= _keys(lang), lang


def test_no_motion_text_for_a_fixed_base():
    # "falls when standing free" is about humanoids; a fixed-base arm gets its own text.
    js = _read("app.js")
    assert '"motion.none_desc_fixed"' in js and "floating_base" in js
    for lang in ("zh", "en"):
        assert {"motion.none_desc", "motion.none_desc_fixed"} <= _keys(lang), lang
    src = _read("i18n.js")
    fixed = re.findall(r'"motion\.none_desc_fixed":\s*"([^"]*)"', src)
    assert len(fixed) == 2 and not any("倒" in f or "fall" in f for f in fixed)
