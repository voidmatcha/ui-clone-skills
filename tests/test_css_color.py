"""One color written in two color spaces is equal. A visibly different color is not."""

import pytest

from ui_clone.fast import qa_hover
from ui_clone.fast.css_color import same_color, srgb


@pytest.mark.parametrize(("a", "b"), [
    # Both were read from Chromium for the same hover state on an original and its clone.
    ("lab(46.3674 -10.9107 10.3358 / 0.4)", "oklab(0.533137 -0.032157 0.0268189 / 0.4)"),
    ("rgb(96, 115, 92)", "lab(46.3674 -10.9107 10.3358)"),
    ("oklab(0.627955 0.224863 0.125846)", "rgb(255, 0, 0)"),
    ("oklch(0.627955 0.257683 29.2339)", "rgb(255, 0, 0)"),
    ("lab(100 0 0)", "rgb(255, 255, 255)"),
])
def test_one_color_in_two_notations_is_equal(a: str, b: str) -> None:
    assert same_color(a, b) and same_color(b, a)


@pytest.mark.parametrize(("a", "b"), [
    ("rgb(96, 115, 92)", "rgb(97, 115, 92)"),
    ("lab(46.3674 -10.9107 10.3358 / 0.4)", "oklab(0.533137 -0.032157 0.0268189 / 0.5)"),
    ("lab(46.3674 -10.9107 10.3358)", "oklab(0.543137 -0.032157 0.0268189)"),
    ("oklab(0.7 0.4 0.1)", "oklab(0.7 0.41 0.1)"),  # both lie outside sRGB
    ("none", "none"), ("rgb(1, 2, 3) 0px 1px", "rgb(1, 2, 3) 0px 1px"),
])
def test_other_values_are_not_called_equal(a: str, b: str) -> None:
    assert not same_color(a, b)


def test_hover_comparison_ignores_notation_but_not_color() -> None:
    state = {"backgroundColor": "lab(46.3674 -10.9107 10.3358 / 0.4)"}
    assert not qa_hover.hover_style_changed(state, {"backgroundColor": "oklab(0.533137 -0.032157 0.0268189 / 0.4)"})
    assert qa_hover.hover_style_changed(state, {"backgroundColor": "oklab(0.533137 -0.032157 0.0368189 / 0.4)"})
    assert srgb("color(display-p3 1 0 0)") is None
