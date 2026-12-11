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
        "overview", "info", "motion", "cameras", "joints", "skills", "log"]


def test_home_stage_and_side_column():
    # The home page ("overview") is the media region: a wide stage with a right-side column that
    # holds the camera rail on top and one info card below it: base attitude, then the joints UI
    # (2026-11-28: no part chips or position bars). The robot facts box lives on the Info page.
    html = _read("index.html")
    ov = html[html.index('id="page-overview"'):]
    ov = ov[:ov.index("</section>")]
    assert 'id="ov-stage"' in ov and 'id="ov-rail"' in ov
    # The side column follows the stage; the rail sits above the merged info panel within it.
    assert ov.index('class="ov-stage"') < ov.index('class="ov-side"')
    assert ov.index('class="ov-rail"') < ov.index('class="panel ov-info"')
    info = ov[ov.index('class="panel ov-info"'):]
    assert 'data-i18n="ov.attitude"' in info and 'id="ov-jhost"' in info
    assert info.index('data-i18n="ov.attitude"') < info.index('id="ov-jhost"')
    for gone in ('id="ov-parts"', 'id="ov-bars"', 'data-i18n="ov.parts"'):
        assert gone not in info, gone
    assert "ov-facts" not in ov  # the facts box moved to Info


def test_home_reset_view_sits_in_the_stage_caption():
    # The 3D view's reset-view button: at the end of the stage caption on the home page, the
    # scene's own corner button hidden there (it stays on the Info page's 3D view).
    js, css = _read("app.js"), _read("app.css")
    cap = js[js.index('const cap = el("div", "ov-stage-cap");'):]
    cap = cap[:cap.index("stage.classList.toggle")]
    assert '"ov-cap-reset"' in cap and "M3.viewer.reset()" in cap
    assert "reset: frame," in js
    assert "#page-overview .m3d-reset { display: none; }" in css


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
    # base layer filling the whole region. The info card (left), the camera rail (top right) and
    # the control dock (bottom right) float on top of it; the page has no title row.
    fit = css[css.index("@media (min-width: 1101px) and (min-height: 640px)"):]
    assert "height: 100%" in _rule(fit, "#page-overview.active")
    assert "position: absolute" in _rule(fit, "#page-overview .grid-ov")  # fills the region
    assert "overflow: hidden" in _rule(fit, ".ov-stagewrap")
    assert "position: absolute" in _rule(fit, ".ov-stage")  # base layer
    # .ov-side only groups the rail and the info card in the DOM; each floats on its own.
    assert "position: static" in _rule(fit, ".ov-side")
    info = _rule(fit, ".ov-info")
    assert "position: absolute" in info and "left: 16px" in info and "width: 340px" in info
    assert "top: 16px" in info and "top: 16px" in _rule(fit, ".ov-rail")
    # It holds the joints UI: bounded above the stage caption, scrolling inside.
    assert "max-height: calc(100% - 72px)" in info and "overflow-y: auto" in info
    # The stage caption is left-aligned under it (the card ends above it).
    assert "left: 16px" in _rule(fit, ".ov-stage-cap")
    rail = _rule(fit, ".ov-rail")
    assert "position: absolute" in rail and "right: 16px" in rail and "width: 180px" in rail
    assert "var(--dock-h)" in rail  # the rail ends above the dock
    dock = _rule(fit, ".ov-stagewrap > .ov-dock")
    assert "position: absolute" in dock and "right: 16px" in dock and "bottom: 16px" in dock
    # A camera on the stage fills from the info card's right edge (16 + 340px) to the window
    # edges, left-aligned so the picture always starts at the card's edge.
    cam = _rule(fit, ".ov-stage.cam .ov-tile img")
    assert "padding: 0 0 0 356px" in cam and "object-position: left center" in cam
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
    # The stage and the dock share the media region's first grid cell (the dock sits at its
    # bottom-right); a short desktop window puts the side column in a 340px second column.
    assert "grid-area: 1 / 1" in _rule(css, ".ov-stagewrap > .ov-stage")
    assert "grid-area: 1 / 1" in _rule(css, ".ov-stagewrap > .ov-dock")
    desk = css[css.index("@media (min-width: 1101px) {"):]
    assert "340px" in _rule(desk, ".ov-stagewrap")


def test_overview_shows_an_rgbd_cameras_depth_after_its_colour():
    # An RGB-D camera gives the home page a second source, "depth:<name>", right after its colour
    # one, drawn by the depth stream; on the stage its caption carries the scale and readout.
    js = _read("app.js")
    keys = js[js.index("function tileKeys()"):js.index("function buildOvTiles()")]
    assert "[`cam:${c}`, `depth:${c}`]" in keys
    build = js[js.index("function buildOvTiles()"):js.index("function renderStage()")]
    assert "camView(c, true)" in build and 'ov.depth_of' in build
    stage = js[js.index("function renderStage()"):js.index("function relabelOvTiles()")]
    assert "depthBar(active.cam)" in stage
    css = _read("app.css")
    assert "nowrap" in _rule(css, ".ov-stage-cap:has(.depth-bar) b")


def test_cameras_and_joints_have_no_nav_item():
    # Cameras are shown by the overview rail, and the Joints UI is reached from the home page's
    # base-attitude + parts panel, so neither has its own nav item for now. Both pages and their
    # routes stay in the DOM (hidden via CSS), so deep links and page parity still hold.
    css = _read("app.css")
    hide = _rule(css, '.sidenav a[data-page="cameras"], .sidenav a[data-page="joints"]')
    assert "display: none" in hide


def test_joints_live_in_the_home_info_card():
    # The whole joints UI is wrapped in #joints-body so it moves as one node (sliders + chart
    # survive). It sits in the home info card (#ov-jhost) while the home page shows; opening the
    # joints route gives it back to #page-joints. It is no longer a stage source.
    html = _read("index.html")
    assert 'id="joints-body"' in html
    js = _read("app.js")
    assert '$("#ov-jhost")' in js and '$("#page-joints")' in js
    for gone in ("showJointsOnStage", 'S.ovActive = "joints"', "norail", "renderOvBars", "ovGroup"):
        assert gone not in js, gone
    css = _read("app.css")
    assert ".ov-stage.joints" not in css and ".ov-tile-joints" not in css
    assert ".ov-bars" not in css and "button.part" not in css


def test_log_page_name():
    # The audit-log page is named "Log" (it shows event history), distinct from Monitor's live
    # "Safety and control" readings. The old "Safety" nav label is gone.
    js = _read("i18n.js")
    assert re.findall(r'"nav\.log":\s*"([^"]*)"', js) == ["日志", "Log"]
    assert '"nav.safety"' not in js


def _overview():
    html = _read("index.html")
    ov = html[html.index('id="page-overview"'):]
    return ov[:ov.index("</section>")]


def test_control_dock_holds_walk_pad_and_hold():
    # The walk pad and Hold moved from the page head into the control dock, which follows the
    # side column inside the media region (so it can float over the stage). The home page has no
    # title row (the robot's name is in the top bar); Reset went to the robot menu.
    ov = _overview()
    assert 'id="ov-title"' not in ov and 'class="page-head' not in ov.split('class="grid-ov', 1)[0]
    assert 'id="btn-reset"' not in _read("index.html")
    assert 'class="panel ov-dock"' in ov
    dock = ov[ov.index('id="ov-dock"'):]
    assert 'id="walk"' in dock and 'id="btn-hold"' in dock
    for k in "wsadqe":
        assert f'data-walk="{k}"' in dock, k
    assert 'id="walk-speed"' in dock and 'id="walk-v"' in dock
    assert ov.index('class="ov-side"') < ov.index('id="ov-dock"')


def test_reset_is_in_the_robot_menu():
    html = _read("index.html")
    menu = html[html.index('id="connect-menu"'):]
    menu = menu[:menu.index("</div>")]
    assert 'id="mi-reset"' in menu
    assert (menu.index('id="mi-switch"') < menu.index('id="mi-reset"')
            < menu.index('id="mi-disconnect"'))
    js = _read("app.js")
    assert '$("#mi-reset").addEventListener("click"' in js
    assert '$("#mi-reset").hidden = !s || s.mode === "view"' in js
    # On a phone the pill opens the same menu (no PHONE fall-through to the picker).
    assert "PHONE.matches" not in js


def test_sidenav_is_an_icon_rail():
    css = _read("app.css")
    assert "width: 64px" in _rule(css, ".sidenav")
    assert "display: none" in _rule(css, ".nav-group")
    phone = css[css.index("@media (max-width: 760px) {"):]
    # The phone tab bar: five tabs, a gap, then the e-stop's own cell.
    assert "repeat(5, minmax(0, 1fr)) 10px var(--es-cell)" in _rule(phone, ".sidenav")


def test_home_attitude_is_centred_and_hidden_for_a_fixed_base():
    # The horizon and its readout are one group centred in the card at every width (no
    # narrow-screen override back to flex-start). A fixed base hides the ball (it never tilts),
    # so only "Fixed base" shows, centred.
    css = _read("app.css")
    att = _rule(css, ".attitude")
    assert "justify-content: center" in att and "align-items: center" in att
    assert "justify-content: flex-start" not in css
    assert "display: none" in _rule(css, ".attitude.fixed #horizon")
    js = _read("app.js")
    assert '$(".ov-info .attitude").classList.toggle("fixed", !free)' in js
    # A new robot starts level: the previous one's tilt is cleared.
    on = js[js.index("function onSession()"):js.index("async function disconnect()")]
    assert '$("#horizon-g").removeAttribute("transform")' in on


def test_status_bar_robot_name_follows_the_session():
    # Disconnecting sends no more stream frames, so onSession sets #sb-conn itself.
    js = _read("app.js")
    on = js[js.index("function onSession()"):js.index("async function disconnect()")]
    assert '$("#sb-conn").textContent' in on and 't("top.not_connected")' in on


def test_hash_change_routes():
    # An edited address routes; go() writes the hash with replaceState, which fires no event.
    js = _read("app.js")
    assert 'window.addEventListener("hashchange"' in js
    h = js[js.index('window.addEventListener("hashchange"'):]
    h = h[:h.index("});")]
    assert "want !== S.page" in h and "go(want)" in h
    assert "S.started = true" in js


def test_connect_search_matches_robot_and_kind():
    js = _read("app.js")
    m = js[js.index("function configMatches"):]
    m = m[:m.index("\n}")]
    for field in ("c.name", "c.robot", "c.kind", "kindLabel(c.kind)"):
        assert field in m, field
    assert "replace(/[\\s_-]+/g, \" \")" in js  # space, _ and - are alike
