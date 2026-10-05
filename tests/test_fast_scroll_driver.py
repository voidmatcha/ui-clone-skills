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
