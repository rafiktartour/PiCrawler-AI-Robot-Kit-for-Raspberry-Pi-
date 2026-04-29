"""
Background behaviors: ultrasonic obstacle avoidance + camera motion follow.
Follow mode fuses motion from a **lower** ROI (legs / floor) and a **mid** ROI (torso / objects),
smooths horizontal position, then steers with **head looks**, turns, forward, and occasional
**backward** when blocked. While no target is visible it **walks slowly and scans** (forward +
look_left / look_right / look_up). Uses gpt_spider.robot_move_lock.
"""
import os
import threading
import time


def _motion_spd(default: int = 95) -> int:
    """Match gpt preset_actions: KAMOUN_MOTION_SPEED 25–100."""
    try:
        v = int((os.environ.get("KAMOUN_MOTION_SPEED") or str(default)).strip() or str(default))
    except ValueError:
        v = default
    return max(25, min(100, v))


def _follow_line_speed() -> int:
    """Follow mode: fast but bounded. KAMOUN_FOLLOW_MOTION_SPEED or KAMOUN_MOTION_SPEED (default 100)."""
    try:
        v = int(
            (os.environ.get("KAMOUN_FOLLOW_MOTION_SPEED") or os.environ.get("KAMOUN_MOTION_SPEED") or "100").strip()
            or "100"
        )
    except ValueError:
        v = 100
    return max(25, min(100, v))


def _avoid_tick() -> float:
    try:
        t = float((os.environ.get("KAMOUN_AVOID_TICK_SEC") or "0.07").strip() or 0.07)
    except ValueError:
        t = 0.07
    return max(0.04, min(0.35, t))


def _follow_tick() -> float:
    """Shorter = snappier follow (more camera checks per second). Default 0.07; floor 0.05 for servo safety."""
    try:
        t = float((os.environ.get("KAMOUN_FOLLOW_LOOP_SEC") or "0.06").strip() or 0.06)
    except ValueError:
        t = 0.06
    return max(0.05, min(0.35, t))


def _follow_roi_top_frac() -> float:
    """Use the bottom part of the frame (person / legs). 0.35 = ignore top 35%."""
    try:
        v = float((os.environ.get("KAMOUN_FOLLOW_ROI_TOP") or "0.32").strip() or "0.32")
    except ValueError:
        v = 0.32
    return max(0.15, min(0.55, v))


def _follow_motion_thresh() -> int:
    try:
        v = int((os.environ.get("KAMOUN_FOLLOW_MOTION_THRESH") or "18").strip() or "18")
    except ValueError:
        v = 18
    return max(10, min(45, v))


def _follow_mid_roi_fracs() -> tuple:
    """Vertical band (fractions of frame height) for mid-frame motion — people / objects above the legs."""
    try:
        y0 = float((os.environ.get("KAMOUN_FOLLOW_MID_ROI_TOP") or "0.18").strip())
    except ValueError:
        y0 = 0.18
    try:
        y1 = float((os.environ.get("KAMOUN_FOLLOW_MID_ROI_BOTTOM") or "0.62").strip())
    except ValueError:
        y1 = 0.62
    return max(0.08, min(0.4, y0)), max(0.3, min(0.88, y1))


def _follow_head_face_err(spider, err: float, stop_evt) -> None:
    """Small lateral error: pan head toward the subject. Caller must hold ``move_lock``."""
    from preset_actions import look_left, look_right

    if stop_evt.is_set():
        return
    try:
        if err < 0:
            look_left(spider)
        else:
            look_right(spider)
    except Exception:
        pass


def _follow_walk_and_scan(spider, phase: int, stop_evt, speed: int) -> None:
    """No clear blob: creep forward while sweeping head. Caller must hold ``move_lock``."""
    from preset_actions import look_left, look_right, look_up

    if stop_evt.is_set():
        return
    sp = max(32, min(100, int(speed * 0.68)))
    try:
        p = phase % 5
        if p == 0:
            spider.do_action("forward", 1, sp)
        elif p == 1:
            look_left(spider)
        elif p == 2:
            spider.do_action("forward", 1, sp)
        elif p == 3:
            look_right(spider)
        else:
            look_up(spider)
    except Exception:
        pass


def _follow_min_blob_area(w: int, h: int) -> int:
    try:
        v = int((os.environ.get("KAMOUN_FOLLOW_MIN_AREA") or "280").strip() or "280")
    except ValueError:
        v = 280
    cap = max(400, (w * h) // 120)
    return max(120, min(cap, v))


def _follow_turn_steps(err: float) -> int:
    """
    err = horizontal offset of subject in [-1, 1], 0 = centered.
    More offset -> more turn steps (camera-driven alignment).
    """
    a = abs(err)
    if a < 0.14:
        return 0
    if a < 0.28:
        return 1
    if a < 0.48:
        return 2
    return min(3, max(2, int(round(a * 4))))

_avoid_thread = None
_follow_thread = None
_avoid_stop = None
_follow_stop = None


def stop_all_motions():
    global _avoid_thread, _follow_thread, _avoid_stop, _follow_stop
    if _avoid_stop is not None:
        _avoid_stop.set()
    if _follow_stop is not None:
        _follow_stop.set()
    for th in (_avoid_thread, _follow_thread):
        if th is not None and th.is_alive():
            th.join(timeout=6.0)
    _avoid_thread = None
    _follow_thread = None
    _avoid_stop = None
    _follow_stop = None


def _read_sonar_median(sonar, n=3, gap=0.04):
    if sonar is None:
        return None
    vals = []
    for _ in range(n):
        try:
            d = sonar.read()
            if d is not None and d > 0:
                vals.append(float(d))
        except Exception:
            pass
        time.sleep(gap)
    if not vals:
        return None
    vals.sort()
    return vals[len(vals) // 2]


def _avoid_routine(spider, sonar, stop_evt, move_lock, alert_cm, speed, tick_sleep):
    while not stop_evt.is_set():
        d = _read_sonar_median(sonar, n=3)
        if d is None:
            time.sleep(0.2)
            continue
        if stop_evt.is_set():
            break
        with move_lock:
            if stop_evt.is_set():
                break
            try:
                if d <= alert_cm:
                    spider.do_action("turn left angle", 1, min(speed, 100))
                else:
                    spider.do_action("forward", 1, min(speed, 100))
            except Exception:
                pass
        if stop_evt.is_set():
            break
        time.sleep(tick_sleep)


def start_avoidance(spider, sonar, move_lock, alert_cm=15, speed=None):
    global _avoid_thread, _avoid_stop
    if sonar is None:
        return False
    if _avoid_thread is not None and _avoid_thread.is_alive():
        return True
    if speed is None:
        speed = _motion_spd(95)
    else:
        try:
            speed = max(25, min(100, int(speed)))
        except (TypeError, ValueError):
            speed = _motion_spd(95)
    _avoid_stop = threading.Event()
    t = threading.Thread(
        target=_avoid_routine,
        args=(spider, sonar, _avoid_stop, move_lock, alert_cm, speed, _avoid_tick()),
        daemon=True,
    )
    t.start()
    _avoid_thread = t
    return True


def _motion_centroid_from_mask(th, _w_full: int):
    """Mean x of foreground pixels in mask (x matches full frame when ROI is full width)."""
    try:
        import cv2
    except Exception:
        return None
    m = cv2.moments(th, binaryImage=True)
    if m["m00"] and m["m00"] > 80:
        cx = m["m10"] / m["m00"]
        return float(cx)
    return None


def _follow_routine(spider, stop_evt, move_lock, get_frame, sonar_read, min_dist, speed):
    """
    Camera-led follow: fuses motion from a **lower** ROI (legs / near floor) and a **mid** ROI
    (torso / objects higher in frame), smooths horizontal position, then steers with head looks
    for small error, body turns for larger offset, forward when aligned, and **backward** when
    sonar says blocked. When nothing is tracked it **walks slowly and scans** with head presets.
    """
    try:
        import cv2
        import numpy as np
    except Exception:
        return
    prev_lo = None
    prev_mid = None
    cx_smooth = None
    smooth_alpha = 0.42
    roi_top = _follow_roi_top_frac()
    mid_y0f, mid_y1f = _follow_mid_roi_fracs()
    none_streak = 0
    lost_target_streak = 0
    search_phase = 0
    scan_dir = 1  # 1 => right, -1 => left
    close_alt = 0  # alternate backing vs in-place turn when sonar blocked while centered
    while not stop_evt.is_set():
        frame = get_frame()
        if frame is None:
            none_streak += 1
            if none_streak >= 8:
                none_streak = 0
                scan_dir *= -1
                with move_lock:
                    if not stop_evt.is_set():
                        try:
                            if scan_dir > 0:
                                spider.do_action("turn right", 1, min(speed, 100))
                            else:
                                spider.do_action("turn left", 1, min(speed, 100))
                        except Exception:
                            pass
            time.sleep(0.08)
            continue
        none_streak = 0
        try:
            if len(frame.shape) == 2:
                gray = frame
            elif len(frame.shape) == 3:
                c = int(frame.shape[2])
                if c == 1:
                    gray = frame[:, :, 0]
                else:
                    f3 = frame[:, :, :3] if c > 3 else frame
                    _bgr = (os.environ.get("KAMOUN_FOLLOW_FRAME_IS_BGR") or "").strip().lower() in (
                        "1",
                        "true",
                        "yes",
                        "on",
                    )
                    ccode = cv2.COLOR_BGR2GRAY if _bgr else cv2.COLOR_RGB2GRAY
                    gray = cv2.cvtColor(f3, ccode)
            else:
                time.sleep(0.08)
                continue
        except Exception:
            time.sleep(0.08)
            continue
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
        h, w = gray.shape
        y0 = int(h * roi_top)
        y0 = max(1, min(h - 2, y0))
        y_mid0 = int(h * mid_y0f)
        y_mid1 = int(h * mid_y1f)
        y_mid0 = max(2, min(h - 6, y_mid0))
        y_mid1 = max(y_mid0 + 4, min(h - 1, y_mid1))
        roi_lo = gray[y0:h, :]
        roi_mid = gray[y_mid0:y_mid1, :]
        if (
            prev_lo is None
            or prev_mid is None
            or prev_lo.shape != roi_lo.shape
            or prev_mid.shape != roi_mid.shape
        ):
            prev_lo = roi_lo.copy()
            prev_mid = roi_mid.copy()
            time.sleep(0.05)
            continue
        diff_lo = cv2.absdiff(prev_lo, roi_lo)
        diff_mid = cv2.absdiff(prev_mid, roi_mid)
        prev_lo = roi_lo.copy()
        prev_mid = roi_mid.copy()
        thr = _follow_motion_thresh()
        _, th_lo = cv2.threshold(diff_lo, thr, 255, cv2.THRESH_BINARY)
        _, th_mid = cv2.threshold(diff_mid, thr, 255, cv2.THRESH_BINARY)
        _k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        for _th in (th_lo, th_mid):
            _th[:] = cv2.morphologyEx(_th, cv2.MORPH_OPEN, _k, iterations=1)
            _th[:] = cv2.dilate(_th, _k, iterations=1)
        th_full = np.zeros((h, w), dtype=np.uint8)
        th_full[y0:h, :] = cv2.bitwise_or(th_full[y0:h, :], th_lo)
        th_full[y_mid0:y_mid1, :] = cv2.bitwise_or(th_full[y_mid0:y_mid1, :], th_mid)
        min_a = _follow_min_blob_area(w, h)
        contours, _ = cv2.findContours(th_full, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        best, best_a = None, 0
        for c in contours:
            a = cv2.contourArea(c)
            if a < min_a or a > (w * h * 0.55):
                continue
            if a > best_a:
                best_a, best = a, c
        cx_full = None
        if best is not None:
            M = cv2.moments(best)
            if M["m00"] and M["m00"] > 1e-3:
                cx_full = float(M["m10"] / M["m00"])
        if cx_full is None:
            cx_full = _motion_centroid_from_mask(th_full, w)
        with move_lock:
            if stop_evt.is_set():
                break
            try:
                d = sonar_read() if sonar_read else None
                if cx_full is None:
                    lost_target_streak += 1
                    if lost_target_streak % 7 == 0:
                        scan_dir *= -1
                    if lost_target_streak % 6 == 0:
                        if scan_dir > 0:
                            spider.do_action("turn right", 1, min(speed, 100))
                        else:
                            spider.do_action("turn left", 1, min(speed, 100))
                    else:
                        _follow_walk_and_scan(spider, search_phase, stop_evt, speed)
                        search_phase += 1
                else:
                    lost_target_streak = 0
                    search_phase = 0
                    if cx_smooth is None:
                        cx_smooth = cx_full
                    else:
                        cx_smooth = smooth_alpha * cx_full + (1.0 - smooth_alpha) * cx_smooth
                    cx = cx_smooth
                    center = w * 0.5
                    err = (cx - center) / max(center, 1.0)
                    turn_steps = _follow_turn_steps(err)
                    abs_err = abs(err)
                    if turn_steps > 0:
                        if err < 0:
                            spider.do_action("turn left", turn_steps, min(speed, 100))
                        else:
                            spider.do_action("turn right", turn_steps, min(speed, 100))
                    elif 0.032 < abs_err < 0.17 and (d is None or d >= min_dist * 0.88):
                        _follow_head_face_err(spider, err, stop_evt)
                    else:
                        if d is not None and d < min_dist:
                            close_alt += 1
                            if close_alt % 3 == 1:
                                spider.do_action("backward", 1, min(speed, 92))
                            else:
                                spider.do_action("turn left angle", 1, min(speed, 100))
                        else:
                            spider.do_action("forward", 1, min(speed, 100))
            except Exception:
                pass
        time.sleep(_follow_tick())


def start_follow(spider, move_lock, get_frame, sonar_read=None, min_dist=22.0, speed=None):
    global _follow_thread, _follow_stop
    if get_frame is None:
        return False
    if _follow_thread is not None and _follow_thread.is_alive():
        return True
    if speed is None:
        speed = _follow_line_speed()
    else:
        try:
            speed = max(25, min(100, int(speed)))
        except (TypeError, ValueError):
            speed = _follow_line_speed()
    _follow_stop = threading.Event()
    t = threading.Thread(
        target=_follow_routine,
        args=(spider, _follow_stop, move_lock, get_frame, sonar_read, min_dist, speed),
        daemon=True,
    )
    t.start()
    _follow_thread = t
    return True


def is_behavior_active():
    return (_avoid_thread is not None and _avoid_thread.is_alive()) or (
        _follow_thread is not None and _follow_thread.is_alive()
    )
