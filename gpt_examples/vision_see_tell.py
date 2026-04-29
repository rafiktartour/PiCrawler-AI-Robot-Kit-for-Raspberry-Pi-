#!/usr/bin/env python3
"""
Camera + AI: recognize scene content, **speak** a description, and draw **object names on the live MJPEG**
preview (same hook as ``color_name_live``: ``Vilib.color_detect_func``).

- **Web (gpt_spider):** ``run_web_mode(..., api_lock=…)`` serializes Claude vision calls with the web chat lock.
- **Standalone:** ``python vision_see_tell.py``.

Env:
  ``KAMOUN_VISION_INTERVAL_SEC`` — seconds between AI scans (default 10).
  ``KAMOUN_VISION_SNAPSHOT`` — image path (default ``/tmp/kamoun_vision.jpg``).
  ``KAMOUN_VISION_STT_AFTER_EACH`` — (web) if ``1`` and ``listen_fn`` set, STT after each speak.
  ``KAMOUN_VISION_MATH_OFF`` — if ``1``, disable the math / handwritten-equation solver block (scene-only).
  Replies are **English-only** by default (including math steps); the model is instructed not to switch
  language unless the user explicitly asks in a follow-up.
"""
from __future__ import annotations

import argparse
import os
import re
import threading
import time
from typing import Any, Callable, List, Optional, Tuple

# --- Live preview overlay (thread-safe text for color_detect_func wrapper) ---
# NOTE: Vilib.img / flask_img are updated by the MJPEG capture thread. Never pass
# the live buffer to cv2.imwrite or cv2.putText without a numpy .copy() first,
# or the process can segfault on Raspberry Pi.


def _vilib_frame_bgr_copy() -> Optional[Any]:
    """Return a contiguous BGR copy of the current preview frame, or None."""
    try:
        from vilib import Vilib
    except Exception:
        return None
    try:
        import numpy as np
    except Exception:
        return None
    for name in ("img", "flask_img"):
        im = getattr(Vilib, name, None)
        if im is None:
            continue
        try:
            arr = np.asarray(im)
            if arr.ndim >= 2 and int(arr.shape[0]) >= 4 and int(arr.shape[1]) >= 4:
                return np.ascontiguousarray(arr.copy())
        except Exception:
            try:
                if hasattr(im, "copy"):
                    c = im.copy()
                    if hasattr(c, "shape") and len(getattr(c, "shape", ())) >= 2:
                        h, w = int(c.shape[0]), int(c.shape[1])
                        if h >= 4 and w >= 4:
                            return np.ascontiguousarray(np.asarray(c))
            except Exception:
                pass
    return None


_label_lock = threading.Lock()
_overlay_lines: List[str] = ["Vision: starting…"]
_ORIG_COLOR_DETECT_FUNC: Any = None


def _unwrap_static(fn) -> Callable:  # type: ignore[name-defined]
    if isinstance(fn, staticmethod):
        return fn.__func__
    return fn


def _wrap_overlay_text(text: str, max_chars: int, max_lines: int) -> List[str]:
    t = (text or "").strip().replace("\n", " ")
    if not t:
        return ["…"]
    lines: List[str] = []
    cur = ""
    for word in t.split():
        if len(cur) + len(word) + 1 > max_chars and cur:
            lines.append(cur)
            cur = word
            if len(lines) >= max_lines:
                break
        else:
            cur = (cur + " " + word).strip() if cur else word
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    return lines if lines else ["…"]


def set_vision_overlay(status: str, labels: Optional[List[str]] = None) -> None:
    """Update text drawn on MJPEG (comma-separated labels + optional status)."""
    global _overlay_lines
    try:
        mw = int((os.environ.get("KAMOUN_VISION_OVERLAY_MAX_CHARS") or "46").strip() or "46")
    except ValueError:
        mw = 46
    try:
        ml = int((os.environ.get("KAMOUN_VISION_OVERLAY_MAX_LINES") or "5").strip() or "5")
    except ValueError:
        ml = 5
    mw = max(28, min(72, mw))
    ml = max(2, min(8, ml))
    parts: List[str] = []
    if labels:
        parts.append(", ".join(labels[:14]))
    if status:
        parts.append(status)
    joined = " | ".join(p for p in parts if p).strip() or "…"
    with _label_lock:
        _overlay_lines = _wrap_overlay_text(joined, mw, ml)


def install_vision_object_overlay() -> bool:
    """Wrap ``Vilib.color_detect_func`` to draw AI labels on every streamed frame."""
    global _ORIG_COLOR_DETECT_FUNC
    try:
        import cv2
        from vilib import Vilib
    except Exception as e:
        print("vision_see_tell overlay: need cv2 + vilib:", e)
        return False

    if getattr(Vilib, "_kamoun_vision_overlay_installed", False):
        return True

    raw = Vilib.__dict__.get("color_detect_func")
    if raw is None:

        def orig(img):
            return img

        wrapped = orig
    else:
        wrapped = _unwrap_static(raw)

    if _ORIG_COLOR_DETECT_FUNC is None:
        _ORIG_COLOR_DETECT_FUNC = wrapped

    def color_detect_func_vision_overlay(img):
        # Never let the inner pipeline or draw step kill the MJPEG thread (web preview goes black otherwise).
        try:
            out = wrapped(img)
        except Exception as ex:
            print("vision_see_tell overlay: inner color_detect_func failed:", ex)
            return img
        if out is None or not hasattr(out, "shape"):
            return img
        try:
            sh = tuple(getattr(out, "shape", ()))
            if len(sh) < 2 or sh[0] < 8 or sh[1] < 8:
                return img
        except Exception:
            return img
        try:
            import cv2
            import numpy as np

            # putText mutates the array; never draw on the live ring buffer the camera thread owns.
            work = np.ascontiguousarray(np.asarray(out).copy())

            with _label_lock:
                lines = list(_overlay_lines)
            h, w = work.shape[:2]
            y0 = min(28, h // 14)
            for i, line in enumerate(lines[:8]):
                s = (line or "")[:72]
                cv2.putText(
                    work,
                    s,
                    (8, y0 + i * 26),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.58,
                    (40, 220, 255),
                    2,
                    cv2.LINE_AA,
                )
            tag = "AI vision"
            cv2.putText(
                work,
                tag,
                (max(8, w - 140), y0),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (200, 200, 200),
                1,
                cv2.LINE_AA,
            )
            return work
        except Exception:
            pass
        return out

    Vilib.color_detect_func = staticmethod(color_detect_func_vision_overlay)
    Vilib._kamoun_vision_overlay_installed = True
    print("vision_see_tell: overlay installed on live preview.")
    return True


def uninstall_vision_object_overlay() -> None:
    """Restore ``color_detect_func`` saved when our overlay was installed."""
    global _ORIG_COLOR_DETECT_FUNC
    try:
        from vilib import Vilib
    except Exception:
        _ORIG_COLOR_DETECT_FUNC = None
        return
    if not getattr(Vilib, "_kamoun_vision_overlay_installed", False):
        _ORIG_COLOR_DETECT_FUNC = None
        return
    if _ORIG_COLOR_DETECT_FUNC is not None:
        try:
            Vilib.color_detect_func = staticmethod(_ORIG_COLOR_DETECT_FUNC)
        except Exception:
            pass
    _ORIG_COLOR_DETECT_FUNC = None
    if hasattr(Vilib, "_kamoun_vision_overlay_installed"):
        try:
            delattr(Vilib, "_kamoun_vision_overlay_installed")
        except Exception:
            setattr(Vilib, "_kamoun_vision_overlay_installed", False)


_VISION_PROMPT_PREFIX = (
    "You analyze a single robot camera frame (wide angle, indoor light possible).\n"
    "**Language (mandatory):** Your **entire** reply must be **English only** — the LABELS line, every "
    "math step, and the spoken description. Do **not** switch to French, Spanish, or any other language "
    "because the image shows foreign writing, a French math worksheet, or similar; if you quote text from "
    "the image, still explain and solve **in English**.\n"
    "The **only** exception: if the user's **own** words in this same turn explicitly ask you to answer "
    "in another named language (e.g. \"reply in French\"), you may use that language for this reply only; "
    "otherwise stay in English.\n\n"
    "Reply in **plain text** only (no markdown code fences).\n\n"
    "**Line 1 must be exactly:**\n"
    "LABELS: <comma-separated short names of visible things — people, animals, objects, "
    "furniture, devices, toys, clothes, food, vehicles, text/signs if readable; use 2–5 words per "
    "item; up to 14 items; use 'none' only if the frame is empty or unusable>\n\n"
    "**Line 2:** blank\n\n"
)

_VISION_PROMPT_SCENE_ONLY_SUFFIX = (
    "**Then 2–6 sentences** in spoken English (still **English only** as above): how many people, any "
    "animals named, main objects, obvious shapes, hand/finger estimate if a hand is clearly visible, "
    "dominant colors. If unsure, say so briefly.\n"
    "Do not include JSON. Do not repeat the word LABELS after line 1."
)

_VISION_PROMPT_MATH_SUFFIX = (
    "**Then the spoken body** (for text-to-speech), after the blank line — **all in English**:\n\n"
    "**If** you see printed or **handwritten math** — equations, expressions, fractions, algebra, "
    "geometry with numbers, worksheets, whiteboard/chalkboard, calculator screen, or a word problem — "
    "treat that as the **main task**:\n"
    "- In LABELS, include helpful tags such as: handwritten math, equation, worksheet, word problem, "
    "printed formula, graph with equation.\n"
    "- Give a **detailed step-by-step solution**: first one short line restating what you read "
    "(transcribe in plain words if useful); then **Step 1**, **Step 2**, … with clear reasoning; "
    "finish with a line **Final answer:** and the result.\n"
    "- Use speech-friendly notation (e.g. x squared, square root of …) or simple symbols (x^2, sqrt(2)).\n"
    "- If something is illegible, say what is unclear, then solve the best reading.\n"
    "- **If there is no math** in the image, give only a **normal scene description** (2–6 sentences): "
    "people, animals, objects, colors, etc. Do **not** invent a math problem.\n\n"
    "Do not include JSON. Do not repeat the word LABELS after line 1."
)

# Default prompt (scene + math); ``vision_ai_prompt()`` respects ``KAMOUN_VISION_MATH_OFF``.
VISION_AI_PROMPT = _VISION_PROMPT_PREFIX + _VISION_PROMPT_MATH_SUFFIX


def vision_ai_prompt() -> str:
    """Vision+speech prompt; set ``KAMOUN_VISION_MATH_OFF=1`` for scene-only (no equation solving)."""
    off = (os.environ.get("KAMOUN_VISION_MATH_OFF") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    if off:
        return _VISION_PROMPT_PREFIX + _VISION_PROMPT_SCENE_ONLY_SUFFIX
    return VISION_AI_PROMPT


def parse_labels_and_speech(text: str) -> Tuple[List[str], str]:
    """Split model output into label list + speech body."""
    raw = (text or "").strip()
    if not raw:
        return [], ""
    labels: List[str] = []
    rest_start = 0
    for i, line in enumerate(raw.splitlines()):
        m = re.match(r"^\s*LABELS:\s*(.*)\s*$", line, re.I)
        if m:
            blob = m.group(1).strip()
            for part in blob.split(","):
                p = part.strip()
                if p and p.lower() not in ("none", "n/a", "unknown"):
                    labels.append(p[:48])
            rest_start = i + 1
            break
    lines = raw.splitlines()
    body_lines = lines[rest_start:] if rest_start else lines
    # Drop one blank line after LABELS if present
    while body_lines and not body_lines[0].strip():
        body_lines = body_lines[1:]
    speech = "\n".join(body_lines).strip()
    if not speech:
        speech = raw
    return labels[:14], speech


def take_snapshot_for_vision(path: str) -> bool:
    """
    Prefer ``cv2.imwrite`` from ``Vilib.img`` (live frame), then ``Vilib.take_photo``.
    Ensures parent directory exists.
    """
    try:
        from vilib import Vilib
    except Exception:
        return False
    try:
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    try:
        import cv2  # type: ignore

        snap = _vilib_frame_bgr_copy()
        if snap is not None and cv2.imwrite(path, snap):
            try:
                if os.path.isfile(path) and os.path.getsize(path) > 80:
                    return True
            except OSError:
                pass
    except Exception:
        pass
    if hasattr(Vilib, "take_photo"):
        for ext in (".jpg", ".jpeg", ".png"):
            base, _ = os.path.splitext(path)
            alt = base + ext
            try:
                Vilib.take_photo(alt)
                if os.path.isfile(alt) and os.path.getsize(alt) > 80:
                    if alt != path:
                        try:
                            import shutil

                            shutil.copy2(alt, path)
                        except Exception:
                            path = alt
                    return True
            except Exception:
                continue
    return False


def run_web_mode(
    stop_evt: Any,
    claude: Any,
    speak_fn: Callable[[str], Any],
    listen_fn: Optional[Callable[[], str]] = None,
    api_lock: Any = None,
) -> None:
    """
    Loop: snapshot → Claude vision → update MJPEG overlay + TTS; optional STT follow-up.
    """
    path = (os.environ.get("KAMOUN_VISION_SNAPSHOT") or "/tmp/kamoun_vision.jpg").strip()
    if not path.lower().endswith((".jpg", ".jpeg", ".png")):
        path = os.path.splitext(path)[0] + ".jpg"
    try:
        interval = float((os.environ.get("KAMOUN_VISION_INTERVAL_SEC") or "10").strip() or "10")
    except ValueError:
        interval = 10.0
    interval = max(3.0, min(120.0, interval))
    use_stt = (os.environ.get("KAMOUN_VISION_STT_AFTER_EACH") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )

    install_vision_object_overlay()
    set_vision_overlay("listening…", [])

    try:
        speak_fn(
            "Vision mode on. I will name what I see on your screen and describe it aloud. "
            "Stop the script from the web when you are done."
        )
    except Exception as e:
        print("vision_see_tell intro speak:", e)

    def _stopped() -> bool:
        fn = getattr(stop_evt, "is_set", None)
        return bool(fn()) if callable(fn) else False

    try:
        while not _stopped():
            set_vision_overlay("capturing…", [])
            if not take_snapshot_for_vision(path):
                set_vision_overlay("no camera frame", [])
                try:
                    speak_fn("I could not read the camera frame. Check the stream and try again.")
                except Exception:
                    pass
                time.sleep(min(3.0, interval))
                continue

            set_vision_overlay("thinking…", [])
            try:
                if api_lock is not None:
                    with api_lock:
                        resp = claude.dialogue_with_img(
                            vision_ai_prompt(),
                            img_path=path,
                            use_camera=False,
                            history=None,
                        )
                else:
                    resp = claude.dialogue_with_img(
                        vision_ai_prompt(),
                        img_path=path,
                        use_camera=False,
                        history=None,
                    )
                ans = (resp or {}).get("answer", "") or ""
                ans = ans.strip()
            except Exception as ex:
                ans = ""
                print("vision_see_tell API error:", ex)
                set_vision_overlay("API error", [])
                try:
                    speak_fn(f"Vision request failed: {ex}"[:220])
                except Exception:
                    pass
                time.sleep(min(2.0, interval))
                continue

            labels, speech = parse_labels_and_speech(ans)
            set_vision_overlay("", labels if labels else ["(unclear)"])

            if speech:
                try:
                    speak_fn(speech)
                except Exception as e:
                    print("vision_see_tell speak:", e)
            elif labels:
                try:
                    speak_fn("I see: " + ", ".join(labels))
                except Exception:
                    pass
            else:
                set_vision_overlay("no labels", [])
                try:
                    speak_fn("I could not read a clear description from the model.")
                except Exception:
                    pass

            if use_stt and listen_fn is not None:
                try:
                    heard = (listen_fn() or "").strip()
                except Exception:
                    heard = ""
                if heard and not _stopped():
                    follow = (
                        f"The user said after your last description: {heard!r}. "
                        "Use the **same** camera image. Line 1: LABELS: … (same format as before). "
                        "Line 2 blank. Then your reply: if they ask about math or homework in the frame, "
                        "give a **full step-by-step** solution (Step 1, Step 2, …, then Final answer:). "
                        "Otherwise answer in one or two short sentences. "
                        "**English only** for the whole reply — unless their words above **explicitly** ask "
                        "for another language (e.g. \"answer in French\"), do not use French or any non-English."
                    )
                    try:
                        if api_lock is not None:
                            with api_lock:
                                r2 = claude.dialogue_with_img(
                                    follow, img_path=path, use_camera=False, history=None
                                )
                        else:
                            r2 = claude.dialogue_with_img(
                                follow, img_path=path, use_camera=False, history=None
                            )
                        a2 = ((r2 or {}).get("answer", "") or "").strip()
                        if a2:
                            lab2, sp2 = parse_labels_and_speech(a2)
                            if lab2:
                                set_vision_overlay("", lab2)
                            if sp2:
                                speak_fn(sp2)
                    except Exception as ex:
                        print("vision follow-up:", ex)

            end = time.monotonic() + interval
            while time.monotonic() < end:
                if _stopped():
                    return
                time.sleep(0.1)
    finally:
        set_vision_overlay("Vision off", [])
        uninstall_vision_object_overlay()

    try:
        speak_fn("Vision mode stopped.")
    except Exception:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Robot camera AI + overlay + TTS.")
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.environ.get("KAMOUN_VISION_INTERVAL_SEC") or "10"),
        help="Seconds between vision passes.",
    )
    args = parser.parse_args()
    os.environ["KAMOUN_VISION_INTERVAL_SEC"] = str(args.interval)

    try:
        import readchar
    except ImportError:
        print("pip install readchar")
        raise SystemExit(1)
    try:
        from robot_hat import TTS
        from vilib import Vilib

        tts = TTS()
    except Exception as e:
        print("Need robot_hat TTS and vilib:", e)
        raise SystemExit(1)

    try:
        from openai_helper import ClaudeHelper

        key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
        if not key:
            print("Set ANTHROPIC_API_KEY")
            raise SystemExit(1)
        claude = ClaudeHelper(key)
    except Exception as e:
        print("Claude helper:", e)
        raise SystemExit(1)

    def speak_local(text: str) -> None:
        try:
            tts.say(text[:4500])
        except Exception as ex:
            print("TTS:", ex)

    Vilib.camera_start(vflip=False, hflip=False)
    Vilib.display(local=False, web=True)
    time.sleep(0.85)

    stop_evt = threading.Event()

    def key_thread():
        while not stop_evt.is_set():
            try:
                k = readchar.readkey()
            except (KeyboardInterrupt, EOFError):
                stop_evt.set()
                return
            if k == readchar.key.CTRL_C or (isinstance(k, str) and k.lower() in ("q", "x")):
                stop_evt.set()
                return

    threading.Thread(target=key_thread, daemon=True).start()
    run_web_mode(stop_evt, claude, speak_local, listen_fn=None)
    try:
        Vilib.camera_close()
    except Exception:
        pass


if __name__ == "__main__":
    main()
