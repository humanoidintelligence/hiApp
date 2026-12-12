"""The UI string tables in web/i18n.js: both languages complete, no Chinese left in the markup."""

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "hiapp" / "web"
CJK = re.compile("[一-鿿　-〿＀-￯]")
ENTRY = re.compile(r'^\s*"([^"]+)":\s*"((?:[^"\\]|\\.)*)",\s*$')
PLACEHOLDER = re.compile(r"\{(\w+)\}")
# The language button's label in English mode names Chinese, in Chinese.
CJK_ALLOWED_IN_EN = {"lang.toggle"}

ERROR_CODES = ["bad_name", "short_password", "name_taken", "setup_code", "no_user",
               "delete_self", "rate_limited", "bad_login", "pending", "login_required",
               "admin_only", "model_missing"]
ALERT_KINDS = ["loop_error", "loop_hz", "obs_age", "stale", "stopped", "temp", "battery",
               "joint_fault", "fault", "estop", "preempted", "refused", "sim_check",
               "sim_check_row"]
# Keys app.js builds at run time ("mode." + s.mode, "kind." + c.kind, ...).
DYNAMIC_KEYS = (["mode.sim", "mode.view", "mode.control", "kind.humanoid", "kind.arm"]
                + [f"ev.{k}" for k in ("claim", "release", "preempted", "refused", "busy")]
                + [f"group.{g}" for g in ("leg", "arm", "hand", "waist", "head", "joints",
                                          "left_leg", "right_leg", "left_arm", "right_arm",
                                          "left_hand", "right_hand", "wheel", "left_wheel",
                                          "right_wheel")])


def _read(name):
    return (WEB / name).read_text(encoding="utf-8")


def _tables():
    tables, cur = {}, None
    for line in _read("i18n.js").splitlines():
        m = re.match(r"^\s*(zh|en):\s*\{\s*$", line)
        if m:
            cur = tables.setdefault(m.group(1), {})
            continue
        if cur is not None and re.match(r"^\s*\},?\s*$", line):
            cur = None
            continue
        if cur is not None:
            e = ENTRY.match(line)
            assert e, f"i18n.js: not a one-line entry: {line!r}"
            assert e.group(1) not in cur, f"duplicate key {e.group(1)}"
            cur[e.group(1)] = e.group(2)
    return tables


@pytest.fixture(scope="module")
def tables():
    t = _tables()
    assert set(t) == {"zh", "en"}
    return t


def test_same_keys_and_no_empty_values(tables):
    zh, en = tables["zh"], tables["en"]
    assert len(en) > 100
    # "<key>_one" is a language's form for n == 1 (English only: Chinese has no plural).
    plain = {k for k in en if not k.endswith("_one")}
    assert sorted(set(zh) - plain) == [] and sorted(plain - set(zh)) == []
    assert [k for k, v in {**zh, **en}.items() if not v.strip()] == []
    assert [k for k, v in zh.items() if not v.strip()] == []


def test_english_has_no_chinese(tables):
    bad = [k for k, v in tables["en"].items() if CJK.search(v) and k not in CJK_ALLOWED_IN_EN]
    assert bad == []


def test_placeholders_match(tables):
    zh, en = tables["zh"], tables["en"]
    bad = [k for k, v in en.items() if k in zh
           and not set(PLACEHOLDER.findall(v)) <= set(PLACEHOLDER.findall(zh[k]))]
    assert bad == []


@pytest.mark.parametrize("name", ["index.html", "app.js"])
def test_no_chinese_in_markup_and_code(name):
    bad = [f"{n}: {line.strip()}" for n, line in enumerate(_read(name).splitlines(), 1)
           if CJK.search(line)]
    assert bad == []


def test_html_keys_exist(tables):
    keys = re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', _read("index.html"))
    assert len(keys) > 50
    assert sorted({k for k in keys if k not in tables["en"]}) == []


def test_app_keys_exist(tables):
    src = _read("app.js")
    keys = set(re.findall(r'\bt\(\s*"([\w.]+)"\s*[,)]', src))
    keys |= set(re.findall(r'data-i18n(?:-[a-z-]+)?="([\w.]+)"', src))
    # Other literal keys (kept in variables before t() sees them): any "area.name" string
    # whose area is one the tables use.
    areas = {k.split(".")[0] for k in tables["en"]}
    keys |= {k for k in re.findall(r'"([a-z]+\.[a-z_]+)"', src) if k.split(".")[0] in areas}
    assert len(keys) > 100
    assert sorted(k for k in keys if k not in tables["en"]) == []


def test_dynamic_keys_exist(tables):
    assert [k for k in DYNAMIC_KEYS if k not in tables["en"]] == []


def test_backend_codes_and_alert_kinds_exist(tables):
    want = [f"err.{c}" for c in ERROR_CODES] + [f"alert.{k}" for k in ALERT_KINDS]
    assert [k for k in want if k not in tables["en"]] == []


def test_toggle_buttons_in_topbar():
    html = _read("index.html")
    top = html[html.index('<header class="topbar"'):html.index("</header>")]
    for bid in ("btn-lang", "btn-theme"):
        assert re.search(rf'<button class="tb-toggle" id="{bid}"', top)
    # Not inside a menu (hidden on a phone): both come after the last menu closes.
    assert top.rindex('class="menu-wrap"') < top.index('id="btn-lang"')
    # The login page covers the top bar, so it has its own pair.
    form = html[html.index('<form class="login-box'):]
    form = form[:form.index("</form>")]
    for bid in ("login-lang", "login-theme"):
        assert re.search(rf'<button class="tb-toggle" id="{bid}"', form)
    # i18n.js runs in <head> before the style sheet.
    head = html[:html.index("</head>")]
    assert head.index('src="/static/i18n.js"') < head.index('href="/static/app.css"')


def test_singular_forms(tables):
    en = tables["en"]
    one = [k for k in en if k.endswith("_one")]
    assert {"connect.n_joints_one", "connect.n_cameras_one", "connect.n_ees_one"} <= set(one)
    for k in one:
        base = k[:-len("_one")]
        assert base in en and "{n}" in en[base] and "{n}" in en[k], k
        assert set(PLACEHOLDER.findall(en[k])) == set(PLACEHOLDER.findall(en[base])), k
    assert en["connect.n_cameras_one"] == "{n} camera"
    # t() picks the _one entry for n == 1.
    js = _read("i18n.js")
    assert '+args.n === 1 && key + "_one" in window.I18N[lang]' in js


def test_joint_name_words_translated(tables):
    # Every word the 25 bundled configs use in joint names (after dropping side / part
    # prefixes and "_joint"; see shortJointName) has a Chinese term, so no zh joint name is
    # half English.
    words = ["hip", "knee", "ankle", "shoulder", "elbow", "wrist", "waist", "pitch", "roll",
             "yaw", "pan", "lift", "forearm", "angle", "rotate", "finger", "thumb", "index",
             "middle", "ring", "pinky", "bend", "rotation", "head", "neck", "lumbar", "torso",
             "joint", "arm", "hand", "gripper"]
    zh, en = tables["zh"], tables["en"]
    missing = [w for w in words if f"jt.w_{w}" not in zh or f"jt.w_{w}" not in en]
    assert missing == []
    assert [w for w in words if re.search("[A-Za-z]", zh[f"jt.w_{w}"])] == []
