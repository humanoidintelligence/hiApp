"""Page layout in web/index.html: side-nav order, overview panel order, page names."""

import re
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "hiapp" / "web"


def _read(name):
    return (WEB / name).read_text(encoding="utf-8")


class _Collect(HTMLParser):
    """Nav links in document order, the overview page's panels in document order, and its
    columns: for each `.ov-col`, its class and the panels in it. A panel is named by its id or
    the data-i18n key of its heading."""

    def __init__(self):
        super().__init__()
        self.nav, self.ov, self.cols = [], [], []
        self._in_nav = self._in_ov = self._in_page = False
        self._panel = None  # (name, depth) of the open panel
        self._depth = 0  # open <div>s inside the grid

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "nav" and a.get("id") == "sidenav":
            self._in_nav = True
        if self._in_nav and tag == "a" and "data-page" in a:
            self.nav.append(a["data-page"])
        if tag == "section":
            self._in_page = a.get("id") == "page-overview"
        if "grid-ov" in cls and self._in_page:
            self._in_ov = True
            return
        if not self._in_ov:
            return
        if tag == "div":
            self._depth += 1
            if "ov-col" in cls:
                self.cols.append(([c for c in cls if c != "ov-col"], []))
            if "panel" in cls and self._panel is None:
                self._panel = [a.get("id"), self._depth]
                if a.get("id"):
                    self._add(a["id"])
        if tag == "h3" and "data-i18n" in a and self._panel and not self._panel[0]:
            self._panel[0] = a["data-i18n"]
            self._add(a["data-i18n"])

    def _add(self, name):
        self.ov.append(name)
        if self.cols:
            self.cols[-1][1].append(name)

    def handle_endtag(self, tag):
        if tag == "nav":
            self._in_nav = False
        if tag == "section":
            self._in_ov = False
        if self._in_ov and tag == "div":
            if self._panel and self._panel[1] == self._depth:
                self._panel = None
            self._depth -= 1


def _collect():
    p = _Collect()
    p.feed(_read("index.html"))
    return p


def test_nav_order_info_under_overview():
    assert _collect().nav == [
        "overview", "info", "cameras", "joints", "skills", "log"]


def test_home_stage_and_side_column():
    # The home page ("overview") is the media region: a wide stage with a right-side column that
    # holds the camera rail on top and one merged panel (base attitude + parts) below it. The
    # robot facts box lives on the Info page instead.
    html = _read("index.html")
    ov = html[html.index('id="page-overview"'):]
    ov = ov[:ov.index("</section>")]
    assert 'id="ov-stage"' in ov and 'id="ov-rail"' in ov
    # The side column follows the stage; the rail sits above the merged info panel within it.
    assert ov.index('class="ov-stage"') < ov.index('class="ov-side"')
    assert ov.index('class="ov-rail"') < ov.index('class="panel ov-info"')
    # One merged panel carries both base attitude and parts.
    info = ov[ov.index('class="panel ov-info"'):]
    assert 'data-i18n="ov.attitude"' in info and 'data-i18n="ov.parts"' in info
    assert 'id="ov-parts"' in info
    assert "ov-facts" not in ov  # the facts box moved to Info


def test_info_page_facts_and_monitor():
    # The Info page carries the robot facts box (#ov-facts, keeping its id so the same render code
    # fills it) on top, then the live monitor block below. The standalone Monitor page is gone;
    # base attitude and parts are not here (they live on the home page).
    html = _read("index.html")
    info = html[html.index('id="page-info"'):]
    info = info[:info.index("</section>")]
    assert 'id="ov-facts"' in info
    assert 'data-i18n="ov.attitude"' not in info and 'id="ov-parts"' not in info
    for frag in ('id="mon-alerts"', 'class="grid-mon"', 'id="mon-link"', 'id="mon-health"',
                 'id="mon-safety"', 'id="mon-extra"'):
        assert frag in info, frag
    assert info.index('id="ov-facts"') < info.index('id="mon-alerts"')
    # No separate Monitor page remains.
    assert 'id="page-monitor"' not in html and 'data-page="monitor"' not in html


def _rule(css, selector):
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert m, selector
    return m.group(1)


def test_overview_desktop_grid_fills_the_window():
    css = _read("app.css")
    desk = css[css.index("@media (min-width: 1101px) {"):]
    cols = _rule(desk, "#page-overview .grid-ov")
    # One column: the media region (stage + right-side column) fills the width.
    assert re.search(r"grid-template-columns:\s*minmax\(0, 1fr\)", cols)
    # Tall enough desktop windows: the page is bounded to the window and the stage becomes the
    # base layer filling the whole region. The header (title + Hold/Reset) and the right-side
    # column (camera rail + merged info panel) float on top of it.
    fit = css[css.index("@media (min-width: 1101px) and (min-height: 640px)"):]
    assert "height: 100%" in _rule(fit, "#page-overview.active")
    assert "position: absolute" in _rule(fit, "#page-overview .grid-ov")  # fills the region
    assert "overflow: hidden" in _rule(fit, ".ov-stagewrap")
    assert "position: absolute" in _rule(fit, ".ov-stage")  # base layer
    # Direct child only: the floating header rule must not reach the joints page-head that moves
    # onto the stage (that one stays in normal flow).
    assert "position: absolute" in _rule(fit, "#page-overview > .page-head")  # header floats on top
    assert "position: absolute" in _rule(fit, ".ov-side")   # side column floats over the stage
    # Narrow screens: the stage goes full-width, the rail becomes a horizontal strip below it.
    narrow = css[css.index("@media (max-width: 1100px) {", css.index(".ov-stage {")):]
    assert "grid-column: 1 / -1" in _rule(narrow, ".ov-stagewrap")


def test_overview_stage_and_rail():
    # The media region is a Zoom-style stage + rail. The 3D tile (#ov-3d with a .m3d-host) and the
    # camera tiles are built in app.js so they can move between stage and rail; the stage fills the
    # region on desktop and the active source defaults to the 3D model.
    js = _read("app.js")
    assert 'ovActive: "3d"' in js
    assert 'id = "ov-3d"' in js and '"m3d-host"' in js
    assert '#ov-stage' in js and '#ov-rail' in js
    css = _read("app.css")
    desk = css[css.index("@media (min-width: 1101px) {"):]
    assert "flex: 1" in _rule(desk, ".ov-stage")


def test_cameras_and_joints_have_no_nav_item():
    # Cameras are shown by the overview rail, and the Joints UI is reached from the home page's
    # base-attitude + parts panel, so neither has its own nav item for now. Both pages and their
    # routes stay in the DOM (hidden via CSS), so deep links and page parity still hold.
    css = _read("app.css")
    hide = _rule(css, '.sidenav a[data-page="cameras"], .sidenav a[data-page="joints"]')
    assert "display: none" in hide


def test_joints_can_show_on_the_home_stage():
    # The whole joints UI is wrapped in #joints-body so it can move onto the home stage as one
    # node (sliders + chart survive the move). Clicking the merged info panel shows it there;
    # reaching the joints page re-homes it. The stage marks the joints source for its own styling.
    html = _read("index.html")
    assert 'id="joints-body"' in html
    js = _read("app.js")
    assert "showJointsOnStage" in js
    assert 'S.ovActive = "joints"' in js
    # The joints tile is built as a stage source with no rail thumbnail.
    assert "norail: true" in js
    css = _read("app.css")
    assert ".ov-stage.joints" in css and ".ov-tile-joints" in css


def test_log_page_name():
    # The audit-log page is named "Log" (it shows event history), distinct from Monitor's live
    # "Safety and control" readings. The old "Safety" nav label is gone.
    js = _read("i18n.js")
    assert re.findall(r'"nav\.log":\s*"([^"]*)"', js) == ["日志", "Log"]
    assert '"nav.safety"' not in js
