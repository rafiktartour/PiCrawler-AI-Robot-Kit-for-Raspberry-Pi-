"""
Shim: older code may ``from sound_paths import …``. Prefer ``kamoun_sound_paths``.

If you still see ImportError on the Pi, replace this file with the repo copy or
delete any **other** ``sound_paths.py`` that shadows this folder.
"""
from kamoun_sound_paths import (  # noqa: F401
    examples_music_scan_dirs,
    examples_musics_dir,
    examples_sounds_dir,
    gpt_examples_dir,
    music_library_file,
    picrawler_examples_dir,
    play_sound_notify,
    play_wav_via_aplay_async,
    sound_effect_file,
)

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
