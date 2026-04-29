"""
Reliable Vilib color detection helpers.

SunFounder docs: only one color at a time; use ``color_detect("close")`` or
``color_detect_switch(False)`` to turn off. Switching targets without closing first
often leaves the pipeline stuck so nothing matches.

Also exposes a **lenient** hit test (width / height / area) for treasure-hunt style games.
"""
from __future__ import annotations

import os
import time
from typing import Any, Mapping, Optional


def color_detect_safe(color: str) -> None:
    """
    Turn off previous detection, optionally re-enable switch, short settle, then ``color_detect``.

    ``color`` may be ``"close"`` or a supported name: red, orange, yellow, green, blue, purple.
    """
    from vilib import Vilib

    c = (color or "").strip().lower()
    if c in ("", "close", "off", "none"):
        _color_close(Vilib)
        return

    _color_close(Vilib)
    try:
        if hasattr(Vilib, "color_detect_switch"):
            Vilib.color_detect_switch(True)
    except Exception:
        pass
    try:
        delay = float((os.environ.get("KAMOUN_COLOR_DETECT_SETTLE_SEC") or "0.12").strip() or "0.12")
    except ValueError:
        delay = 0.12
    time.sleep(max(0.0, min(0.5, delay)))
    try:
        Vilib.color_detect(c)
    except TypeError:
        Vilib.color_detect(color=c)


def _color_close(Vilib: Any) -> None:
    try:
        Vilib.color_detect("close")
    except Exception:
        pass
    try:
        if hasattr(Vilib, "close_color_detection"):
            Vilib.close_color_detection()
    except Exception:
        pass
    try:
        if hasattr(Vilib, "color_detect_switch"):
            Vilib.color_detect_switch(False)
    except Exception:
        pass
    time.sleep(0.04)


def color_detection_hit(
    params: Optional[Mapping[str, Any]] = None,
    *,
    min_w: Optional[int] = None,
    min_h: Optional[int] = None,
    min_area: Optional[int] = None,
) -> bool:
    """
    True if Vilib reports a color blob meeting size thresholds (defaults from env or lenient).
    """
    try:
        from vilib import Vilib

        p = params if params is not None else Vilib.detect_obj_parameter
    except Exception:
        return False
    try:
        n = int(p.get("color_n", 0) or 0)
        w = int(p.get("color_w", 0) or 0)
        h = int(p.get("color_h", 0) or 0)
    except Exception:
        return False
    if n == 0:
        return False

    def _gi(name: str, default: int) -> int:
        try:
            raw = (os.environ.get(name) or "").strip()
            return int(raw) if raw else default
        except ValueError:
            return default

    mw = min_w if min_w is not None else _gi("KAMOUN_COLOR_MIN_W", 24)
    mh = min_h if min_h is not None else _gi("KAMOUN_COLOR_MIN_H", 24)
    ma = min_area if min_area is not None else _gi("KAMOUN_COLOR_MIN_AREA", 720)

    mw = max(8, min(320, mw))
    mh = max(8, min(240, mh))
    ma = max(200, min(320 * 240, ma))

    if w >= mw and h >= mh:
        return True
    if w * h >= ma:
        return True
    if w >= mw * 2 and h >= 12:
        return True
    if h >= mh * 2 and w >= 12:
        return True
    return False


__all__ = ["color_detect_safe", "color_detection_hit"]
