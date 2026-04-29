"""
Dance with local music: scan **music** folders only (not ``sounds/``), pick one **random** track,
beat-synced random moves. Always includes ``gpt_examples/musics`` (default
``/home/rafikbiko/picrawler/gpt_examples/musics`` via ``kamoun_sound_paths``), then ``picrawler/examples``,
then the gpt app dir and parents for ``*/examples/musics``, plus ``DANCE_MUSIC_DIR`` if set.

**Discovery:** subfolders are scanned recursively (``DANCE_SCAN_MAX_DEPTH``, default 8). Set
``DANCE_SCAN_TOP_LEVEL_ONLY=1`` for legacy flat ``listdir`` only. Tracks dedupe by **real path** only
(same filename in different folders both appear). ``DANCE_MENU_MAX_TRACKS`` in ``gpt_spider`` caps
the voice/web menu list (default raised; set env to 500 max).

**Tempo:** name files with ``120bpm`` / ``bpm128`` in the filename, or set ``DANCE_BPM`` / ``DANCE_BPM_FORCE``.
Optional **librosa** analysis: ``DANCE_BPM_LIBROSA=1`` (``pip install librosa``), ``DANCE_BPM_LIBROSA_SEC``,
``DANCE_BPM_DETECT_SCALE``.

**Sync:** beat grid anchors after ``DANCE_MUSIC_LEAD_SEC``; slipped beats are skipped by default
(``DANCE_SKIP_SLIPPED_BEATS_OFF=1`` to disable). ``DANCE_ANCHOR_TO_PLAYBACK_T0=1`` uses the caller’s
``music_start_time`` as timeline start instead.

**Motion vs tempo:** each move temporarily sets ``KAMOUN_GESTURE_SPEED`` / ``KAMOUN_MOTION_SPEED`` from BPM
(slower song → slower servos) unless ``DANCE_BPM_MOTION_OFF=1``.
"""
import os
import re
import random
import subprocess
import shutil
import threading
import time
import wave
from os.path import expanduser
from typing import Optional

# Last detached aplay / mpg123 used for dance (``start_new_session=True`` — not stopped by pygame).
_external_dance_proc: Optional[subprocess.Popen] = None

BPM_IN_NAME = re.compile(
    r"(?:(?:^|[_\-\s])(\d{2,3})\s*bpm)|(?:bpm[._\-\s]?(\d{2,3}))|(?:[_\-\s](\d{2,3})\s*bpm\b)",
    re.IGNORECASE,
)


def _candidates_bases(gpt_dir: str):
    """Folders scanned for .wav / .mp3 / .ogg (one random track is chosen for dance)."""
    bases = []
    env = os.environ.get("DANCE_MUSIC_DIR")
    if env:
        bases.append(expanduser(env))
    try:
        from kamoun_sound_paths import examples_music_scan_dirs

        for d in examples_music_scan_dirs():
            bases.append(d)
    except ImportError:
        pass
    gpt_ab = os.path.abspath(expanduser(gpt_dir))
    # e.g. /home/rafikbiko/picrawler/examples/musics when gpt is under picrawler/ or in picrawler root
    p = gpt_ab
    for _ in range(12):
        ex_root = os.path.join(p, "examples")
        for name in ("musics", "Music", "music", "music_dance"):
            cand = os.path.join(ex_root, name)
            if os.path.isdir(cand):
                bases.append(cand)
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    # gpt project folder itself (e.g. gpt_examples/musics)
    bases.append(expanduser("~/Music"))
    bases.append(os.path.join(gpt_ab, "Music"))
    bases.append(os.path.join(gpt_ab, "musics"))
    bases.append(os.path.join(gpt_ab, "music_dance"))
    # Legacy: parent/examples/ — only correct when gpt is one level under picrawler (e.g. picrawler/gpt_spider)
    parent = os.path.dirname(gpt_ab)
    ex = os.path.join(parent, "examples")
    bases.append(os.path.join(ex, "Music"))
    bases.append(os.path.join(ex, "musics"))
    bases.append(os.path.join(ex, "music"))
    uniq_roots: list = []
    seen_root = set()
    for b in bases:
        ab = os.path.abspath(expanduser(b))
        if not ab or ab in seen_root:
            continue
        if not os.path.isdir(ab):
            continue
        seen_root.add(ab)
        uniq_roots.append(ab)
    return uniq_roots


def _scan_max_depth() -> int:
    try:
        d = int((os.environ.get("DANCE_SCAN_MAX_DEPTH") or "8").strip() or "8")
    except ValueError:
        d = 8
    return max(0, min(32, d))


def _env_scan_top_level_only() -> bool:
    return _env_truthy("DANCE_SCAN_TOP_LEVEL_ONLY")


def _collect_files_flat(root: str, out: list, got: set) -> None:
    try:
        for f in os.listdir(root):
            if f.lower().endswith((".wav", ".mp3", ".ogg")):
                p = os.path.join(root, f)
                if os.path.isfile(p):
                    try:
                        k = os.path.normcase(os.path.realpath(p))
                    except OSError:
                        k = os.path.normcase(os.path.abspath(p))
                    if k not in got:
                        got.add(k)
                        out.append(p)
    except OSError:
        pass


def _collect_files_recursive(root: str, out: list, got: set, max_depth: int) -> None:
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        return
    try:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            try:
                rel = os.path.relpath(dirpath, root)
            except ValueError:
                rel = "."
            nd = 0 if rel in (".", "") else rel.count(os.sep) + 1
            if nd > max_depth:
                dirnames[:] = []
                continue
            for f in filenames:
                if f.lower().endswith((".wav", ".mp3", ".ogg")):
                    p = os.path.join(dirpath, f)
                    if not os.path.isfile(p):
                        continue
                    try:
                        k = os.path.normcase(os.path.realpath(p))
                    except OSError:
                        k = os.path.normcase(os.path.abspath(p))
                    if k not in got:
                        got.add(k)
                        out.append(p)
    except OSError:
        pass


def collect_dance_tracks(gpt_dir: str):
    """
    Collect playable paths from all candidate music roots.

    - **Recursive** by default (subfolders), depth ``DANCE_SCAN_MAX_DEPTH`` (default 8).
    - **Flat** only if ``DANCE_SCAN_TOP_LEVEL_ONLY=1``.
    - Dedupes by **realpath** only (two different files named ``track.mp3`` in different folders both kept).
    """
    out: list = []
    got: set = set()
    for root in _candidates_bases(gpt_dir):
        if _env_scan_top_level_only():
            _collect_files_flat(root, out, got)
        else:
            _collect_files_recursive(root, out, got, _scan_max_depth())
    return out


def is_readable_wav_file(path: str) -> bool:
    """True if a standard RIFF WAVE the stdlib can read and that has audio frames."""
    try:
        if os.path.getsize(path) < 100:
            return False
    except OSError:
        return False
    with open(path, "rb") as f:
        h = f.read(12)
    if h[:4] != b"RIFF" or h[8:12] != b"WAVE":
        return False
    try:
        with wave.open(path, "rb") as w:
            if w.getnframes() <= 0:
                return False
    except Exception:
        return False
    return True


def _mp3_has_frame_sync(path: str) -> bool:
    """True if the first 64KB contains an MPEG frame sync (after optional junk / long ID3)."""
    try:
        sz = os.path.getsize(path)
        if sz < 500:
            return False
        with open(path, "rb") as f:
            chunk = f.read(min(65536, sz))
    except OSError:
        return False
    i, lim = 0, len(chunk) - 1
    while i < lim:
        if chunk[i] == 0xFF and (chunk[i + 1] & 0xE0) == 0xE0:
            return True
        i += 1
    return False


def is_playable_dance_file(path: str) -> bool:
    """
    Reject empty/renamed/corrupt files that make pygame (robot_hat) crash in a worker thread
    (e.g. pygame.error: Couldn't read first 4 bytes of audio data).
    """
    if not path or not os.path.isfile(path):
        return False
    pl = path.lower()
    if pl.endswith(".wav"):
        return is_readable_wav_file(path)
    try:
        if os.path.getsize(path) < 100:
            return False
    except OSError:
        return False
    with open(path, "rb") as f:
        head = f.read(16)
    if pl.endswith(".mp3"):
        if head[:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
            return True
        # Some encoders add padding / garbage before the first frame; scan a bit further.
        if _mp3_has_frame_sync(path):
            return True
        return False
    if pl.endswith(".ogg"):
        return head[:4] == b"OggS"
    return False


def filter_playable_dance_tracks(tracks) -> list:
    return [p for p in tracks if is_playable_dance_file(p)]


def _env_truthy(name: str) -> bool:
    return (os.environ.get(name) or "").strip().lower() in ("1", "true", "yes", "y", "on")


def _try_play_with_music(music, path: str, volume: int) -> bool:
    try:
        if hasattr(music, "sound_play_threading"):
            music.sound_play_threading(path, volume)
        else:
            music.sound_play(path, volume)
        return True
    except Exception as e:
        print(f"Dance: Music/pygame: {e}")
        return False


def _terminate_external_dance_proc() -> None:
    global _external_dance_proc
    p = _external_dance_proc
    _external_dance_proc = None
    if p is None:
        return
    try:
        p.terminate()
    except Exception:
        pass
    try:
        p.wait(timeout=1.5)
    except Exception:
        pass
    if p.poll() is None:
        try:
            p.kill()
        except Exception:
            pass


def stop_dance_playback(music=None) -> None:
    """
    Stop dance audio: detached aplay/mpg123 (if any), robot_hat Music, and pygame mixer.
    Safe to call when nothing is playing.
    """
    _terminate_external_dance_proc()
    if music is not None:
        for meth in ("sound_stop", "sound_stop_all", "stop"):
            fn = getattr(music, meth, None)
            if callable(fn):
                try:
                    fn()
                    break
                except Exception:
                    pass
    try:
        import pygame  # type: ignore

        if pygame.mixer.get_init():
            pygame.mixer.stop()
            pygame.mixer.music.stop()
    except Exception:
        pass


def _try_aplay_mpg123(path: str) -> bool:
    global _external_dance_proc
    low = path.lower()
    aplay_device = (os.environ.get("DANCE_APLAY_DEVICE") or "").strip()
    if os.name == "nt":
        return False
    aplay = shutil.which("aplay")
    if aplay and low.endswith(".wav") and is_readable_wav_file(path):
        cmd = [aplay]
        if aplay_device:
            cmd.extend(["-D", aplay_device])
        cmd.append(path)
        try:
            _external_dance_proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except OSError as e:
            print(f"Dance: aplay failed: {e}")
    mpg = shutil.which("mpg123")
    if mpg and low.endswith(".mp3"):
        cmd = [mpg, "-q", path]
        try:
            if aplay_device:
                _external_dance_proc = subprocess.Popen(
                    [mpg, "-a", aplay_device, "-q", path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            else:
                _external_dance_proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            return True
        except OSError as e:
            print(f"Dance: mpg123 failed: {e}")
    return False


def start_dance_playback(music, path: str, volume: int = 90) -> bool:
    """
    Start non-blocking background music for dance.

    By default, uses the same robot_hat ``Music`` / pygame path as TTS, so the track plays on
    the **Robot HAT speaker**. Plain aplay is used as a fallback; it often needs
    DANCE_APLAY_DEVICE on multi-card systems. Set DANCE_PREFER_APLAY=1 to try aplay first.
    """
    if not is_playable_dance_file(path):
        return False
    stop_dance_playback(music)
    prefer_aplay = _env_truthy("DANCE_PREFER_APLAY")
    if prefer_aplay:
        if _try_aplay_mpg123(path):
            return True
        return _try_play_with_music(music, path, volume)
    if _try_play_with_music(music, path, volume):
        return True
    print("Dance: trying aplay / mpg123 …")
    return _try_aplay_mpg123(path)


def wav_duration_sec(path: str):
    try:
        with wave.open(path, "rb") as w:
            frames = w.getnframes()
            rate = w.getframerate() or 44100
            if rate <= 0:
                return None
            d = frames / float(rate)
            if 0.3 < d < 600.0:
                return d
            return min(600.0, d) if d > 0 else None
    except Exception:
        return None


def _ffprobe_duration(path: str):
    """Length in seconds for mp3/ogg/… when ffprobe (ffmpeg) is installed."""
    ff = shutil.which("ffprobe")
    if not ff:
        return None
    try:
        p = subprocess.run(
            [
                ff,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                path,
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if p.returncode == 0 and p.stdout and p.stdout.strip():
            d = float(p.stdout.strip().splitlines()[0])
            if 0.3 < d < 600.0:
                return d
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return None


def get_track_duration_sec(path: str, default: float = 180.0) -> float:
    """
    Full track length: WAV (stdlib), other formats via ffprobe, else DANCE_GUESS_DURATION_SEC or default.
    """
    if not path:
        return default
    pl = path.lower()
    if pl.endswith(".wav"):
        d = wav_duration_sec(path)
        if d and 0.3 < d < 600.0:
            return d
    d = _ffprobe_duration(path)
    if d:
        return d
    env = os.environ.get("DANCE_GUESS_DURATION_SEC")
    if env:
        try:
            v = float(env)
            if 0.3 < v < 600.0:
                return v
        except ValueError:
            pass
    return default if 0.3 < default < 600.0 else 180.0


def guess_track_duration(path: str, default: float = 28.0) -> float:
    """Backward-compatible name; use `get_track_duration_sec` (better for mp3)."""
    d = get_track_duration_sec(path, default=default)
    return d


def bpm_from_filename(filename: str) -> int:
    m = BPM_IN_NAME.search(filename)
    if m:
        g = m.group(1) or m.group(2) or m.group(3)
        if g:
            try:
                b = int(g)
                if 60 <= b <= 200:
                    return b
            except ValueError:
                pass
    try:
        b = int(float(os.environ.get("DANCE_BPM", "120")))
        return max(60, min(200, b))
    except ValueError:
        return 120


def estimate_bpm_from_audio(path: str) -> Optional[int]:
    """
    Optional tempo from audio (best for tracks **without** ``128bpm`` in the filename).

    Call only when ``DANCE_BPM_LIBROSA=1`` (see ``resolve_track_bpm``): uses **librosa** if installed
    (``pip install librosa``). ``DANCE_BPM_LIBROSA_SEC`` (default 32) limits decode time.
    """
    if not path or not os.path.isfile(path):
        return None
    try:
        import librosa  # type: ignore
    except Exception:
        return None
    try:
        sec = float((os.environ.get("DANCE_BPM_LIBROSA_SEC") or "32").strip() or "32")
    except ValueError:
        sec = 32.0
    sec = max(8.0, min(60.0, sec))
    try:
        y, sr = librosa.load(path, mono=True, sr=22050, duration=sec)
    except Exception:
        return None
    if y is None or len(y) < 4096:
        return None
    try:
        import numpy as np  # type: ignore

        onset_env = librosa.onset.onset_strength(y=y, sr=sr)
        tempo_arr = librosa.beat.tempo(onset_envelope=onset_env, sr=sr)
        t = float(np.asarray(tempo_arr).ravel()[0])
    except Exception:
        t = None
    if t is None or not (48.0 < t < 220.0):
        try:
            import numpy as np  # type: ignore

            tempo, _beats = librosa.beat.beat_track(y=y, sr=sr)
            t = float(np.asarray(tempo).ravel()[0])
        except Exception:
            return None
    if not (48.0 < t < 220.0):
        return None
    return max(60, min(200, int(round(t))))


def resolve_track_bpm(path: str, filename: Optional[str] = None) -> int:
    """
    BPM for beat-synced dance: ``DANCE_BPM_FORCE`` if set, else optional **librosa** estimate when
    ``DANCE_BPM_LIBROSA=1``, else ``bpm_from_filename`` / ``DANCE_BPM`` default.
    """
    fn = filename if filename is not None else os.path.basename(path)
    raw = (os.environ.get("DANCE_BPM_FORCE") or "").strip()
    if raw.isdigit():
        return max(60, min(200, int(raw)))
    est = None
    if _env_truthy("DANCE_BPM_LIBROSA") and path:
        est = estimate_bpm_from_audio(path)
    if est is not None:
        try:
            scale = float((os.environ.get("DANCE_BPM_DETECT_SCALE") or "1.0").strip() or "1.0")
        except ValueError:
            scale = 1.0
        b = int(round(est * scale))
        return max(60, min(200, b))
    return bpm_from_filename(fn)


def beat_interval_sec(bpm: int) -> float:
    return 60.0 / max(60, min(200, bpm))


def gesture_speed_for_bpm(bpm: int) -> int:
    """Lower BPM → slower servo speeds (``KAMOUN_GESTURE_SPEED`` / ``KAMOUN_MOTION_SPEED`` style)."""
    b = max(60, min(200, int(bpm)))
    # 60 → ~50, 120 → ~78, 175 → ~100
    lo_b, hi_b = 60, 175
    lo_s, hi_s = 50, 100
    v = lo_s + (b - lo_b) * (hi_s - lo_s) / max(1.0, float(hi_b - lo_b))
    return int(max(45, min(100, round(v))))


class _BpmMotionEnv:
    """Temporarily set gesture / line motion speeds from song BPM."""

    def __init__(self, bpm: int):
        self.bpm = bpm
        self._saved_g = os.environ.get("KAMOUN_GESTURE_SPEED")
        self._saved_m = os.environ.get("KAMOUN_MOTION_SPEED")

    def __enter__(self):
        g = gesture_speed_for_bpm(self.bpm)
        m = min(100, g + 10)
        os.environ["KAMOUN_GESTURE_SPEED"] = str(g)
        os.environ["KAMOUN_MOTION_SPEED"] = str(m)
        return self

    def __exit__(self, *args):
        for key, prev in (("KAMOUN_GESTURE_SPEED", self._saved_g), ("KAMOUN_MOTION_SPEED", self._saved_m)):
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
        return False


def pick_random_move_name(actions_dict: dict) -> str:
    short = [k for k in (
        "nod", "shake_head", "look_up", "look_down", "look_left", "look_right",
        "wave_hand", "wave_right", "bow", "curtsy", "celebrate",
        "applause", "stretch", "side_step",
        "excited", "warm_up", "push_up",
    ) if k in actions_dict]
    if short:
        return random.choice(short)
    if "dance" in actions_dict:
        return "dance"
    return None


def run_beat_synced_dance(
    spider,
    actions_dict,
    move_lock,
    bpm: int,
    track_duration: float,
    music_start_time: float = None,
    stop_event: "threading.Event | None" = None,
):
    """
    Dance for the full track: beat grid is anchored **after** ``DANCE_MUSIC_LEAD_SEC`` so the clock
    matches when moves begin (``music_start_time`` is only used when ``DANCE_ANCHOR_TO_PLAYBACK_T0=1``).

    One move per beat; if a move runs past the next beat, **missed beats are skipped** so the robot
    re-locks to the grid (``DANCE_SKIP_SLIPPED_BEATS=0`` to disable). ``DANCE_BEAT_JITTER`` (default
    0.04) adds human looseness; ``DANCE_STRICT_SYNC=1`` forces metronome-tight steps.

    Servo **speed** follows BPM via ``KAMOUN_GESTURE_SPEED`` / ``KAMOUN_MOTION_SPEED`` for each move
    (slow songs → slower moves). Set ``DANCE_BPM_MOTION_OFF=1`` to keep your global speed settings.

    Returns True if the routine ran to the end of the track, False if stopped early.
    """
    try:
        _lead = float(os.environ.get("DANCE_MUSIC_LEAD_SEC", "0.2"))
    except ValueError:
        _lead = 0.2
    if _lead > 0:
        time.sleep(min(1.5, _lead))
    # Anchor timeline to *now* (post-lead), aligned with when motion starts — not a stale t0 from caller.
    if _env_truthy("DANCE_ANCHOR_TO_PLAYBACK_T0") and music_start_time is not None:
        t_anchor = float(music_start_time)
    else:
        t_anchor = time.perf_counter()
    t_end = t_anchor + max(0.4, min(600.0, float(track_duration)))
    try:
        jitter = float(os.environ.get("DANCE_BEAT_JITTER", "0.04"))
    except ValueError:
        jitter = 0.04
    if _env_truthy("DANCE_STRICT_SYNC"):
        jitter = 0.0
    jitter = max(0.0, min(0.25, jitter))
    base = beat_interval_sec(bpm)
    skip_slip = not _env_truthy("DANCE_SKIP_SLIPPED_BEATS_OFF")
    motion_from_bpm = not _env_truthy("DANCE_BPM_MOTION_OFF")
    if stop_event is None:
        stop_event = threading.Event()
    next_beat = t_anchor
    beat = 0
    while not stop_event.is_set():
        now = time.perf_counter()
        if now >= t_end - 0.01:
            break
        wait = min(next_beat, t_end) - now
        if wait > 0:
            _endw = time.perf_counter() + wait
            while time.perf_counter() < _endw:
                if stop_event.is_set():
                    break
                time.sleep(min(0.08, _endw - time.perf_counter()))
        if stop_event.is_set():
            break
        if time.perf_counter() >= t_end - 0.01:
            break
        with move_lock:
            if motion_from_bpm:
                cm = _BpmMotionEnv(bpm)
                cm.__enter__()
            else:
                cm = None
            try:
                use_full = (
                    beat > 0
                    and (beat % 7 == 0)
                    and "dance" in actions_dict
                    and random.random() < 0.4
                )
                name = "dance" if use_full else pick_random_move_name(actions_dict)
                if not name and actions_dict:
                    name = next(
                        (k for k in ("nod", "wave_hand", "dance", "stand") if k in actions_dict),
                        next(iter(actions_dict.keys())),
                    )
                if not name:
                    time.sleep(base)
                    beat += 1
                    next_beat += base
                    continue
                try:
                    actions_dict[name](spider)
                except Exception as e:
                    print(f"dance move {name}: {e}")
            finally:
                if cm is not None:
                    cm.__exit__(None, None, None)
        beat += 1
        step = base
        if jitter > 0:
            step = base * (1.0 - jitter + 2.0 * jitter * random.random())
        next_beat += step
        if skip_slip:
            now2 = time.perf_counter()
            if now2 > next_beat - 0.15 * base:
                slip = now2 - next_beat
                if slip > 0:
                    skip = int(slip / base) + 1
                    next_beat += skip * base
    return not stop_event.is_set()
