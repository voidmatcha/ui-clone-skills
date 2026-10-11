"""Execute browser scroll scripts against minimal driver-shaped DOM fixtures."""

from __future__ import annotations

import json
import subprocess

from ui_clone.fast import scroll_driver


def _run_node(setup: str, expression: str) -> object:
    source = f"{setup}\nconsole.log(JSON.stringify({expression}));"
    result = subprocess.run(["node", "-e", source], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def test_clipped_descendant_does_not_inflate_native_scroll_height() -> None:
    setup = """
const window = {scrollY: 0};
const innerHeight = 900;
const clipped = {scrollHeight: 13236, clientHeight: 5219};
const document = {
  documentElement: {scrollHeight: 5219}, body: {scrollHeight: 5219},
  querySelectorAll: selector => selector === '*' ? [] :
    selector.includes('js-page-content-wrapper') ? [clipped] : []
};
const getComputedStyle = () => ({overflowY: 'clip'});
"""
    assert _run_node(setup, scroll_driver.height_script()) == 5219


def test_lenis_zero_position_is_not_replaced_by_native_scroll() -> None:
    setup = """
const window = {scrollY: 900, lenis: {scroll: 0, scrollTo: () => {}}};
const document = {querySelectorAll: () => []};
const getComputedStyle = () => ({overflowY: 'auto'});
"""
    assert _run_node(setup, scroll_driver.position_script()) == 0
    diagnostic = _run_node(setup, scroll_driver.diagnostic_script())
    assert isinstance(diagnostic, str)
    assert json.loads(diagnostic) == {
        "driver": "lenis", "offset": 0,
    }


def test_native_scroll_forces_instant_even_when_css_requests_smooth() -> None:
    setup = """
const innerHeight = 900;
const window = {scrollY: 0, scrollTo: options => {
  if (options.behavior === 'instant') window.scrollY = options.top;
}};
const document = {
  documentElement: {scrollHeight: 5000}, body: {scrollHeight: 5000},
  querySelectorAll: () => []
};
const getComputedStyle = () => ({overflowY: 'auto', scrollBehavior: 'smooth'});
"""
    expression = (
        "(() => ({requested: " + scroll_driver.scroll_script(900)
        + ", position: " + scroll_driver.position_script() + "}))()"
    )
    assert _run_node(setup, expression) == {"requested": 900, "position": 900}


def test_locomotive_height_scroll_and_position_share_driver() -> None:
    setup = """
const window = {scrollY: 0, scrollTo: () => {throw Error('native scroll used')}};
const innerHeight = 900;
const instance = {limit: {y: 31921}, scroll: {y: 0}};
const scroller = {scroll: {instance}, scrollTo: y => {instance.scroll.y = y}};
const root = {scroller};
const document = {
  documentElement: {scrollHeight: 900}, body: {scrollHeight: 900},
  querySelectorAll: selector => selector === '*' ? [root] : []
};
const getComputedStyle = () => ({overflowY: 'auto'});
"""
    expression = (
        "(() => ({height: " + scroll_driver.height_script()
        + ", requested: " + scroll_driver.scroll_script(1800)
        + ", position: " + scroll_driver.position_script() + "}))()"
    )
    assert _run_node(setup, expression) == {"height": 32821, "requested": 1800, "position": 1800}
    diagnostic = _run_node(setup, scroll_driver.diagnostic_script())
    assert isinstance(diagnostic, str)
    assert json.loads(diagnostic) == {
        "driver": "locomotive", "offset": 0,
    }


def test_element_scroll_height_and_position_share_driver() -> None:
    setup = """
const window = {scrollY: 0, scrollTo: () => {throw Error('native scroll used')}};
const innerHeight = 900;
const root = {scrollHeight: 7841, clientHeight: 900, scrollTop: 0};
const document = {
  documentElement: {scrollHeight: 900}, body: {scrollHeight: 900},
  querySelectorAll: selector => selector === '*' ? [] : [root]
};
const getComputedStyle = () => ({overflowY: 'auto'});
"""
    expression = (
        "(() => ({height: " + scroll_driver.height_script()
        + ", requested: " + scroll_driver.scroll_script(1800)
        + ", position: " + scroll_driver.position_script() + "}))()"
    )
    assert _run_node(setup, expression) == {"height": 7841, "requested": 1800, "position": 1800}


_INNER_SETUP = """
const window = {scrollY: 0, scrollTo: () => {throw Error('native scroll used')}};
const innerHeight = 900, innerWidth = 1440;
const mk = (o) => Object.assign({scrollHeight: 900, clientHeight: 900, clientWidth: 1440, scrollTop: 0,
  overflowY: 'visible', display: 'block', tagName: 'DIV', id: '', className: '', attrs: {},
  getAttribute(n) { return this.attrs[n] || null; }}, o);
const content = mk({scrollHeight: 2653, overflowY: 'auto', attrs: {'data-slot': 'content'},
  className: 'overflow-y-auto h-full'});
const carousel = mk({scrollHeight: 5000, clientHeight: 300, clientWidth: 400, overflowY: 'auto'});
const modal = mk({scrollHeight: 9000, clientHeight: 500, clientWidth: 600, overflowY: 'scroll'});
const hidden = mk({scrollHeight: 9000, overflowY: 'hidden'});
const all = [hidden, carousel, modal, content];
const document = {
  documentElement: {scrollHeight: 900}, body: {scrollHeight: 900},
  querySelectorAll: selector => selector === '*' ? all : []
};
const getComputedStyle = el => ({overflowY: el.overflowY, display: el.display});
"""


def test_dominant_inner_scroller_drives_height_scroll_and_position() -> None:
    expression = (
        "(() => ({height: " + scroll_driver.height_script()
        + ", requested: " + scroll_driver.scroll_script(1800)
        + ", position: " + scroll_driver.position_script()
        + ", driver: " + scroll_driver.driver_script() + "}))()"
    )
    result = _run_node(_INNER_SETUP, expression)
    assert isinstance(result, dict)
    assert (result["height"], result["requested"], result["position"]) == (2653, 1800, 1800)
    receipt = scroll_driver.parse_driver(result["driver"])
    assert receipt is not None
    assert receipt["driver"] == "element" and receipt["via"] == "dominant"
    assert receipt["descriptor"] == {
        "tag": "div", "dataSlot": "content", "id": "",
        "classes": "overflow-y-auto h-full", "scrollHeight": 2653, "clientHeight": 900,
    }


def test_dominant_tie_breaks_by_dom_order_and_clip_hidden_are_ignored() -> None:
    setup = _INNER_SETUP + """
const second = mk({scrollHeight: 2653, overflowY: 'auto', attrs: {'data-slot': 'second'}});
all.push(second);
all.push(mk({scrollHeight: 8000, overflowY: 'clip'}));
"""
    receipt = scroll_driver.parse_driver(_run_node(setup, scroll_driver.driver_script()))
    assert receipt is not None and receipt["descriptor"]["dataSlot"] == "content"


def test_scrollable_document_ignores_inner_scrollers() -> None:
    setup = _INNER_SETUP.replace(
        "documentElement: {scrollHeight: 900}", "documentElement: {scrollHeight: 4000}"
    ).replace("const window = {scrollY: 0, scrollTo: () => {throw Error('native scroll used')}};",
              "const window = {scrollY: 0, scrollTo: o => { window.scrollY = o.top; }};")
    expression = (
        "(() => ({height: " + scroll_driver.height_script()
        + ", requested: " + scroll_driver.scroll_script(700)
        + ", position: " + scroll_driver.position_script()
        + ", driver: " + scroll_driver.driver_script() + "}))()"
    )
    result = _run_node(setup, expression)
    assert isinstance(result, dict)
    assert (result["height"], result["requested"], result["position"]) == (4000, 700, 700)
    assert scroll_driver.parse_driver(result["driver"]) == {"driver": "native"}


def test_no_qualifying_scroller_keeps_native_driver() -> None:
    setup = _INNER_SETUP.replace("const all = [hidden, carousel, modal, content];",
                                 "const all = [hidden, carousel, modal];")
    assert scroll_driver.parse_driver(_run_node(setup, scroll_driver.driver_script())) == {"driver": "native"}
    assert _run_node(setup, scroll_driver.height_script()) == 900


def _receipt(slot: str = "content", via: str = "dominant", tag: str = "div") -> dict[str, object]:
    return {"driver": "element", "via": via, "descriptor": {
        "tag": tag, "dataSlot": slot, "id": "", "classes": "x", "scrollHeight": 2653, "clientHeight": 900}}


def test_driver_mismatch_guard() -> None:
    assert scroll_driver.driver_mismatch(_receipt(), _receipt()) is None
    assert scroll_driver.driver_mismatch(None, _receipt()) is None
    assert scroll_driver.driver_mismatch({"driver": "native"}, {"driver": "native"}) is None
    assert scroll_driver.driver_mismatch({"driver": "lenis"}, {"driver": "native"}) is None
    document_vs_element = scroll_driver.driver_mismatch(_receipt(), {"driver": "native"})
    assert document_vs_element and "different drivers" in document_vs_element
    lenis_vs_element = scroll_driver.driver_mismatch({"driver": "lenis"}, _receipt())
    assert lenis_vs_element and "different drivers" in lenis_vs_element
    assert scroll_driver.driver_mismatch(_receipt(), _receipt(via="root")) is None
    assert scroll_driver.driver_mismatch(_receipt(), _receipt(slot="main", tag="main")) is None
    # Heights may differ without mismatching the driver identity.
    changed = _receipt()
    changed["descriptor"] = {**_receipt()["descriptor"], "scrollHeight": 3000}  # type: ignore[dict-item]
    assert scroll_driver.driver_mismatch(_receipt(), changed) is None


def test_equivalent_class_order_and_authored_names_do_not_veto_scroll() -> None:
    ref = _receipt(slot="")
    ref["descriptor"] = {**ref["descriptor"], "classes": "overflow-y-auto h-full"}  # type: ignore[dict-item]
    for classes in ("h-full overflow-y-auto", "clone-content"):
        impl = _receipt(slot="")
        impl["descriptor"] = {**impl["descriptor"], "classes": classes}  # type: ignore[dict-item]
        assert scroll_driver.driver_mismatch(ref, impl) is None


def test_parse_driver_rejects_garbage() -> None:
    assert scroll_driver.parse_driver("nope") is None
    assert scroll_driver.parse_driver(None) is None
    assert scroll_driver.parse_driver('"{\\"driver\\": \\"native\\"}"') == {"driver": "native"}
