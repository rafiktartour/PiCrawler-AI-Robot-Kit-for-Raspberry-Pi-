#!/usr/bin/env python3
"""
Live camera color recognition with the **color name drawn on the MJPEG preview**.

Combines ideas from ``record_video.py`` (camera + web stream), ``bull_fight.py`` /
``treasure_hunt.py`` (``Vilib.color_detect`` + ``detect_obj_parameter``), and optional
``preset_actions.pose_speed`` for a calm stand when ``--robot`` is used.

Keys (terminal, no Enter):
  1–6   Detect red / orange / yellow / green / blue / purple (same order as treasure hunt)
  0     Turn color detection off (still shows stream)
  n     Next color in list
  p     Previous color
  space Speak the current target color (Robot HAT TTS, like treasure hunt)
  s     Print detection box info to the terminal
  q     Quit

Web preview: ``http://<Pi IP>:9000/mjpg`` (same as other vilib examples).

Requires: vilib, picamera2 stack on the Pi. Optional overlay uses OpenCV (bundled with vilib).
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from typing import Callable, Optional

# Same palette as treasure_hunt.py
COLOR_LIST = ["red", "orange", "yellow", "green", "blue", "purple"]

# Saved when the overlay is installed (restored by ``uninstall_color_name_overlay``).
_ORIG_COLOR_DETECT_FUNC: Optional[Callable] = None

MANUAL = """
Color live preview — name on video + Vilib color boxes
  1–6 : detect that color   0 : detection off
  n / p : next / previous color
  space : TTS say current color   s : print detection stats
  q : quit
Open in browser: http://<this-pi>:9000/mjpg
"""


def _unwrap_static(fn) -> Callable:
    if isinstance(fn, staticmethod):
        return fn.__func__
    return fn


def install_color_name_overlay() -> bool:
    """Wrap ``Vilib.color_detect_func`` so the active color name appears on the stream."""
    global _ORIG_COLOR_DETECT_FUNC
    try:
        import cv2
        from vilib import Vilib
    except Exception as e:
        print("Overlay: OpenCV / Vilib import failed:", e)
        return False

    if getattr(Vilib, "_kamoun_color_overlay_installed", False):
        return True

    raw = Vilib.__dict__.get("color_detect_func")
    if raw is None:
        print("Overlay: color_detect_func missing on this Vilib version.")
        return False

    orig = _unwrap_static(raw)
    if _ORIG_COLOR_DETECT_FUNC is None:
        _ORIG_COLOR_DETECT_FUNC = orig

    def color_detect_func_overlay(img):
        out = orig(img)
        try:
            c = getattr(Vilib, "color_detect_color", None)
            # Picamera2 / vilib often use RGB888; keep high-contrast neutrals so text reads either way.
            if c is None or str(c).lower() == "close":
                cv2.putText(
                    out,
                    "COLOR: OFF",
                    (10, 32),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.85,
                    (240, 240, 240),
                    2,
                    cv2.LINE_AA,
                )
            else:
                n = int(Vilib.detect_obj_parameter.get("color_n", 0) or 0)
                line1 = str(c).upper()
                line2 = "DETECTED" if n else "…"
                cv2.putText(
                    out,
                    line1,
                    (10, 34),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1.05,
                    (255, 255, 255),
                    2,
                    cv2.LINE_AA,
                )
                col2 = (200, 255, 200) if n else (200, 200, 200)
                cv2.putText(
                    out,
                    line2,
                    (10, 72),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.75,
                    col2,
                    2,
                    cv2.LINE_AA,
                )
        except Exception:
            pass
        return out

    Vilib.color_detect_func = staticmethod(color_detect_func_overlay)
    Vilib._kamoun_color_overlay_installed = True
    print("Overlay: color name text enabled on live preview.")
    return True


def uninstall_color_name_overlay() -> None:
    """Restore the original ``Vilib.color_detect_func`` (e.g. when the web script stops)."""
    global _ORIG_COLOR_DETECT_FUNC
    try:
        from vilib import Vilib
    except Exception:
        _ORIG_COLOR_DETECT_FUNC = None
        return
    if _ORIG_COLOR_DETECT_FUNC is not None:
        try:
            Vilib.color_detect_func = staticmethod(_ORIG_COLOR_DETECT_FUNC)
        except Exception:
            pass
    _ORIG_COLOR_DETECT_FUNC = None
    if hasattr(Vilib, "_kamoun_color_overlay_installed"):
        try:
            delattr(Vilib, "_kamoun_color_overlay_installed")
        except Exception:
            Vilib._kamoun_color_overlay_installed = False


def safe_color_close():
    from vilib import Vilib

    try:
        Vilib.color_detect("close")
    except Exception:
        try:
            Vilib.close_color_detection()
        except Exception:
            pass


def safe_camera_close():
    from vilib import Vilib

    safe_color_close()
    try:
        Vilib.camera_close()
    except Exception:
        pass


def apply_color(name: str) -> None:
    try:
        from kamoun_vilib_color import color_detect_safe
    except ImportError:
        color_detect_safe = None  # type: ignore
    from vilib import Vilib

    if name == "close" or not name:
        if color_detect_safe:
            color_detect_safe("close")
        else:
            try:
                Vilib.color_detect("close")
            except Exception:
                pass
        print("Color detect: OFF")
        return
    try:
        if color_detect_safe:
            color_detect_safe(name)
        else:
            Vilib.color_detect(name)
        print(f"Color detect: {name}")
    except Exception as e:
        print("color_detect error:", e)


def print_detection_stats():
    from vilib import Vilib

    try:
        p = dict(Vilib.detect_obj_parameter)
    except Exception:
        p = {}
    print(
        "detect_obj_parameter:",
        {k: p.get(k) for k in ("color_n", "color_x", "color_y", "color_w", "color_h") if k in p},
    )


def main():
    parser = argparse.ArgumentParser(description="Live color labels on Vilib web preview.")
    parser.add_argument(
        "--robot",
        action="store_true",
        help="Use Picrawler + preset_actions.pose_speed() for stand/sit around the session.",
    )
    parser.add_argument(
        "--no-overlay",
        action="store_true",
        help="Do not patch Vilib (terminal + TTS only).",
    )
    args = parser.parse_args()

    from time import sleep

    try:
        import readchar
    except ImportError:
        print("Install readchar: pip install readchar")
        sys.exit(1)

    from vilib import Vilib

    try:
        from robot_hat import TTS

        tts = TTS()
    except Exception:
        tts = None

    crawler = None
    if args.robot:
        try:
            from picrawler import Picrawler

            from preset_actions import pose_speed

            crawler = Picrawler()
            crawler.do_step("stand", pose_speed())
            sleep(0.35)
            print("Robot: standing (pose_speed from preset_actions).")
        except Exception as e:
            print("--robot ignored:", e)
            crawler = None

    if not args.no_overlay:
        install_color_name_overlay()

    Vilib.camera_start(vflip=False, hflip=False)
    Vilib.display(local=False, web=True)
    sleep(0.85)

    idx = 0
    apply_color(COLOR_LIST[idx])

    stop = threading.Event()
    cmd: list = []

    def key_thread():
        while not stop.is_set():
            try:
                k = readchar.readkey()
            except (KeyboardInterrupt, EOFError):
                stop.set()
                cmd.append("quit")
                break
            except Exception:
                sleep(0.02)
                continue
            if k == readchar.key.CTRL_C:
                cmd.append("quit")
                stop.set()
                break
            cmd.append(k)
            sleep(0.01)

    th = threading.Thread(target=key_thread, daemon=True)
    th.start()

    print(MANUAL)
    try:
        print(f"Vilib web stream ready (color={COLOR_LIST[idx]}).")
    except Exception:
        pass

    try:
        while not stop.is_set():
            while cmd:
                k = cmd.pop(0)
                if not k:
                    continue
                kl = k.lower() if isinstance(k, str) else k

                if kl in ("q", "g"):
                    stop.set()
                    break

                if kl == "n":
                    idx = (idx + 1) % len(COLOR_LIST)
                    apply_color(COLOR_LIST[idx])
                elif kl == "p":
                    idx = (idx - 1) % len(COLOR_LIST)
                    apply_color(COLOR_LIST[idx])
                elif kl in ("1", "2", "3", "4", "5", "6"):
                    idx = int(kl) - 1
                    if 0 <= idx < len(COLOR_LIST):
                        apply_color(COLOR_LIST[idx])
                elif kl == "0":
                    apply_color("close")
                elif kl == "s":
                    print_detection_stats()
                elif k == readchar.key.SPACE or kl == " ":
                    try:
                        c = COLOR_LIST[idx]
                    except Exception:
                        c = "unknown"
                    if tts:
                        try:
                            tts.say(f"Looking for {c}")
                        except Exception as e:
                            print("TTS:", e)
                    else:
                        print(f"(no TTS) target: {c}")

            time.sleep(0.04)

    except KeyboardInterrupt:
        stop.set()
    finally:
        stop.set()
        safe_camera_close()
        if crawler is not None:
            try:
                from preset_actions import pose_speed

                crawler.do_step("sit", pose_speed())
                sleep(0.35)
            except Exception:
                pass
        print("\nBye.")


if __name__ == "__main__":
    main()
