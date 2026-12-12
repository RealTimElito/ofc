"""Offline rendering policy: text/tables only, verified local raster theme images."""

import math
import re

import nh3

TAGS = {
    "p",
    "br",
    "strong",
    "em",
    "code",
    "pre",
    "blockquote",
    "ul",
    "ol",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "a",
}


def clean_html(value):
    return nh3.clean(
        value,
        tags=TAGS,
        attributes={"th": {"align"}, "td": {"align"}},
        url_schemes=set(),
        link_rel=None,
    )


def clean_theme(theme):
    safe = {}
    for key, value in theme.items():
        if key == "asset_version":
            safe[key] = value if type(value) is int and value > 0 else None
        elif key.endswith("_font"):
            safe[key] = (
                value if isinstance(value, str) and re.fullmatch(r"[\w ,.-]{1,80}", value) else None
            )
        elif key.endswith("_logo"):
            safe[key] = (
                value
                if isinstance(value, str)
                and re.fullmatch(r"[a-zA-Z0-9_-]+\.(?:png|jpg|jpeg|gif|webp)", value)
                else None
            )
        elif key.endswith(("_in", "_pt")):
            try:
                number = float(value)
                safe[key] = (
                    number
                    if math.isfinite(number) and 0 < number <= (3 if key.endswith("_in") else 72)
                    else None
                )
            except (TypeError, ValueError):
                safe[key] = None
        elif key in ("header_text", "footer_text", "source_label"):
            safe[key] = str(value or "")[:2000]
    return safe
