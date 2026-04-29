"""
Kamoun / gpt_examples audio layout (Pi default).

- **Sounds:** ``/home/rafikbiko/picrawler/gpt_examples/sounds/*.wav``
- **Music:** ``/home/rafikbiko/picrawler/gpt_examples/musics/`` (also ``Music``, ``music``, ``music_dance``)

Override the app folder with ``KAMOUN_GPT_EXAMPLES`` (or ``KAMOUN_PICRAWLER_GPT_EXAMPLES``).

**Bundled sounds:** files next to this module in ``sounds/`` are tried first (works when the repo
is not installed under the default Pi path).

**Explicit override:** set ``KAMOUN_SOUNDS_DIR`` to a folder containing ``bell.wav``, etc.

Optional legacy Picrawler tree: ``KAMOUN_PICRAWLER_EXAMPLES`` (default
``/home/rafikbiko/picrawler/examples``) is used as a **fallback** for sounds/music
and for tools that still reference ``picrawler_examples_dir()``.

**Web / threading:** short WAVs can be played with ``aplay`` (``play_wav_via_aplay_async``) so a
following ``stop_dance_playback`` on the Robot HAT does not cancel the chime. Use
``DANCE_APLAY_DEVICE`` / ``KAMOUN_NOTIFY_APLAY_DEVICE`` if ALSA needs a specific card.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
from os.path import expanduser

_DEFAULT_GPT_EXAMPLES = "/home/rafikbiko/picrawler/gpt_examples"
_DEFAULT_PICRAWLER_EXAMPLES = "/home/rafikbiko/picrawler/examples"

_sound_notify_lock = threading.Lock()


def _env_truthy(name: str) -> bool:
    v = (os.environ.get(name) or "").strip().lower()
    return v in ("1", "true", "yes", "on", "y")


def _module_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def gpt_examples_dir() -> str:
    """Directory that contains ``sounds/`` and ``musics/`` for this repo (gpt_examples on the Pi)."""
    raw = (
        os.environ.get("KAMOUN_GPT_EXAMPLES")
        or os.environ.get("KAMOUN_PICRAWLER_GPT_EXAMPLES")
        or _DEFAULT_GPT_EXAMPLES
    ).strip()
    if not raw:
        raw = _DEFAULT_GPT_EXAMPLES
    return os.path.abspath(expanduser(raw))


def picrawler_examples_dir() -> str:
    """SunFounder ``picrawler/examples`` root (secondary search path)."""
    raw = (os.environ.get("KAMOUN_PICRAWLER_EXAMPLES") or _DEFAULT_PICRAWLER_EXAMPLES).strip()
    if not raw:
        raw = _DEFAULT_PICRAWLER_EXAMPLES
    return os.path.abspath(expanduser(raw))


def examples_sounds_dir() -> str:
    return os.path.join(gpt_examples_dir(), "sounds")


def examples_musics_dir() -> str:
    return os.path.join(gpt_examples_dir(), "musics")


def examples_music_scan_dirs() -> list:
    """Music folders under ``gpt_examples`` first, then under ``picrawler/examples`` if different."""
    names = ("musics", "Music", "music", "music_dance")
    seen: set = set()
    out: list = []

    def add_root(root: str) -> None:
        if not root or not os.path.isdir(root):
            return
        for name in names:
            cand = os.path.abspath(os.path.join(root, name))
            if os.path.isdir(cand) and cand not in seen:
                seen.add(cand)
                out.append(cand)

    add_root(gpt_examples_dir())
    g = os.path.normpath(gpt_examples_dir())
    p = os.path.normpath(picrawler_examples_dir())
    if p != g:
        add_root(p)
    return out


def sound_effect_file(filename: str) -> str:
    """
    Resolve a sound file: ``KAMOUN_SOUNDS_DIR``, then ``<this package>/sounds/``,
    then ``gpt_examples/sounds/``, ``picrawler/examples/sounds/``, then ``./sounds/``.
    """
    name = os.path.basename(filename)
    raw_dir = (os.environ.get("KAMOUN_SOUNDS_DIR") or "").strip()
    if raw_dir:
        d = os.path.abspath(expanduser(raw_dir))
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    bundled = os.path.join(_module_dir(), "sounds", name)
    if os.path.isfile(bundled):
        return bundled
    for base in (examples_sounds_dir(), os.path.join(picrawler_examples_dir(), "sounds")):
        primary = os.path.join(base, name)
        if os.path.isfile(primary):
            return primary
    legacy = os.path.join(os.getcwd(), "sounds", name)
    if os.path.isfile(legacy):
        return legacy
    return os.path.join(examples_sounds_dir(), name)


def play_wav_via_aplay_async(path: str) -> bool:
    """
    Fire-and-forget ``aplay`` for a WAV (separate from Robot HAT ``Music``), so dance/music
    teardown does not cancel the sample. Returns True if ``aplay`` was started.
    """
    if os.name == "nt" or not path or not os.path.isfile(path):
        return False
    if not path.lower().endswith(".wav"):
        return False
    aplay = shutil.which("aplay")
    if not aplay:
        return False
    dev = (os.environ.get("KAMOUN_NOTIFY_APLAY_DEVICE") or os.environ.get("DANCE_APLAY_DEVICE") or "").strip()
    cmd = [aplay, "-q"]
    if dev:
        cmd.extend(["-D", dev])
    cmd.append(path)
    try:
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except OSError:
        return False


def _try_mpg123_async(path: str) -> bool:
    if os.name == "nt" or not path or not os.path.isfile(path):
        return False
    low = path.lower()
    if not low.endswith((".mp3", ".ogg")):
        return False
    mpg = shutil.which("mpg123")
    if not mpg:
        return False
    dev = (os.environ.get("KAMOUN_NOTIFY_MPG123_AUDIO") or os.environ.get("DANCE_APLAY_DEVICE") or "").strip()
    try:
        if dev and low.endswith(".mp3"):
            subprocess.Popen(
                [mpg, "-a", dev, "-q", path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        else:
            subprocess.Popen(
                [mpg, "-q", path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        return True
    except OSError:
        return False


def play_sound_notify(music, filename: str, volume: int = 90) -> None:
    """
    Play a short asset from ``sounds/``: ``.wav`` via Robot HAT ``sound_play_threading`` / ``sound_play``,
    with ``aplay`` fallback on POSIX; ``.mp3`` / ``.ogg`` via ``mpg123`` when available, else ``music_play``.

    If ``music`` is None, only system players (``aplay`` / ``mpg123``) are used.

    Set ``KAMOUN_NOTIFY_MP3_CMDLINE_FIRST=1`` to try ``mpg123`` before ``music_play`` (avoids blocking
    some HTTP worker threads).
    """
    path = sound_effect_file(filename)
    if not path or not os.path.isfile(path):
        if _env_truthy("KAMOUN_DEBUG_SOUND"):
            print(f"[sound] missing file: {filename!r} -> {path!r}")
        return
    low = path.lower()
    prefer_mp3_cli = _env_truthy("KAMOUN_NOTIFY_MP3_CMDLINE_FIRST")
    prefer_wav_aplay = _env_truthy("KAMOUN_NOTIFY_WAV_APLAY_FIRST")

    with _sound_notify_lock:
        try:
            if low.endswith(".wav"):
                if prefer_wav_aplay and play_wav_via_aplay_async(path):
                    return
                if music is not None:
                    try:
                        if hasattr(music, "sound_play_threading"):
                            music.sound_play_threading(path, volume=volume)
                            return
                        if hasattr(music, "sound_play"):
                            music.sound_play(path, volume)
                            return
                    except Exception:
                        pass
                if play_wav_via_aplay_async(path):
                    return
                return

            if low.endswith((".mp3", ".ogg")):
                if prefer_mp3_cli and _try_mpg123_async(path):
                    return
                if music is not None:
                    mp = getattr(music, "music_play", None)
                    if callable(mp):
                        try:
                            mp(path)
                            try:
                                mv = getattr(music, "music_set_volume", None)
                                if callable(mv):
                                    mv(min(100, max(1, int(volume))))
                            except Exception:
                                pass
                            return
                        except Exception:
                            pass
                if _try_mpg123_async(path):
                    return
        except Exception as ex:
            if _env_truthy("KAMOUN_DEBUG_SOUND"):
                print(f"[sound] play_sound_notify error: {ex!r}")


def music_library_file(filename: str) -> str:
    """
    Resolve a track under scanned music dirs (gpt_examples first), then cwd ``musics``/``Music``.
    """
    name = os.path.basename(filename)
    for root in examples_music_scan_dirs():
        p = os.path.join(root, name)
        if os.path.isfile(p):
            return p
    for rel in ("musics", "Music"):
        legacy = os.path.join(os.getcwd(), rel, name)
        if os.path.isfile(legacy):
            return legacy
    return os.path.join(examples_musics_dir(), name)


__all__ = [
    "gpt_examples_dir",
    "picrawler_examples_dir",
    "examples_sounds_dir",
    "examples_musics_dir",
    "examples_music_scan_dirs",
    "sound_effect_file",
    "play_sound_notify",
    "play_wav_via_aplay_async",
    "music_library_file",
]
