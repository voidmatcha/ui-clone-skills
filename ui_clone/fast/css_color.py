"""Compare computed CSS colors that browsers serialize in different color spaces."""

from __future__ import annotations

import math
import re

_COLOR = re.compile(r"(rgba?|lab|oklab|lch|oklch)\(\s*([^()]*)\)")
_NUMBER = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?")


def _encode(value: float) -> float:
    return 255 * (12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055)


def _oklab(lightness: float, a: float, b: float) -> tuple[float, float, float]:
    x = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    y = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    z = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z,
            -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z,
            -0.0041960863 * x - 0.7034186147 * y + 1.7076147010 * z)


def _lab(lightness: float, a: float, b: float) -> tuple[float, float, float]:
    middle = (lightness + 16) / 116

    def linear(t: float) -> float:
        return t ** 3 if t ** 3 > 216 / 24389 else (116 * t - 16) * 27 / 24389

    # D50 white, then Bradford adaptation to D65.
    x, y, z = linear(middle + a / 500) * 0.3457 / 0.3585, linear(middle), linear(middle - b / 200) * 0.2958 / 0.3585
    u = 0.9554734527 * x - 0.0230985369 * y + 0.0632593086 * z
    v = -0.0283697093 * x + 1.0099954580 * y + 0.0210413989 * z
    w = 0.0123140016 * x - 0.0205076964 * y + 1.3303659366 * z
    return (3.2409699419 * u - 1.5373831776 * v - 0.4986107603 * w,
            -0.9692436363 * u + 1.8759675015 * v + 0.0415550574 * w,
            0.0556300797 * u - 0.2039769589 * v + 1.0569715142 * w)


def srgb(text: str) -> tuple[float, float, float, float] | None:
    """Return 0-255 sRGB channels and alpha, or None when the text is not one color inside sRGB."""
    match = _COLOR.fullmatch(text.strip())
    if match is None or "%" in match[2] or "none" in match[2]:
        return None
    parts = [part for part in re.split(r"[\s,/]+", match[2].strip()) if part]
    if len(parts) not in (3, 4) or not all(_NUMBER.fullmatch(part) for part in parts):
        return None
    first, second, third = (float(part) for part in parts[:3])
    alpha = float(parts[3]) if len(parts) == 4 else 1.0
    if match[1].startswith("rgb"):
        return first, second, third, alpha
    if match[1].endswith("lch"):
        second, third = second * math.cos(math.radians(third)), second * math.sin(math.radians(third))
    linear = (_oklab if match[1].startswith("ok") else _lab)(first, second, third)
    if any(not -0.0005 <= channel <= 1.0005 for channel in linear):
        return None  # clipping could make two different colors look equal
    red, green, blue = (_encode(channel) for channel in linear)
    return red, green, blue, alpha


def same_color(a: str, b: str) -> bool:
    """True for one color in two notations: at most half an 8-bit step apart, with equal alpha."""
    left, right = srgb(a), srgb(b)
    return (left is not None and right is not None and abs(left[3] - right[3]) < 0.0005
            and all(abs(x - y) <= 0.5 for x, y in zip(left[:3], right[:3], strict=True)))
