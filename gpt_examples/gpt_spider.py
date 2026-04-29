from openai_helper import ClaudeHelper
from keys import ANTHROPIC_API_KEY
from preset_actions import *
from utils import *
import behavior_modes
import dance_music
import web_lookup
from avoid import create_sonar

import readline # optimize keyboard input, only need to import

import speech_recognition as sr

from picrawler import Picrawler
from robot_hat import Music, Pin

import time
import threading
import random

import os
import re
import sys
import html
import json
import tempfile
import subprocess
import shutil
import io
import wave
from urllib.parse import parse_qs, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import List, Optional, Tuple

os.popen("pinctrl set 20 op dh") # enable robot_hat speake switch
current_path = os.path.dirname(os.path.abspath(__file__))
os.chdir(current_path) # change working directory

input_mode = None
with_img = True
args = sys.argv[1:]
if '--keyboard' in args:
    input_mode = 'keyboard'
else:
    input_mode = 'voice'

if '--no-img' in args:
    with_img = False
else:
    with_img = True

# Claude (Anthropic) init
# =================================================================
if len(ANTHROPIC_API_KEY) < 20:
    raise ValueError(
        "\n\nSet ANTHROPIC_API_KEY in `keys.py` or the environment (Anthropic console).\n"
    )

claude = ClaudeHelper(ANTHROPIC_API_KEY)

# LANGUAGE = ['zh', 'en'] # config stt language code, https://en.wikipedia.org/wiki/List_of_ISO_639_language_codes
LANGUAGE = []

VOLUME_DB = 3 # tts voloume gain, preferably less than 5db

# TTS: name is spoken as Kaah-moon via openai_helper (Kaahmoon). Override: KAMOUN_SPEAK_AS=Kamoun for raw spelling.
TTS_VOICE = "male"

SOUND_EFFECT_ACTIONS = []
CAMERA_STARTED = False

# Simple intent check: does the user ask about vision?
def _is_vision_request(text: str) -> bool:
    if not text:
        return False
    t = text.lower()
    # More specific triggers to reduce false positives
    triggers = [
        'what do you see', 'what can you see', 'describe what you see',
        'describe the image', 'what is in front', 'what do you see now',
        'what are you seeing', 'what does the camera see', 'look around',
        'describe the camera', 'what do you see in the camera', 'what are you looking at',
        'what am i showing',
        'what can you see now', 'tell me what you see', 'what do you see there',
        'what are you seeing now', 'what do you see on camera', 'describe what i show',
        'describe the scene', 'describe the view', 'describe view', 'describe scene',
        'use the camera', 'use your camera', 'take a picture', 'analyze this image',
        'see anything', 'look at this',
        'what is in front of you', 'what is in front of me'
    ]
    # Check if the user is asking a question
    is_question = '?' in t or t.startswith('what') or t.startswith('who') or t.startswith('where') or t.startswith('when') or t.startswith('why') or t.startswith('how')

    if any(kw in t for kw in triggers):
        return True

    # Only trigger on broad terms if it's a question
    if is_question and any(kw in t for kw in ['this', 'that', 'it']):
        if any(kw in t for kw in ['camera', 'image', 'picture', 'photo', 'vision']):
            return True

    return False

# Does the user ask for math help on what the camera sees? (Avoid bare "what is" — too broad.)
def _is_math_help_request(text: str) -> bool:
    if not text:
        return False
    t = text.lower()
    strong = [
        "solve this", "solve it", "solve the", "solve equation", "solve the problem", "solve what",
        "math problem", "math homework", "math question", "help with math", "help me solve",
        "equation", "equations", "algebra", "calculus", "geometry problem", "integral", "derivative",
        "worksheet", "homework problem", "show your work", "step by step",
        "compute this", "calculate this", "evaluate this", "what is the answer to",
        "fraction problem", "word problem",
    ]
    if any(kw in t for kw in strong):
        return True
    if "what is" in t and any(
        x in t
        for x in (
            "plus",
            "minus",
            "times",
            "divided",
            "squared",
            "power",
            "^",
            "=",
            "fraction",
            "percent",
            "%",
            "integral",
            "sum",
            "product",
            "quotient",
            "derivative",
        )
    ):
        return True
    if any(a in t for a in ("solve", "math")) and any(b in t for b in ("paper", "sheet", "board", "written", "camera", "see", "showing")):
        return True
    return False

# Safe image capture helper
def _capture_image(img_path: str) -> bool:
    try:
        # cv2 and Vilib are imported only when with_img is True
        from vilib import Vilib  # type: ignore
        import cv2  # type: ignore
        # Prefer current frame if available
        if hasattr(Vilib, 'img') and Vilib.img is not None:
            return cv2.imwrite(img_path, Vilib.img)
        # Fallback: try Vilib.take_photo if available
        if hasattr(Vilib, 'take_photo'):
            try:
                Vilib.take_photo(img_path)
                return os.path.exists(img_path)
            except Exception:
                pass
        return False
    except Exception:
        return False

# Ensure camera is started on-demand
def _ensure_camera_started() -> bool:
    global CAMERA_STARTED, with_img
    if CAMERA_STARTED:
        return True
    try:
        from vilib import Vilib  # type: ignore
        import cv2  # noqa: F401
        Vilib.camera_start(vflip=False, hflip=False)
        Vilib.show_fps()
        Vilib.display(local=False, web=True)
        # wait for flask server
        start_wait = time.time()
        while True:
            if getattr(Vilib, 'flask_start', False):
                break
            if time.time() - start_wait > 5:
                break
            time.sleep(0.01)
        time.sleep(0.2)
        CAMERA_STARTED = True
        with_img = True
        return True
    except Exception:
        return False

# Wake word detection: respond immediately when heard
def _is_wake_word(text: str) -> bool:
    if not text:
        return False
    t = text.lower()
    wake_words = ['kamoun', 'kamoon']
    return any(w in t for w in wake_words)

# Wake: one short phrase so TTS returns fast (no random long line).
WAKE_TTS_QUICK = "I'm here."
# Random standby fidgets (nod, look, etc.). Off by default — robot still until you talk; model actions still run.
# Re-enable: export ENABLE_IDLE_MICRO_MOVES=1
ENABLE_IDLE_MICRO_MOVES = (os.environ.get("ENABLE_IDLE_MICRO_MOVES") or "").strip().lower() in ("1", "true", "yes", "on")
# Extra nod/shake before model actions from sentiment. Off by default.
ENABLE_SENTIMENT_GESTURES = (os.environ.get("ENABLE_SENTIMENT_GESTURES") or "").strip().lower() in ("1", "true", "yes", "on")
# If 1, stand before every listen (old behavior). Default 0: keep sit/stand until the user asks to change pose.
AUTO_STAND_BEFORE_LISTEN = (os.environ.get("KAMOUN_AUTO_STAND_BEFORE_LISTEN") or "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Sentiment detection and mapping to actions
def _infer_sentiment(text: str):
    if not text:
        return None
    t = text.lower()
    if any(k in t for k in ['sorry', 'apolog', "i can't", 'cannot', 'unable', 'unfortunately']):
        return 'apologetic'
    if any(k in t for k in ['maybe', 'perhaps', 'not sure', 'i think', 'might', 'could be', 'unsure']):
        return 'uncertain'
    if any(k in t for k in ['great', 'glad', 'happy', 'awesome', 'nice', 'cool', 'sure', 'of course', 'yes!', 'yay']):
        return 'positive'
    return None

def _sentiment_to_action(sentiment: str):
    mapping = {
        'positive': 'wave_hand',
        'uncertain': 'shake_head',
        'apologetic': 'look_down',
    }
    return mapping.get(sentiment)

# car init
# =================================================================
# Claim ultrasonic D2/D3 before Picrawler() reserves GPIO for servos (same physical lines otherwise).
# Set KAMOUN_NO_ULTRASONIC=1 if sonar init causes lgpio "GPIO busy" and blocks Picrawler on your board.
if (os.environ.get("KAMOUN_NO_ULTRASONIC") or "").strip().lower() in ("1", "true", "yes", "on"):
    sonar = None
    print("KAMOUN_NO_ULTRASONIC: skipping ultrasonic (avoid mode will be unavailable).")
else:
    sonar = create_sonar()


def _init_picrawler_with_retries():
    """Picrawler() can fail with lgpio ``GPIO busy`` if another process holds pins; retry with backoff."""
    try:
        n = int((os.environ.get("KAMOUN_PICRAWLER_INIT_RETRIES") or "5").strip() or "5")
    except ValueError:
        n = 5
    n = max(1, min(12, n))
    try:
        delay = float((os.environ.get("KAMOUN_PICRAWLER_INIT_DELAY_SEC") or "0.7").strip() or "0.7")
    except ValueError:
        delay = 0.7
    delay = max(0.15, min(3.0, delay))
    last_err = None
    for attempt in range(1, n + 1):
        try:
            spider = Picrawler()
            if attempt > 1:
                print(f"Picrawler: OK on attempt {attempt}/{n}.")
            return spider
        except Exception as e:
            last_err = e
            msg = str(e).lower()
            busy = "busy" in msg or "gpio" in msg or "in use" in msg
            if attempt < n and busy:
                print(f"Picrawler init attempt {attempt}/{n} failed ({e!r}); retry in {delay:.2f}s …")
                time.sleep(delay)
                delay = min(delay * 1.25, 2.5)
                continue
            break
    raise RuntimeError(last_err if last_err else "Picrawler() failed")


try:
    my_spider = _init_picrawler_with_retries()
    time.sleep(1)
except Exception as e:
    raise RuntimeError(e)

# action_flow = ActionFlow(my_spider)

music = Music()

# Shared with background behaviors (obstacle / follow) and beat-synced dance; must wrap all leg motion.
robot_move_lock = threading.RLock()

led = Pin("LED")

# Beat dance runs in a thread so voice/keyboard can still send "stop".
dance_thread = None
dance_stop_event = None

# Numbered dance track picker (after user asks to dance).
dance_menu_tracks = []  # type: list[str]  # 1-based for the user
dance_menu_active = False
# Barge-in during dance-menu TTS: 1-based index; applied when the wait returns.
barge_dance_menu_pick = None  # type: Optional[int]
try:
    _dmm = int((os.environ.get("DANCE_MENU_MAX_TRACKS") or "200").strip() or "200")
    DANCE_MENU_MAX_TRACKS = max(10, min(500, _dmm))
except ValueError:
    DANCE_MENU_MAX_TRACKS = 200
# Legacy: was “first N long descriptions”; menu TTS is now compact (DANCE_MENU_TTS_MAX).
DANCE_MENU_TTS_MAX = 25  # max “n Name” items spoken in one line; rest “say 1 to N”
try:
    _dm = int((os.environ.get("DANCE_MENU_TTS_MAX") or "25").strip() or 25)
    DANCE_MENU_TTS_MAX = max(4, min(30, _dm))
except ValueError:
    DANCE_MENU_TTS_MAX = 25

# Vilib start
# =================================================================
if with_img:
    from vilib import Vilib
    import cv2

    Vilib.camera_start(vflip=False,hflip=False)
    Vilib.show_fps()
    Vilib.display(local=False,web=True)

    while True:
        if Vilib.flask_start:
            break
        time.sleep(0.01)

    time.sleep(.5)
    print('\n')
    try:
        CAMERA_STARTED = True
    except Exception:
        pass

# speech_recognition init
# =================================================================
'''
self.energy_threshold = 300  # minimum audio energy to consider for recording
self.dynamic_energy_threshold = True
self.dynamic_energy_adjustment_damping = 0.15
self.dynamic_energy_ratio = 1.5
self.pause_threshold = 0.8  # seconds of non-speaking audio before a phrase is considered complete
self.operation_timeout = None  # seconds after an internal operation (e.g., an API request) starts before it times out, or ``None`` for no timeout

self.phrase_threshold = 0.3  # minimum seconds of speaking audio before we consider the speaking audio a phrase - values below this are ignored (for filtering out clicks and pops)
self.non_speaking_duration = 0.5  # seconds of non-speaking audio to keep on both sides of the recording

'''
recognizer = sr.Recognizer()


def _apply_fast_listening_profile(rec: sr.Recognizer) -> None:
    """Tuned for lower latency: shorter end-of-phrase wait, calmer dynamic energy (same env as openai_helper)."""
    try:
        rec.pause_threshold = float(os.environ.get("VOICE_PAUSE", "0.42"))
    except ValueError:
        rec.pause_threshold = 0.42
    try:
        rec.non_speaking_duration = float(os.environ.get("VOICE_NON_SPEAK", "0.25"))
    except ValueError:
        rec.non_speaking_duration = 0.25
    try:
        d = float((os.environ.get("VOICE_DYN_DAMPING") or "0.12").strip() or 0.12)
    except ValueError:
        d = 0.12
    try:
        r = float((os.environ.get("VOICE_DYN_RATIO") or "1.4").strip() or 1.4)
    except ValueError:
        r = 1.4
    rec.dynamic_energy_adjustment_damping = d
    rec.dynamic_energy_ratio = max(0.1, min(2.0, r))
    try:
        pht = float(os.environ.get("VOICE_PHRASE_THRESH") or "0.28")
    except ValueError:
        pht = 0.28
    if hasattr(rec, "phrase_threshold"):
        rec.phrase_threshold = max(0.15, min(0.8, pht))


_apply_fast_listening_profile(recognizer)


def _is_audio_stream_error(exc: Exception) -> bool:
    s = str(exc).lower()
    return (
        "portaudio" in s
        or "stream closed" in s
        or "portaudio not initialized" in s
        or "invalid input device" in s
        or "unanticipated host error" in s
        or "audio device" in s
    )


def _recover_audio_input(delay_sec: float = 0.8) -> None:
    """Best-effort mic recovery after PortAudio/stream failures."""
    global recognizer
    try:
        time.sleep(max(0.2, min(3.0, delay_sec)))
    except Exception:
        pass
    recognizer = sr.Recognizer()
    _apply_fast_listening_profile(recognizer)


def _is_fatal_audio_crash(exc: Exception) -> bool:
    s = str(exc).lower()
    return (
        "stream closed" in s
        or "portaudio not initialized" in s
        or "invalid input device" in s
        or "unanticipated host error" in s
    )

# Microphone: lower VOICE_AMBIENT_SEC = faster loop (less silence sampling); 2nd listen skips recal if VOICE_RECAL_EVERY=2
VOICE_AMBIENT_SEC = float((os.environ.get("VOICE_AMBIENT_SEC") or "0.12").strip() or "0.12")
VOICE_FOLLOW_AMBIENT_SEC = float((os.environ.get("VOICE_FOLLOW_AMBIENT_SEC") or "0.1").strip() or "0.1")
try:
    VOICE_RECAL_EVERY = max(1, int((os.environ.get("VOICE_RECAL_EVERY") or "2").strip() or "2"))
except ValueError:
    VOICE_RECAL_EVERY = 2
try:
    VOICE_PHRASE_MAX_SEC = int((os.environ.get("VOICE_PHRASE_MAX_SEC") or "12").strip() or "12")
except ValueError:
    VOICE_PHRASE_MAX_SEC = 12
try:
    VOICE_FOLLOW_PHRASE_MAX = int(
        (os.environ.get("VOICE_FOLLOW_PHRASE_MAX") or str(min(20, VOICE_PHRASE_MAX_SEC + 6))).strip() or "18"
    )
except (ValueError, TypeError):
    VOICE_FOLLOW_PHRASE_MAX = 18
try:
    VOICE_STT_RETRIES = max(0, int((os.environ.get("VOICE_STT_RETRIES") or "1").strip() or 1))
except ValueError:
    VOICE_STT_RETRIES = 1
try:
    # Default listen timeout so the loop does not hang forever when no speech is captured.
    VOICE_LISTEN_TIMEOUT = max(3, int((os.environ.get("VOICE_LISTEN_TIMEOUT") or "8").strip() or "8"))
except ValueError:
    VOICE_LISTEN_TIMEOUT = 8

# Log voice commands into `history` so "do that again" / "what was that?" have context (no extra TTS).
KAMOUN_MODE_IN_HISTORY = (os.environ.get("KAMOUN_MODE_IN_HISTORY") or "1").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

_voice_listen_count = 0

# If 1: every message that goes to the LLM also calls _stop_background_behaviors (stops follow/avoid). Default 0 so "stop" or explicit end is used.
STOP_BG_ON_CHAT = (os.environ.get("KAMOUN_STOP_BG_ON_CHAT") or "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Obstacle avoidance: start with no TTS and (by default) no success line on the console; set to 0 for a short status line.
AVOID_MODE_QUIET = (os.environ.get("KAMOUN_AVOID_MODE_QUIET") or "1").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Lightweight web controller (camera + movement buttons).
WEB_CTRL_ENABLE = (os.environ.get("KAMOUN_WEB_CTRL") or "1").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
try:
    WEB_CTRL_PORT = int((os.environ.get("KAMOUN_WEB_PORT") or "8099").strip() or "8099")
except ValueError:
    WEB_CTRL_PORT = 8099
WEB_CTRL_HOST = (os.environ.get("KAMOUN_WEB_HOST") or "0.0.0.0").strip() or "0.0.0.0"
WEB_REBOOT_ENABLE = (os.environ.get("KAMOUN_WEB_REBOOT_ENABLE") or "1").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
WEB_CAM_URL = (
    os.environ.get("KAMOUN_WEB_CAM_URL")
    or "http://10.84.133.100:9000/mjpg"
).strip()
try:
    # Web push-to-talk loudness boost (dB). Higher = louder.
    WEB_PTT_GAIN_DB = float((os.environ.get("KAMOUN_WEB_PTT_GAIN_DB") or "16").strip() or "16")
except ValueError:
    WEB_PTT_GAIN_DB = 16.0

# Local SR.Microphone can coexist with the web UI; only web PTT relay briefly pauses the listen loop.
# Set KAMOUN_LOCAL_MIC_ENABLE=0 if your board gets ALSA/PyAudio conflicts (web-only mic).
_lm_default = "1"
LOCAL_MIC_ENABLE = (os.environ.get("KAMOUN_LOCAL_MIC_ENABLE") or _lm_default).strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
# Optional explicit ALSA capture device for web robot-mic monitor, e.g. "hw:1,0".
ARECORD_CAPTURE_DEVICE = (os.environ.get("KAMOUN_ARECORD_CAPTURE_DEVICE") or "").strip()
_AUTO_ARECORD_DEVICE = None
_ROBOT_MIC_LOG_ONCE: Optional[str] = None
# After first ffmpeg success ("DEFAULT" | device string): skip full ALSA probing on each poll.
_ROBOT_MIC_FFMPEG_HOT_TAG: Optional[str] = None

# If 1 (default): browser push-to-talk audio is decoded and played on the robot speaker (walkie-talkie).
# If 0: relay off — robot mic still streams to the browser via /api/robot_mic only.
PTT_RELAY_TO_ROBOT = (os.environ.get("KAMOUN_PTT_RELAY_TO_ROBOT") or "1").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
try:
    _rm_min = float((os.environ.get("KAMOUN_ROBOT_MIC_MIN_AVG") or "32").strip() or "32")
except ValueError:
    _rm_min = 32.0
ROBOT_MIC_MIN_AVG = max(0.0, _rm_min)
try:
    ROBOT_MIC_CHUNK_SEC = float(
        (os.environ.get("KAMOUN_ROBOT_MIC_CHUNK_SEC") or "1.35").strip() or "1.35"
    )
except ValueError:
    ROBOT_MIC_CHUNK_SEC = 1.35
ROBOT_MIC_CHUNK_SEC = max(0.4, min(2.2, ROBOT_MIC_CHUNK_SEC))


def _parse_robot_mic_sample_rates() -> Tuple[int, ...]:
    raw = (os.environ.get("KAMOUN_ROBOT_MIC_SAMPLE_RATES") or "16000,44100,48000").strip()
    rates: List[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            rates.append(int(part))
        except ValueError:
            pass
    return tuple(rates) if rates else (16000, 44100, 48000)


_ROBOT_MIC_RATES_SAVED = None


def _robot_mic_rates() -> Tuple[int, ...]:
    global _ROBOT_MIC_RATES_SAVED
    if _ROBOT_MIC_RATES_SAVED is None:
        _ROBOT_MIC_RATES_SAVED = _parse_robot_mic_sample_rates()
    return _ROBOT_MIC_RATES_SAVED


ROBOT_MIC_FFMPEG_FIRST = (
    (os.environ.get("KAMOUN_ROBOT_MIC_FFMPEG_FIRST") or "1").strip().lower()
    in ("1", "true", "yes", "on")
)
# PyAudio SR.Microphone at 16 kHz triggers paInvalidSampleRate on many boards; keep off unless set.
ROBOT_MIC_PORTAUDIO_FALLBACK = (
    (os.environ.get("KAMOUN_ROBOT_MIC_PORTAUDIO_FALLBACK") or "0").strip().lower()
    in ("1", "true", "yes", "on")
)


def _robot_mic_log_once(tag: str) -> None:
    global _ROBOT_MIC_LOG_ONCE
    if tag == _ROBOT_MIC_LOG_ONCE:
        return
    _ROBOT_MIC_LOG_ONCE = tag
    gray_print(tag)


def _list_arecord_cards() -> List[str]:
    ar = shutil.which("arecord")
    if not ar:
        return []
    try:
        scan = subprocess.run([ar, "-l"], capture_output=True, timeout=4)
        txt = (scan.stdout or b"").decode("utf-8", errors="ignore")
        return list(re.findall(r"card\s+(\d+):", txt))
    except Exception:
        return []


def _ffmpeg_capture_pcm_wav(alsa_input: Optional[str], max_sec: float) -> Tuple[bool, bytes]:
    """Capture WAV via ffmpeg ALSA (resampling to mono 16 kHz PCM for browser decoding)."""
    ff = shutil.which("ffmpeg")
    if not ff:
        return False, b""
    dur = max(0.2, min(2.2, float(max_sec)))
    alsa = (alsa_input or "").strip() or "default"
    cmd = [
        ff,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "alsa",
        "-thread_queue_size",
        "4096",
        "-i",
        alsa,
        "-t",
        f"{dur:.2f}",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-sample_fmt",
        "s16",
        "-acodec",
        "pcm_s16le",
        "-f",
        "wav",
        "-",
    ]
    try:
        p = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=max(3, int(dur) + 4),
        )
        data = p.stdout or b""
        if p.returncode == 0 and len(data) > 128:
            return True, data
    except Exception:
        pass
    return False, b""

# STT may still miss `fix_common_stt_mishearings` on some code paths, or mangle
# "obstacle" into obsticle / obsticl / avoidness / a void, etc. Match them here as well.
_AVOID_OBST_MESS = re.compile(
    r"\b(obstacles?|obsticle|obsticles|obstic(?:le|les|ale|ales)|obstical|obsticl\w*?|obstcules?|obstackl(?:e|es)|obbestacle)\b",
    re.I,
)
_AVOID_VERB = re.compile(
    r"\b(avoids?|avoid(ance|ness|ing|ed)|avoidanse|avoide(ing|s|d)?|a\s+void|dodge|evade|watch\s+out|avoidence)\b",
    re.I,
)


def _wants_negated_avoidance_intent(t: str) -> bool:
    """User said they do *not* want avoidance / to turn it on (avoid false starts)."""
    t = (t or "").strip().lower()
    if re.search(
        r"\b(don'?t|do not|never|no)\s+(turn\s+on|start|enable|use|run|activate|switch on)\b.*(avoid|ultra|sonar|bump|obst)",
        t,
    ):
        return True
    if re.search(r"\b(don'?t|do not|never)\s+avoid(ance|ing|ed|s| obstacles?)?\b", t):
        return True
    if re.search(r"\b(turn|switch)\s+off.*\b(avoid(ance)?|ultra|sonar)\b", t):
        return True
    if re.search(r"\bnot\s+avoid(ing|ed|ance|)?\b", t):
        return True
    return False


def _normalize_mode_command_text(text: str) -> str:
    """
    Unify STT / mic quirks for mode parsing (dance, avoid) before substring and regex matching.
    """
    t = (text or "").strip()
    t = t.lower()
    t = web_lookup.fix_common_stt_mishearings(t)
    t = t.replace("’", "'")
    t = t.replace("‘", "'")
    t = t.replace("\u2019", "'")
    t = t.replace("\u2018", "'")
    t = t.replace("\u00b4", "'")
    t = t.replace("\u201c", '"').replace("\u201d", '"')
    # "Let's" → common STT: "less", "lets", "let is", "let you", "left's"
    t = re.sub(r"\blet\s*'\s*s\s+dance\b", "let's dance", t)
    t = re.sub(r"\blet\s*'\s*is\s+dance\b", "let's dance", t)
    t = re.sub(r"\b(let|lets)\s+is\s+dance\b", "let's dance", t)
    t = re.sub(r"\blet\s*you\s+dance\b", "let's dance", t)
    t = re.sub(r"\blet\s*me\s+dance\b", "let's dance", t)
    t = re.sub(r"\bless\s+dance\b", "lets dance", t)
    t = re.sub(r"\bles\s+dance\b", "lets dance", t)
    t = re.sub(
        r"\b(let'?s?|let us|lets?|less)\s+(dents|dants|bance|dence|dancing|dancer|danced)\b",
        "lets dance",
        t,
    )
    t = t.replace("obsticls", "obstacles")
    t = t.replace("obsticales", "obstacles")
    # Very short: common mis-hear of "dance" alone
    t2 = t.strip(".,! ")
    if t2 in ("dents", "dants", "bance", "dence"):
        t = "dance"
    # "Follow me" with drawn-out vowels (follow meee) or "followmee" run-together
    t = re.sub(r"\b(follow)\s+me{2,}\b", r"\1 me", t)
    t = re.sub(r"\bfollowmee+\b", "follow me", t)
    t = re.sub(r"\bfollow\s*me+\b", "follow me", t)
    # Extra common "follow me" STT distortions.
    t = re.sub(r"\bfi+o+l+l+o+w+\s*me\b", "follow me", t)
    t = re.sub(r"\bfol+ow+\s*me\b", "follow me", t)
    t = re.sub(r"\bfallow\s*me\b", "follow me", t)
    t = re.sub(r"\bfullow\s*me\b", "follow me", t)
    t = re.sub(r"\bfollow\s+my\b", "follow me", t)
    # Extra obstacle variants.
    t = re.sub(r"\bovoid\b", "avoid", t)
    t = re.sub(r"\baviod\b", "avoid", t)
    t = re.sub(r"\bavoit\b", "avoid", t)
    t = re.sub(r"\bavoide\b", "avoid", t)
    t = re.sub(r"\bobsticles\b", "obstacles", t)
    t = re.sub(r"\bobsticle\b", "obstacle", t)
    t = re.sub(r"\bobstakles\b", "obstacles", t)
    t = re.sub(r"\bobstackle(s)?\b", r"obstacle\1", t)
    t = re.sub(r"\bobstacl[ei]?\b", "obstacle", t)
    t = re.sub(r"\bobstic[kl]\w*\b", "obstacle", t)
    return t


def _wants_avoidance_command(t: str) -> bool:
    """
    Phrases for ultrasonic obstacle avoidance — must match *before* the model so we never
    get 'no such action' for avoid / sonar / bump intents.
    """
    t = _normalize_mode_command_text(t)
    if not t:
        return False
    if _wants_negated_avoidance_intent(t):
        return False
    literal = (
        "obstacle avoidance",
        "avoid obstacles",
        "avoid obstacle",
        "start avoidance",
        "start obstacle",
        "enable avoidance",
        "turn on avoidance",
        "ultrasonic avoidance",
        "ultrasound avoidance",
        "sonar avoidance",
        "use the ultrasonic",
        "use ultrasonic",
        "use the sonar",
        "use sonar",
        "watch for obstacles",
        "navigate obstacles",
        "path around",
        "don't bump",
        "do not bump",
        "don't hit",
        "do not hit",
        "careful walking",
        "no bumping",
        "clear of obstacles",
        "avoid the obstacles",
        "turn on the ultrasonic",
        "start obstacle avoidance",
        "obstacle avoidness",  # common STT/typo
        "obsticl avoidness",
        "obstical avoidance",
        "avoid obsticls",
    )
    if any(p in t for p in literal):
        return True
    if re.search(
        r"\b(please\s+)?(can\s+you|could\s+you|will\s+you|)\s*(turn\s+on|start|enable|use|activate|begin|switch\s+on)\b",
        t,
    ) and re.search(
        r"\b(ultrasonic|ultrasound|sonar|obstacle\s+avoid(ance|ing|ed)?|obstacle-avoid(ance|ing|ed)?|avoidance\s*mode|the\s+ultra(sonic|sound)?\s*sensor?)\b",
        t,
    ):
        return True
    if re.search(
        r"\b(ultrasonic|ultrasound|sonar|distance)\s*(sensor|mode|detection|range)?\b",
        t,
    ) and re.search(
        r"\b(avoid(ance|ing|ed|s?)?|on|obstacle|obstacles?|bump|wall|close|near|path|for\s+obstacles?|range)\b",
        t,
    ):
        return True
    if _AVOID_VERB.search(t) and _AVOID_OBST_MESS.search(t):
        return True
    if re.search(r"\b(avoid(ing|ed|ance)?|dodge|evade|avoide)\b", t) and re.search(
        r"\b(obstacles?|objects?|walls?|bump|crashes?|hitting|stuff in the way|in my way)\b", t
    ):
        return True
    if re.search(r"\b(ultrasonic|ultrasound|sonar|distance)\s*(sensor|mode|detection|range)?\b", t) and re.search(
        r"\b(avoid|obstacle|bump|wall|close|near|range|path)\b", t
    ):
        return True
    if re.search(r"\b(safe path|no collision|collision)\b", t) and re.search(
        r"\b(walk|move|drive|go|path|obstacle|around)\b", t
    ):
        return True
    # Broad: any *avoid* with any *obst…* (catches "avoid obsticls", STT run-ons)
    if re.search(r"\b(avoide?|avoid\w*)\b", t) and re.search(
        r"\b(obst\w{2,18}|bump(ing|ed|s|)?|walls?|collision)\b", t
    ):
        return True
    return False


def _stt_languages_for_listen():
    """
    VOICE_STT_LANG:
      - auto (default): try en-US then zh-CN (good for mixed EN/ZH; English names first).
      - en / en-US: English only — faster STT, often better for proper names in English.
      - zh / zh-CN: Chinese only.
    """
    v = (os.environ.get("VOICE_STT_LANG") or "auto").strip().lower()
    if v in ("", "auto", "bi", "both", "bilingual", "en-zh", "zh-en", "mix"):
        # Keep helper-compatible list shape. openai_helper maps ["zh","en"] -> try en-US first.
        return ["zh", "en"]
    if v in ("en", "english", "en-us", "en-gb", "en-usa"):
        return "en-US"
    if v in ("zh", "chinese", "zh-cn", "cmn", "zh-tw", "zh-hk"):
        return "zh-CN"
    return ["zh", "en"]


def _looks_like_mode_phrase(text: str) -> bool:
    """
    Cheap intent gate used during STT fallback ranking (no side effects).
    """
    t = _normalize_mode_command_text(text or "")
    if not t:
        return False
    if _is_global_stop_command(t):
        return True
    if _wants_avoidance_command(t) or _wants_follow_command(t):
        return True
    if "dance" in t or re.search(r"\b(let'?s|lets|let us|wanna)\b.{0,24}\bdance\b", t):
        return True
    if any(p in t for p in _BACKGROUND_STOP_PHRASES):
        return True
    return False


def _stt_best_effort_text(audio) -> str:
    """
    Robust voice decode:
    1) Claude STT (primary),
    2) Google STT fallback across languages,
    then rank candidates so mode commands are less likely to be missed.
    """
    candidates = []
    saw_request_error = False
    stt_out = claude.stt(audio, language=_stt_languages_for_listen())
    if isinstance(stt_out, str):
        c = web_lookup.fix_common_stt_mishearings(stt_out).strip()
        if c:
            candidates.append(c)
            # Fast path: if the primary engine already produced a clear mode command, do not
            # spend extra time on fallback engines.
            if _looks_like_mode_phrase(c):
                return c
    elif stt_out is False:
        saw_request_error = True
    def _google_alternatives(_audio, _lang):
        out = []
        try:
            raw = recognizer.recognize_google(_audio, language=_lang, show_all=True)
        except Exception:
            return out
        if isinstance(raw, dict):
            for alt in raw.get("alternative", []):
                if not isinstance(alt, dict):
                    continue
                tr = (alt.get("transcript") or alt.get("Transcript") or "").strip()
                if tr:
                    out.append(tr)
        elif isinstance(raw, str) and raw.strip():
            out.append(raw.strip())
        return out

    google_langs = ("en-US", "en-GB", "zh-CN")
    for lang in google_langs:
        for g in _google_alternatives(audio, lang):
            c = web_lookup.fix_common_stt_mishearings(g).strip()
            if c:
                candidates.append(c)
    if not candidates:
        if saw_request_error:
            gray_print("STT network/request error — check internet and microphone permissions.")
        return ""
    # Prefer clear mode commands first; among those, prefer the longest
    # (usually the most complete phrase, e.g. "avoid obstacles please").
    mode_candidates = [c for c in candidates if _looks_like_mode_phrase(c)]
    if mode_candidates:
        mode_candidates.sort(key=lambda x: len(x), reverse=True)
        return mode_candidates[0]
    candidates.sort(key=lambda x: len(x), reverse=True)
    return candidates[0]


def _vision_listen_stt_once() -> str:
    """Single robot-mic capture → STT text (optional follow-up after each vision description)."""
    try:
        dur = float((os.environ.get("KAMOUN_VISION_STT_SEC") or "1.15").strip() or "1.15")
    except ValueError:
        dur = 1.15
    dur = max(0.35, min(2.5, dur))
    try:
        ok, wav = _capture_robot_mic_wav(dur)
    except Exception:
        return ""
    if not ok or not wav:
        return ""
    try:
        import io
        import wave as wavemod

        with wavemod.open(io.BytesIO(wav), "rb") as wf:
            audio = sr.AudioData(
                wf.readframes(wf.getnframes()),
                wf.getframerate(),
                wf.getsampwidth(),
            )
        return _stt_best_effort_text(audio)
    except Exception:
        return ""


# After vision trigger, skip blocking "Let me take a look" TTS for speed (set VISION_CONFIRM_TTS=1 to keep it)
VISION_CONFIRM_TTS = (os.environ.get("VISION_CONFIRM_TTS") or "0").strip().lower() in ("1", "true", "yes", "on")

# speak_hanlder
# =================================================================
speech_loaded = False
speech_lock = threading.Lock()
speech_cancel_evt = threading.Event()
tts_file = None
# After user says stop during TTS, skip leg actions for that reply (intro wave, model JSON, etc.).
_tts_skip_pending_actions = False
_barge_stt_last = 0.0
# Global emergency stop latch: set by "stop" and checked by action execution paths.
emergency_stop_evt = threading.Event()


def _stop_music_and_pygame():
    """Stop robot_hat / pygame output and any detached aplay/mpg123 dance player."""
    dance_music.stop_dance_playback(music)


def _silence_tts_now(from_user_interrupt: bool = True):
    """Interrupt TTS: set cancel flag, clear queue, call hardware sound_stop."""
    global speech_loaded, tts_file, _tts_skip_pending_actions
    if from_user_interrupt:
        _tts_skip_pending_actions = True
    speech_cancel_evt.set()
    with speech_lock:
        speech_loaded = False
        tts_file = None
    _stop_music_and_pygame()


def _clear_dance_menu():
    global dance_menu_active, dance_menu_tracks, barge_dance_menu_pick
    dance_menu_active = False
    dance_menu_tracks = []
    barge_dance_menu_pick = None


def _global_stop_hardware():
    """Stop obstacle/follow/dance and cut TTS."""
    global actions_to_be_done, action_status
    emergency_stop_evt.set()
    # Do not mark 'skip actions' — that flag is only for barge-in during an answer TTS wait.
    _silence_tts_now(from_user_interrupt=False)
    _set_web_drive_cmd(None)
    _stop_background_behaviors()
    _clear_dance_menu()
    _stop_web_script()
    # Clear queued action-thread moves and force standby LED/state.
    with action_lock:
        actions_to_be_done = []
        action_status = "standby"


def _is_global_stop_command(text: str) -> bool:
    """Urgent stop: end follow, avoidance, dance, TTS. Tuned for real STT ('stop it', 'please stop', …)."""
    t = (text or "").strip().lower().rstrip(".!?")
    if not t:
        return False
    if t in (
        "stop",
        "halt",
        "enough",
        "quiet",
        "cancel",
        "freeze",
        "wait",
        "hold on",
        "shut up",
        "stop everything",
        "stop all",
        "stop now",
        "stop talking",
        "stop speaking",
        "stop please",
        "stop it",
        "just stop",
        "please stop",
        "ok stop",
        "okay stop",
        "end it",
        "end this",
    ):
        return True
    if t.startswith("stop the music") or t.startswith("stop all "):
        return True
    if re.search(r"\b(don'?t|do not)\s+stop\b", t):
        return False
    # Broad stop capture for noisy STT variants: "stop moving", "stop all actions", etc.
    if re.search(
        r"\bstop\b.*\b(all|everything|moving|movement|motion|actions?|talk|talking|speaking|dance|music|follow|following|avoid|avoidance|robot)\b",
        t,
    ):
        return True
    if re.search(r"^\s*(stop|enough|quiet|halt|cancel|freeze)\s+(it|that|this|now|please|them)\b", t) and len(
        t
    ) <= 32:
        return True
    if re.match(
        r"^((please|ok|just)\s+)?(can you|could you|will you|would you)( please)?\s+stop( it| that| now| please)?!?$", t
    ):
        return True
    return False


def _is_barge_stop_phrase(t: str) -> bool:
    """
    Stricter set on main loop: _is_global_stop_command.
    Barge-in runs *while the speaker is playing* — a single best Google transcript often
    comes back as unknown/false; use this looser check on any hypothesis string.
    """
    if not t or not isinstance(t, str):
        return False
    raw = t.strip()
    t = raw.lower().rstrip(".!?")
    if _is_global_stop_command(t):
        return True
    if re.search(
        r"\b(stop|stops|stopping|quiet|halt|enough|hush|shush|shut\s+up|silence|cancel|freeze|wait|hold)\b",
        t,
    ):
        return True
    for s in ("停", "别说了", "不要说了", "不要讲", "安静", "闭嘴", "停止"):
        if s in raw:
            return True
    return False


def _google_stt_alternatives_say_stop(
    r: sr.Recognizer, audio
) -> Tuple[bool, Optional[str]]:
    """If any Google hypothesis looks like "stop" / "quiet" / 停, return True (best for barge-in over TTS)."""
    for lang in ("en-US", "en-GB", "zh-CN", "en"):
        try:
            out = r.recognize_google(audio, language=lang, show_all=True)
        except sr.UnknownValueError:
            continue
        except sr.RequestError as e:
            gray_print(f"Barge-in STT (Google) error: {e}")
            break
        if not out or not isinstance(out, dict):
            continue
        for alt in out.get("alternative", []):
            if not isinstance(alt, dict):
                continue
            trans = (alt.get("transcript") or alt.get("Transcript") or "").strip()
            if trans and _is_barge_stop_phrase(trans):
                return True, trans
    return False, None


def _barge_try_parse_menu_track(
    n_tracks: int, recognize_google_transcripts: list
) -> Optional[int]:
    """
    If any transcript parses as a menu index 1..n_tracks, return it. Uses same rules as
    the main listen loop (digits, number seven, one word, etc.).
    """
    if n_tracks <= 0 or not recognize_google_transcripts:
        return None
    for trans in recognize_google_transcripts:
        if not trans or not isinstance(trans, str):
            continue
        t = trans.strip()
        t = web_lookup.fix_common_stt_mishearings(t) if t else t
        c = _parse_dance_menu_choice(t)
        if c is not None and 1 <= c <= n_tracks:
            return c
    return None


def _barge_menu_pick_from_audio(r: sr.Recognizer, audio) -> Optional[int]:
    """
    Return 1..N if the user is picking a dance track during menu TTS (barge-in path).
    Uses show_all + fallback STT so it works over speaker bleed like stop detection.
    """
    global dance_menu_tracks, dance_menu_active
    if not dance_menu_active:
        return None
    n = len(dance_menu_tracks)
    if n <= 0:
        return None
    alts: list = []
    for lang in ("en-US", "en-GB", "zh-CN", "en"):
        try:
            out = r.recognize_google(audio, language=lang, show_all=True)
        except sr.UnknownValueError:
            continue
        except sr.RequestError:
            break
        if not out or not isinstance(out, dict):
            continue
        for a in out.get("alternative", []):
            if isinstance(a, dict) and a.get("transcript"):
                alts.append((a.get("transcript") or "").strip())
    pick = _barge_try_parse_menu_track(n, alts)
    if pick is not None:
        return pick
    try:
        t2 = claude.stt(audio, language=_stt_languages_for_listen())
    except Exception:
        t2 = None
    if isinstance(t2, str) and t2:
        t2 = web_lookup.fix_common_stt_mishearings(t2)
        c = _parse_dance_menu_choice(t2)
        if c is not None and 1 <= c <= n:
            return c
    return None


def _barge_in_callback(_recognizer, audio):
    """
    While TTS plays: detect dance menu track pick (1..N) or stop/quiet. Either one cancels
    the current speech (no need to wait for the menu to finish).
    """
    global _barge_stt_last, speech_loaded, barge_dance_menu_pick
    try:
        with speech_lock:
            if not speech_loaded:
                return
    except Exception:
        return
    now = time.time()
    if now - _barge_stt_last < 0.5:
        return
    _barge_stt_last = now
    try:
        # 1) Dance menu: "7", "seven", "number five" while the track list TTS is playing
        if dance_menu_active and len(dance_menu_tracks) > 0:
            pick = _barge_menu_pick_from_audio(_recognizer, audio)
            if pick is not None:
                barge_dance_menu_pick = pick
                gray_print(
                    f"Barge-in: dance menu — track {pick} — {os.path.basename(dance_menu_tracks[pick - 1])} (cutting speech)"
                )
                _silence_tts_now(from_user_interrupt=True)
                return

        # 2) Global stop (quiet, stop, 停, …)
        said_stop, by_alt = _google_stt_alternatives_say_stop(_recognizer, audio)
        how = f"alt '{by_alt}'" if by_alt else ""
        if not said_stop:
            t2 = claude.stt(audio, language=_stt_languages_for_listen())
            if isinstance(t2, str) and t2 and _is_barge_stop_phrase(t2):
                said_stop = True
                how = f"stt '{t2}'"
            else:
                gray_print(f"Barge-in: no stop/menu (got {t2!r})")
                return
        gray_print(f"Barge-in: STOP — {how or 'google multi-hypothesis'} — cutting speech.")
        _global_stop_hardware()
    except Exception as ex:
        gray_print(f"Barge-in exception: {ex}")


def _wait_speech_with_barge_in(allow_barge: bool = True):
    """
    Block until the speak thread clears speech_loaded.
    In voice mode (TTS_BARGE_IN not off), listen in background so 'stop' cuts TTS immediately.
    """
    global speech_loaded
    with speech_lock:
        if not speech_loaded:
            return
    use_barge = allow_barge and input_mode == "voice" and (os.environ.get("TTS_BARGE_IN") or "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )
    stop_listen = None
    if use_barge:
        try:
            _bpl = float((os.environ.get("TTS_BARGE_PHRASE_SEC") or "3.5").strip() or 3.5)
            _bpl = max(0.5, min(8.0, _bpl))
        except (TypeError, ValueError):
            _bpl = 3.5
        try:
            mic = sr.Microphone(chunk_size=4096)
            stop_listen = recognizer.listen_in_background(
                mic, _barge_in_callback, phrase_time_limit=_bpl
            )
        except Exception as e:
            gray_print(f"TTS barge-in mic: {e}")
            stop_listen = None
    try:
        while True:
            with speech_lock:
                if not speech_loaded:
                    break
            time.sleep(0.03)
    finally:
        if stop_listen is not None:
            try:
                stop_listen(wait_for_stop=True)
            except Exception:
                pass


def speak_hanlder():
    global speech_loaded, tts_file
    while True:
        with speech_lock:
            _isloaded = speech_loaded
        if _isloaded:
            if speech_cancel_evt.is_set():
                with speech_lock:
                    speech_loaded = False
                    tts_file = None
                _stop_music_and_pygame()
                speech_cancel_evt.clear()
                time.sleep(0.05)
                continue
            _file = tts_file
            if not _file:
                with speech_lock:
                    speech_loaded = False
            else:
                # Play in a thread so this loop can poll cancel and call sound_stop (instant stop).
                def _play_wav():
                    try:
                        speak_block(music, _file)
                    except Exception:
                        pass

                t_play = threading.Thread(target=_play_wav, daemon=True)
                t_play.start()
                while t_play.is_alive():
                    if speech_cancel_evt.is_set():
                        _stop_music_and_pygame()
                    time.sleep(0.04)
                t_play.join(timeout=6.0)
                with speech_lock:
                    speech_loaded = False
                    tts_file = None
            speech_cancel_evt.clear()
        time.sleep(0.05)

speak_thread = threading.Thread(target=speak_hanlder)
speak_thread.daemon = True


# actions thread
# =================================================================
action_status = 'standby' # 'standby', 'think', 'actions', 'actions_done'
led_status = 'standby' # 'standby', 'think' or 'actions', 'actions_done'
last_action_status = 'standby'
last_led_status = 'standby'

LED_DOUBLE_BLINK_INTERVAL = 0.8 # seconds
LED_BLINK_INTERVAL = 0.1 # seconds

actions_to_be_done = []
action_lock = threading.Lock()

def action_handler():
    global action_status, actions_to_be_done, led_status, last_action_status, last_led_status

    action_interval = 5 # seconds
    last_action_time = time.time()
    last_led_time = time.time()

    while True:
        with action_lock:
            _state = action_status

        # led
        # ------------------------------
        led_status = _state

        if led_status != last_led_status:
            last_led_time = 0
            last_led_status = led_status

        if led_status == 'standby':
            if time.time() - last_led_time > LED_DOUBLE_BLINK_INTERVAL:
                led.off()
                led.on()
                sleep(.1)
                led.off()
                sleep(.1)
                led.on()
                sleep(.1)
                led.off()
                last_led_time = time.time()
        elif led_status == 'think':
            if time.time() - last_led_time > LED_BLINK_INTERVAL:
                led.off()
                sleep(LED_BLINK_INTERVAL)
                led.on()
                sleep(LED_BLINK_INTERVAL)
                last_led_time = time.time()
        elif led_status == 'actions':
                led.on() 

        # actions
        # ------------------------------
        if _state == 'standby':
            last_action_status = 'standby'
            if (not emergency_stop_evt.is_set()) and ENABLE_IDLE_MICRO_MOVES and time.time() - last_action_time > action_interval:
                standby_actions = ['nod', 'shake_head', 'look_up', 'look_down']
                standby_weights = [0.4, 0.2, 0.2, 0.2]
                try:
                    choice = random.choices(standby_actions, standby_weights, k=1)[0]
                    if choice in actions_dict:
                        with robot_move_lock:
                            actions_dict[choice](my_spider)
                except Exception:
                    pass
                last_action_time = time.time()
                action_interval = random.randint(5, 12)
        elif _state == 'think':
            if last_action_status != 'think':
                last_action_status = 'think'
                # TODO: think action
        elif _state == 'actions':
            last_action_status = 'actions'
            with action_lock:
                _actions = actions_to_be_done
            for _action in _actions:
                if emergency_stop_evt.is_set():
                    break
                try:
                    with robot_move_lock:
                        actions_dict[_action](my_spider)
                except Exception as e:
                    print(f'action error: {e}')
                time.sleep(0.5)

            with action_lock:
                action_status = 'actions_done'
            last_action_time = time.time()

        time.sleep(0.01)

action_thread = threading.Thread(target=action_handler)
action_thread.daemon = True


def _dance_is_running() -> bool:
    t = dance_thread
    return t is not None and t.is_alive()


def _stop_background_behaviors():
    """Stop obstacle/follow threads and the optional beat-dance thread."""
    global dance_thread, dance_stop_event
    behavior_modes.stop_all_motions()
    if dance_stop_event is not None:
        dance_stop_event.set()
    t = dance_thread
    if t is not None and t.is_alive():
        t.join(timeout=3.0)
    dance_thread = None
    dance_stop_event = None
    _stop_music_and_pygame()


def _get_vilib_bgr():
    if not (with_img and CAMERA_STARTED):
        return None
    try:
        from vilib import Vilib  # type: ignore
    except Exception:
        return None
    for name in ("img", "flask_img"):
        im = getattr(Vilib, name, None)
        if im is None:
            continue
        try:
            import numpy as np  # type: ignore

            arr = np.asarray(im)
            if arr.ndim >= 2 and int(arr.shape[0]) >= 4 and int(arr.shape[1]) >= 4:
                return arr.copy()
        except Exception:
            try:
                if hasattr(im, "shape") and len(getattr(im, "shape", ())) >= 2:
                    h, w = int(im.shape[0]), int(im.shape[1])
                    if h >= 4 and w >= 4:
                        return im.copy() if hasattr(im, "copy") else im
            except Exception:
                pass
    return None


def _sonar_for_follow():
    if sonar is None:
        return None
    try:
        d = sonar.read()
        if d is not None and d > 0:
            return float(d)
    except Exception:
        pass
    return None


def _parse_dance_menu_choice(text: str):
    """
    1-based track index from user reply while dance menu is active.
    Returns None if this does not look like a track pick.
    """
    t0 = (text or "").strip()
    t = web_lookup.fix_common_stt_mishearings(t0).strip().lower().rstrip(".!?")
    # Fullwidth / unicode digits (some STT paths return these)
    try:
        t = t.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    except Exception:
        pass
    if not t:
        return None
    # Single-word homophones (common Google STT errors)
    _one_word = {
        "tree": 3,
        "free": 3,
        "to": 2,
        "too": 2,
        "for": 4,
        "fore": 4,
        "won": 1,
        "ate": 8,
    }
    if re.fullmatch(r"[a-z]+", t) and t in _one_word:
        return _one_word[t]
    if re.fullmatch(r"\d{1,3}", t):
        return int(t)
    m = re.search(r"\b(?:number|track|option|#|play|choose|pick)\s*#?\s*(\d{1,2})\b", t)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(?:number|track|play|choose|pick)\s+(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)\b", t)
    if m:
        w2n_s = {
            "one": 1,
            "two": 2,
            "three": 3,
            "four": 4,
            "five": 5,
            "six": 6,
            "seven": 7,
            "eight": 8,
            "nine": 9,
            "ten": 10,
            "eleven": 11,
            "twelve": 12,
            "thirteen": 13,
            "fourteen": 14,
            "fifteen": 15,
            "sixteen": 16,
            "seventeen": 17,
            "eighteen": 18,
            "nineteen": 19,
            "twenty": 20,
        }
        return w2n_s.get(m.group(1))
    m = re.search(r"\bplay\s*(\d{1,2})\b", t)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\b", t)
    if m:
        return int(m.group(1))
    ordmap = (
        ("first", 1),
        ("second", 2),
        ("third", 3),
        ("fourth", 4),
        ("fifth", 5),
        ("sixth", 6),
        ("seventh", 7),
        ("eighth", 8),
        ("ninth", 9),
        ("tenth", 10),
    )
    for w, n in ordmap:
        if re.search(rf"\b{re.escape(w)}\b", t):
            return n
    w2n = {
        "one": 1,
        "two": 2,
        "three": 3,
        "four": 4,
        "five": 5,
        "six": 6,
        "seven": 7,
        "eight": 8,
        "nine": 9,
        "ten": 10,
        "eleven": 11,
        "twelve": 12,
        "thirteen": 13,
        "fourteen": 14,
        "fifteen": 15,
        "sixteen": 16,
        "seventeen": 17,
        "eighteen": 18,
        "nineteen": 19,
        "twenty": 20,
    }
    for word in sorted(w2n.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(word)}\b", t):
            return w2n[word]
    # Last resort: a single 1–2 digit number anywhere ("pick 7", "dance 5", "the 3")
    nums = [int(x) for x in re.findall(r"\b(\d{1,2})\b", t)]
    if len(nums) == 1 and 1 <= nums[0] <= 50:
        return nums[0]
    # STT often returns "3" with junk: "3.", "that's 3", "option 3 please"
    t2 = re.sub(r"^(um|uh|er|ah)[,.\s]+", "", t, flags=re.I)
    m = re.search(r"(\d{1,2})(?:\s*(?:please|thanks|ok|now))?\s*$", t2)
    if m and 1 <= int(m.group(1)) <= 50:
        if len(re.findall(r"\b\d{1,2}\b", t2)) == 1:
            return int(m.group(1))
    return None


def _tts_wait_blocking(text: str) -> bool:
    """
    Generate TTS and block until the speak thread finishes or barge-in cuts it.
    If the dance menu is active and the user barge-said a track number, start that dance
    as soon as speech stops (no need to wait for the full list to be read out).
    """
    global speech_loaded, tts_file, barge_dance_menu_pick
    if not (text or "").strip():
        return False
    if not dance_menu_active:
        barge_dance_menu_pick = None
    try:
        os.makedirs("./tts", exist_ok=True)
    except OSError:
        pass
    st = time.time()
    _time = time.strftime("%y-%m-%d_%H-%M-%S", time.localtime())
    _raw = f"./tts/{_time}_raw.wav"
    ok = claude.text_to_speech(text.strip(), _raw, TTS_VOICE, response_format="wav")
    if ok:
        out = f"./tts/{_time}_{VOLUME_DB}dB.wav"
        ok = sox_volume(_raw, out, VOLUME_DB)
        if ok:
            tts_file = out
    if not ok:
        return False
    gray_print(f"tts (menu) takes: {time.time() - st:.3f} s")
    global _tts_skip_pending_actions
    _tts_skip_pending_actions = False
    with speech_lock:
        speech_loaded = True
    _wait_speech_with_barge_in()
    if barge_dance_menu_pick is not None and dance_menu_active and dance_menu_tracks:
        c = barge_dance_menu_pick
        barge_dance_menu_pick = None
        n = len(dance_menu_tracks)
        if 1 <= c <= n:
            path = dance_menu_tracks[c - 1]
            _clear_dance_menu()
            _start_dance_music_thread(path)
            gray_print(
                f"Dance: track {c} — {os.path.basename(path)} (barge while menu) — say 'stop' to end."
            )
    return True


def _refresh_dance_menu_paths():
    """Sorted playable paths, capped; updates globals."""
    global dance_menu_tracks, dance_menu_active
    raw = dance_music.collect_dance_tracks(current_path)
    paths = dance_music.filter_playable_dance_tracks(raw)
    paths = sorted(paths, key=lambda p: os.path.basename(p).lower())
    dance_menu_tracks = paths[:DANCE_MENU_MAX_TRACKS]
    dance_menu_active = len(dance_menu_tracks) > 0
    return dance_menu_tracks


def _offer_dance_music_menu() -> bool:
    """
    Speak a numbered list of dance tracks; user then says a number to beat-sync dance.
    Returns True (handled).
    """
    global dance_menu_active, dance_menu_tracks, barge_dance_menu_pick
    _stop_background_behaviors()
    paths = _refresh_dance_menu_paths()
    if not paths:
        dance_menu_active = False
        dance_menu_tracks = []
        barge_dance_menu_pick = None
        msg = (
            "I do not have any dance music files yet. Add dot w a v, m p three, or o g g files "
            "to the Music folder, or Picrawler examples musics, then ask me to dance again."
        )
        gray_print("Dance: add .wav/.mp3/.ogg under Music/ or set DANCE_MUSIC_DIR")
        _tts_wait_blocking(msg)
        return True

    dance_menu_active = True
    barge_dance_menu_pick = None
    n = len(paths)
    lines = []
    for i, p in enumerate(paths, start=1):
        bpm = dance_music.bpm_from_filename(os.path.basename(p))
        lines.append(f"  {i}. {os.path.basename(p)}  (~{bpm} BPM)")
    gray_print("Dance tracks (say a number):")
    gray_print("\n".join(lines))

    # Short TTS: only index + short title (faster, less to generate). No BPM in speech.
    def _short_title(path: str) -> str:
        name = os.path.splitext(os.path.basename(path))[0]
        name = re.sub(r"[-_]+", " ", name).strip()
        if len(name) > 40:
            name = name[:38] + "…"
        return name

    k = min(n, DANCE_MENU_TTS_MAX)
    items = [f"{i} {_short_title(p)}" for i, p in enumerate(paths[:k], start=1)]
    tts_line = ", ".join(items)
    if n > k:
        tts_line += f". {n} tracks total. Say a number 1 to {n}."
    else:
        tts_line += f". Say 1 to {n} to dance."
    _tts_wait_blocking(tts_line)
    return True


def _dance_worker(stop_evt: threading.Event, track_path: Optional[str] = None):
    playback_started = False
    try:
        if track_path and os.path.isfile(track_path) and dance_music.is_playable_dance_file(track_path):
            paths = [track_path]
        else:
            paths = dance_music.filter_playable_dance_tracks(
                dance_music.collect_dance_tracks(current_path)
            )
        if not paths:
            gray_print("Dance: add .wav/.mp3/.ogg under Music/ or set DANCE_MUSIC_DIR")
            return
        if (
            track_path
            and len(paths) == 1
            and os.path.abspath(paths[0]) == os.path.abspath(track_path)
        ):
            p = paths[0]
        else:
            p = random.choice(paths)
        bpm = dance_music.resolve_track_bpm(p, os.path.basename(p))
        dur = dance_music.get_track_duration_sec(p)
        try:
            vol = int((os.environ.get("DANCE_VOLUME") or "90").strip() or 90)
            vol = max(0, min(100, vol))
        except ValueError:
            vol = 90
        if not dance_music.start_dance_playback(music, p, vol):
            gray_print("Dance: could not start playback")
            return
        playback_started = True
        gray_print(f"Dance: beat-synced moves — {os.path.basename(p)} (BPM ~{bpm})")
        t0 = time.perf_counter()
        dance_music.run_beat_synced_dance(
            my_spider,
            actions_dict,
            robot_move_lock,
            bpm,
            dur,
            music_start_time=t0,
            stop_event=stop_evt,
        )
    except Exception as e:
        print(f"Dance: {e}")
    finally:
        if playback_started:
            _stop_music_and_pygame()


def _start_dance_music_thread(track_path: Optional[str] = None, *, initial_stop: bool = True):
    global dance_thread, dance_stop_event
    if initial_stop:
        _stop_background_behaviors()
    dse = threading.Event()
    dance_stop_event = dse
    th = threading.Thread(
        target=_dance_worker,
        args=(dse, track_path),
        name="dance-music",
        daemon=True,
    )
    dance_thread = th
    th.start()


# Must run before dance menu handling so "stop music" works while a track pick is expected.
_BACKGROUND_STOP_PHRASES = (
    "stop avoidance",
    "stop avoid",
    "stop obstacle avoid",
    "stop obstacle avoidance",
    "stop follow",
    "stop following",
    "stop follow me",
    "stop the dance",
    "stop dance",
    "stop music",
    "stop background",
)

def _wants_follow_command(t: str) -> bool:
    """
    Camera follow intent — `t` should already be `_normalize_mode_command_text` output.
    Matches "follow me", "follow meee", "please follow me", STT "followmee" / "full of me" homophones.
    """
    t = (t or "").strip().lower()
    if not t:
        return False
    literals = (
        "follow me",
        "start follow",
        "follow mode",
        "camera follow",
        "motion follow",
        "come with me",
        "track me",
        "walk behind me",
        "stay with me",
        "follow my movement",
        "follow me with the camera",
        "come follow me",
        "start following me",
    )
    if any(p in t for p in literals):
        return True
    if re.search(r"\b(please\s+)?(can you|could you|will you|would you)\s+follow\s+me\w*\b", t, re.I):
        return True
    if re.search(r"\bfollow\s+me+\b", t, re.I):
        return True
    t_compact = re.sub(r"[\s'`,.!]", "", t, count=0)
    if "followmee" in t_compact or "followme" in t_compact:  # STT: one word, no space
        return True
    if re.search(r"\bfollowmee+\b", t, re.I):
        return True
    if re.search(r"\bf[ie]ll?ow\s+me\b", t, re.I):
        return True
    if re.search(r"\bfollow\s+m[yi]\b", t, re.I):
        return True
    if re.search(r"\bfi+o+l+l+o+w+\s*me\b", t, re.I):
        return True
    if re.search(r"\b(come|walk|stay)\s+with\s+me\b", t, re.I):
        return True
    if re.search(r"\bface\s+me\b", t, re.I):
        return True
    if re.search(r"\btrack\s+me\b", t, re.I):
        return True
    if re.search(r"\bcamera\s*follow\b", t, re.I):
        return True
    if re.search(r"\bstart\s+(the\s+)?(camera\s+)?(following|track)\b", t, re.I):
        return True
    if re.search(r"\bfull\s+of\s+me\b", t, re.I):  # common STT mishear of "follow me"
        return True
    if re.search(r"\bfollow\s+us\b", t, re.I):
        return True
    return False


def _start_camera_follow() -> bool:
    """Start camera follow; returns True if the thread was started. Stops other background motion."""
    if not with_img:
        return False
    if not CAMERA_STARTED and not _ensure_camera_started():
        return False
    _stop_background_behaviors()
    # Let the camera thread publish at least one valid frame (follow loop needs real pixels)
    t0 = time.time()
    while time.time() - t0 < 2.5 and _get_vilib_bgr() is None:
        time.sleep(0.05)
    if _get_vilib_bgr() is None:
        return False
    return bool(
        behavior_modes.start_follow(
        my_spider,
        robot_move_lock,
        _get_vilib_bgr,
        _sonar_for_follow,
        )
    )


def _try_mode_commands(text: str) -> bool:
    """
    Spoken/typed phrases that control behavior (no API). Returns True if handled.
    """
    t = _normalize_mode_command_text(text or "")
    if not t:
        return False

    if any(p in t for p in _BACKGROUND_STOP_PHRASES):
        _stop_background_behaviors()
        _clear_dance_menu()
        gray_print("Background behaviors stopped.")
        return True

    if dance_menu_active:
        n = len(dance_menu_tracks)
        if n <= 0:
            _clear_dance_menu()
            return False
        if _wants_avoidance_command(t):
            if sonar is None:
                gray_print("Avoidance needs the ultrasonic module (not found).")
                return True
            _clear_dance_menu()
            _silence_tts_now(from_user_interrupt=False)
            _stop_background_behaviors()
            ok = behavior_modes.start_avoidance(my_spider, sonar, robot_move_lock)
            if ok:
                if not AVOID_MODE_QUIET:
                    gray_print("Obstacle avoidance on (ultrasonic) — say 'stop' to end.")
            else:
                gray_print("Could not start obstacle avoidance.")
            return True
        if _wants_follow_command(t):
            if not with_img:
                gray_print("Follow needs camera; run without --no-img.")
                return True
            _clear_dance_menu()
            _silence_tts_now(from_user_interrupt=False)
            if _start_camera_follow():
                gray_print("Camera follow on (say 'stop' to end).")
            else:
                gray_print("Could not start follow (camera unavailable).")
            return True
        choice = _parse_dance_menu_choice(t)
        if choice is not None:
            if 1 <= choice <= n:
                path = dance_menu_tracks[choice - 1]
                _clear_dance_menu()
                _start_dance_music_thread(path)
                gray_print(f"Dance: track {choice} — {os.path.basename(path)} (say 'stop' to end).")
                return True
            msg = f"Say a number between 1 and {n}."
            gray_print(msg)
            _tts_wait_blocking(msg)
            return True
        if t in (
            "dance",
            "dance please",
            "again",
            "play again",
            "list again",
        ) or any(
            p in t
            for p in (
                "read the list",
                "read that again",
                "list the music",
                "list dance",
                "show the list",
                "what are the",
                "repeat the",
            )
        ):
            return _offer_dance_music_menu()
        # Heard something after the menu, but it did not look like 1..N: do not send to the LLM
        # (that felt like "nothing happened"). Stay in the menu; user can say the number again.
        gray_print(f"Dance menu: need a number 1 to {n} (got {t!r} — e.g. say 3, or three).")
        return True

    if _wants_avoidance_command(t):
        if sonar is None:
            gray_print("Avoidance needs the ultrasonic module (not found).")
            return True
        _silence_tts_now(from_user_interrupt=False)
        _stop_background_behaviors()
        ok = behavior_modes.start_avoidance(my_spider, sonar, robot_move_lock)
        if ok:
            if not AVOID_MODE_QUIET:
                gray_print("Obstacle avoidance on (ultrasonic) — say 'stop' to end.")
        else:
            gray_print("Could not start obstacle avoidance.")
        return True

    if _wants_follow_command(t):
        if not with_img:
            gray_print("Follow needs camera; run without --no-img.")
            return True
        _silence_tts_now(from_user_interrupt=False)
        if _start_camera_follow():
            gray_print("Camera follow on (say 'stop' to end).")
        else:
            gray_print("Could not start follow (camera unavailable).")
        return True

    if any(
        p in t
        for p in (
            "military salute",
            "give a salute",
            "give me a salute",
            "can you salute",
            "please salute",
            "do a salute",
        )
    ) or re.search(r"\bsalute\b", t):
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "salute"}], my_spider)
        except Exception as e:
            gray_print(f"Salute: {e}")
        gray_print("Salute done.")
        return True

    if any(
        p in t
        for p in (
            "take a bow",
            "take bow",
            "do a bow",
            "give a bow",
            "bow to",
            "bow for",
            "can you bow",
            "please bow",
        )
    ):
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "bow"}], my_spider)
        except Exception as e:
            gray_print(f"Bow: {e}")
        gray_print("Bow done.")
        return True

    if "curtsy" in t or "curtsey" in t:
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "curtsy"}], my_spider)
        except Exception as e:
            gray_print(f"Curtsy: {e}")
        gray_print("Curtsy done.")
        return True

    if any(
        p in t
        for p in (
            "celebrate",
            "victory pose",
            "victory dance",
            "hurray",
            "hooray",
            "we won",
            "cheer for",
            "do a cheer",
        )
    ) or re.search(r"\bdo a (little )?cheer\b", t):
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "celebrate"}], my_spider)
        except Exception as e:
            gray_print(f"Celebrate: {e}")
        gray_print("Celebrate done.")
        return True

    if any(
        p in t
        for p in (
            "double wave",
            "wave both",
            "wave with both",
            "wave twice",
        )
    ):
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "double_wave"}], my_spider)
        except Exception as e:
            gray_print(f"Double wave: {e}")
        gray_print("Double wave done.")
        return True

    if any(
        p in t
        for p in (
            "wave right",
            "wave with your right",
            "wave other hand",
            "other hand wave",
        )
    ):
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "wave_right"}], my_spider)
        except Exception as e:
            gray_print(f"Wave right: {e}")
        gray_print("Wave (right) done.")
        return True

    if any(p in t for p in ("peekaboo", "peek-a-boo", "peek a boo")):
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "peekaboo"}], my_spider)
        except Exception as e:
            gray_print(f"Peekaboo: {e}")
        gray_print("Peekaboo done.")
        return True

    if any(p in t for p in ("applause", "clap for", "clap your", "give a clap")) or re.search(
        r"\bclap\b", t
    ):
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "applause"}], my_spider)
        except Exception as e:
            gray_print(f"Applause: {e}")
        gray_print("Applause done.")
        return True

    if any(p in t for p in ("stretch", "reach up", "big stretch", "yawn stretch")):
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "stretch"}], my_spider)
        except Exception as e:
            gray_print(f"Stretch: {e}")
        gray_print("Stretch done.")
        return True

    if any(p in t for p in ("side step", "sidestep", "shuffle side", "step to the side")):
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "side_step"}], my_spider)
        except Exception as e:
            gray_print(f"Side step: {e}")
        gray_print("Side step done.")
        return True

    if any(p in t for p in ("beckon", "come here", "come closer", "wave me over")) and "avoid" not in t:
        _stop_background_behaviors()
        try:
            dispatch_actions([{"action": "beckon"}], my_spider)
        except Exception as e:
            gray_print(f"Beckon: {e}")
        gray_print("Beckon done.")
        return True

    # "Random/shuffle" used to start music immediately without the pick-a-number menu — users expect the menu first.
    if any(
        p in t
        for p in (
            "random dance",
            "shuffle dance",
            "surprise dance",
            "pick any dance",
            "any dance song",
        )
    ):
        if (os.environ.get("DANCE_ALLOW_RANDOM_WITHOUT_MENU") or "").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        ):
            _stop_background_behaviors()
            _clear_dance_menu()
            _start_dance_music_thread(None)
            gray_print(
                "Dance: random track (no menu) — say 'stop' to end. "
                "Omit DANCE_ALLOW_RANDOM_WITHOUT_MENU to always show the track list first."
            )
            return True
        return _offer_dance_music_menu()

    dance_menu_phrases = (
        "dance to music",
        "dance with music",
        "dance to a song",
        "dance to the beat",
        "beat dance",
        "let's dance",
        "lets dance",
        "let us dance",  # STT often uses words instead of a contraction
        "i want to dance",
        "dance for me",
        "can you dance",
        "do a dance",
        "play music and dance",
        "list dance music",
        "dance tracks",
        "what dance music",
        "show dance music",
        "music to dance",
        "wanna dance",
        "we should dance",
        "we can dance",
        "time to dance",
        "less dance",
        "les dance",
    )
    if any(p in t for p in dance_menu_phrases):
        _offer_dance_music_menu()
        return True
    if re.search(
        r"\b(?:let\s*'?\s*s|lets?|less|les|let us|wanna|we should|we can|time to|going to|gonna)\b.{0,32}\bdance\b",
        t,
    ) or re.search(
        r"^[\s.,!]*\b(dance|dancing)\b[\s.,!]*$",
        t,
    ):
        _offer_dance_music_menu()
        return True
    if t in ("dance", "dance please", "please dance") or re.search(
        r"\b(?:please\s+)?(?:can you|could you|will you|would you|hey)\s+dance\b", t
    ) or re.search(r"\bdance\s+(?:please|now|for me|with me|baby)\b", t):
        _offer_dance_music_menu()
        return True

    return False


# main
# =================================================================
def dispatch_actions(actions, spider):
    if emergency_stop_evt.is_set():
        return
    for act in actions:
        if emergency_stop_evt.is_set():
            break
        with robot_move_lock:
            try:
                action_name = act.get('action')
                params = {k: v for k, v in act.items() if k != 'action'}
                # Smart handling for step-based actions
                step_actions = {'move', 'turn_left', 'turn_right', 'back'}
                if action_name in step_actions:
                    steps = params.get('steps', 1)
                    # Accept synonyms for steps
                    if isinstance(steps, str):
                        steps_lower = steps.lower()
                        if steps_lower.isdigit():
                            params['steps'] = int(steps_lower)
                        elif steps_lower in ['forward', 'forwards']:
                            params['steps'] = 1
                        elif steps_lower in ['back', 'backward', 'backwards', 'reverse']:
                            # dispatcher will call 'back' action explicitly when requested
                            params['steps'] = 1
                        elif steps_lower in [
                            "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"
                        ]:
                            word2num = {
                                "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10
                            }
                            params["steps"] = word2num.get(steps_lower, 1)
                        else:
                            print(f"Unrecognized steps value: {steps}, defaulting to 1")
                            params['steps'] = 1
                    elif isinstance(steps, int):
                        params['steps'] = steps
                    else:
                        print(f"Invalid steps value: {steps}, defaulting to 1")
                        params['steps'] = 1
                if action_name in actions_dict:
                    actions_dict[action_name](spider, **params)
                else:
                    print(f"Unknown action: {action_name}")
            except Exception as e:
                print(f"Error executing action {act}: {e}")


web_ctrl_server = None
web_ctrl_thread = None
web_mode_thread = None
web_mode_stop_evt = threading.Event()
web_mode_name = None
web_drive_thread = None
web_drive_stop_evt = threading.Event()
web_drive_lock = threading.Lock()
web_drive_cmd = None
web_ptt_active_evt = threading.Event()
# Monotonic time of last web PTT on or last /api/ptt_audio chunk (for stale release).
web_ptt_last_activity = 0.0
web_ai_lock = threading.RLock()
web_chat_history = []
web_audio_play_lock = threading.RLock()
local_mic_disabled_evt = threading.Event()

# Web video recording: red dot + MP4 finalize (see /api/rec_status). Started from Photos & videos, not scripts.
web_rec_lock = threading.Lock()
web_recording_active = False
web_recording_event_id = 0
web_last_recording_message = ""
web_video_rec_thread: Optional[threading.Thread] = None
web_video_rec_stop_evt: Optional[threading.Event] = None


def _robot_tts_short(message: str) -> None:
    """Best-effort on-robot speech for short status (no network TTS)."""
    if not isinstance(message, str) or not message.strip():
        return
    try:
        from robot_hat import TTS

        TTS().say(message.strip()[:160])
    except Exception:
        pass


def _ffmpeg_avi_to_mp4(avi_path: str, mp4_path: str) -> Tuple[bool, str]:
    """Transcode Vilib-style AVI to H.264 MP4. Retries with -an if no audio stream."""
    ff = shutil.which("ffmpeg")
    if not ff:
        return False, "ffmpeg not found"
    preset = (os.environ.get("KAMOUN_REC_MP4_PRESET") or "fast").strip() or "fast"
    crf = (os.environ.get("KAMOUN_REC_MP4_CRF") or "23").strip() or "23"
    vcodec = (os.environ.get("KAMOUN_REC_MP4_VCODEC") or "libx264").strip() or "libx264"

    def run(args: List[str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )

    base_cmd = [
        ff,
        "-y",
        "-i",
        avi_path,
        "-c:v",
        vcodec,
        "-pix_fmt",
        "yuv420p",
        "-crf",
        crf,
        "-preset",
        preset,
    ]
    if vcodec == "libx264":
        base_cmd.extend(["-profile:v", "high", "-level", "4.0"])
    r = run(base_cmd + ["-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", mp4_path])
    if r.returncode == 0:
        return True, ""
    r2 = run(base_cmd + ["-an", "-movflags", "+faststart", mp4_path])
    if r2.returncode == 0:
        return True, ""
    tail = (r.stderr or r.stdout or "")[-280:]
    return False, tail or "ffmpeg failed"


def _finalize_web_recording_to_mp4(video_dir: str, base_name: str) -> str:
    """After Vilib.rec_video_stop: produce MP4 when possible; return one-line status for web/TTS."""
    base = (base_name or "").strip()
    if not base:
        return "Recording stopped."
    folder = os.path.abspath(video_dir or "./Videos")
    avi_path = os.path.join(folder, base + ".avi")
    mp4_path = os.path.join(folder, base + ".mp4")
    if not os.path.isfile(avi_path):
        return f"Recording stopped. No AVI at {base}.avi (check ./Videos)."
    ok, err = _ffmpeg_avi_to_mp4(avi_path, mp4_path)
    keep_avi = (os.environ.get("KAMOUN_REC_KEEP_AVI") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    if ok and os.path.isfile(mp4_path):
        if not keep_avi:
            try:
                os.remove(avi_path)
            except OSError:
                pass
        extra = " (AVI kept.)" if keep_avi else ""
        return f"Recording stopped. Saved MP4: {base}.mp4{extra}"
    if os.path.isfile(avi_path):
        return (
            f"Recording stopped. AVI kept as {base}.avi (MP4 failed: install ffmpeg or check codecs). "
            f"{err[:120]}"
        )
    return "Recording stopped."


def _web_video_record_worker() -> None:
    """Background: Vilib AVI record until ``web_video_rec_stop_evt``; then MP4 finalize + status."""
    global web_recording_active, web_recording_event_id, web_last_recording_message
    global web_video_rec_thread
    stop_ev = web_video_rec_stop_evt
    if stop_ev is None or not (with_img and CAMERA_STARTED):
        with web_rec_lock:
            web_recording_active = False
            web_video_rec_thread = None
        return
    _, vdir = _web_media_dirs()
    try:
        os.makedirs(vdir, exist_ok=True)
    except OSError:
        pass
    vdir_sep = vdir.rstrip(os.sep) + os.sep
    vname = time.strftime("%Y-%m-%d-%H.%M.%S", time.localtime())
    msg = "Recording stopped."
    with web_rec_lock:
        web_recording_active = True
    try:
        Vilib.rec_video_set["path"] = vdir_sep
        Vilib.rec_video_set["name"] = vname
        Vilib.rec_video_run()
        Vilib.rec_video_start()
        while not stop_ev.is_set():
            time.sleep(0.2)
    except Exception as ex:
        gray_print(f"web video record: {ex}")
    finally:
        try:
            Vilib.rec_video_stop()
        except Exception:
            pass
        msg = _finalize_web_recording_to_mp4(vdir_sep, vname)
        with web_rec_lock:
            web_recording_active = False
            web_recording_event_id += 1
            web_last_recording_message = msg
            web_video_rec_thread = None
        gray_print(msg)
        if (os.environ.get("KAMOUN_REC_STOP_TTS") or "1").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        ):
            _robot_tts_short(msg.replace("Recording stopped. ", "Stopped. ")[:140])


def _stop_web_video_recording(join_timeout: float = 22.0) -> None:
    """Signal the media-record thread to stop and wait (MP4 finalize runs in the thread)."""
    ev = web_video_rec_stop_evt
    t = web_video_rec_thread
    if ev is not None:
        try:
            ev.set()
        except Exception:
            pass
    if t is not None and t.is_alive():
        try:
            t.join(timeout=join_timeout)
        except Exception:
            pass


def _web_video_record_start() -> Tuple[bool, str]:
    """Start Vilib recording to ``Videos/`` without using the script runner."""
    global web_video_rec_thread, web_video_rec_stop_evt
    if not with_img:
        return False, "camera disabled (--no-img)"
    if not _ensure_camera_started():
        return False, "camera not ready"
    with web_rec_lock:
        if web_recording_active:
            return False, "already recording"
        if web_video_rec_thread is not None and web_video_rec_thread.is_alive():
            return False, "recording busy"
    web_video_rec_stop_evt = threading.Event()
    t = threading.Thread(target=_web_video_record_worker, daemon=True, name="kamoun_web_video_rec")
    web_video_rec_thread = t
    t.start()
    return True, "recording started — use Stop video when done"


def _web_video_record_stop() -> Tuple[bool, str]:
    """Stop recording and wait for finalize (message in status / TTS)."""
    _stop_web_video_recording()
    try:
        if with_img and CAMERA_STARTED:
            Vilib.rec_video_stop()
    except Exception:
        pass
    return True, "stop requested — wait for finalize message"


# Web script chips: order is camera / vision first, then motion demos, then behavior scripts.
WEB_SCRIPT_FILES = (
    "color_names",
    "vision_see_tell",
    "twist",
    "move",
    "do_single_leg",
    "bull_fight",
    "treasure_hunt",
    "emotional_robot",
    "avoid",
)

# Human-readable button labels (command stays ``run_script:<key>``).
WEB_SCRIPT_LABELS = {
    "color_names": "Color names",
    "vision_see_tell": "Vision & tell",
    "twist": "Twist",
    "move": "Move pattern",
    "do_single_leg": "Single leg",
    "bull_fight": "Bull fight",
    "treasure_hunt": "Treasure hunt",
    "emotional_robot": "Emotional robot",
    "avoid": "Avoid obstacles",
}


def _stop_web_script() -> None:
    global web_mode_thread, web_mode_name
    web_mode_stop_evt.set()
    t = web_mode_thread
    if t is not None and t.is_alive():
        try:
            t.join(timeout=2.5)
        except Exception:
            pass
    web_mode_thread = None
    web_mode_name = None
    _stop_web_video_recording()
    try:
        if with_img and CAMERA_STARTED:
            Vilib.rec_video_stop()
    except Exception:
        pass
    try:
        import vision_see_tell as _vst_off

        _vst_off.uninstall_vision_object_overlay()
    except Exception:
        pass
    try:
        import color_name_live as _color_live

        _color_live.uninstall_color_name_overlay()
        _color_live.safe_color_close()
    except Exception:
        pass


def _start_web_script(script_key: str) -> Tuple[bool, str]:
    global web_mode_thread, web_mode_name
    key = (script_key or "").strip().lower()
    if key not in WEB_SCRIPT_FILES:
        return False, f"unknown script: {script_key}"
    if key in (
        "treasure_hunt",
        "emotional_robot",
        "bull_fight",
        "color_names",
        "vision_see_tell",
    ) and not with_img:
        return False, f"{key} needs camera mode enabled"
    if key == "avoid" and sonar is None:
        return False, "avoid needs ultrasonic sonar"
    _stop_web_script()
    web_mode_stop_evt.clear()

    def _runner():
        try:
            if key == "twist":
                while not web_mode_stop_evt.is_set():
                    dispatch_actions([{"action": "dance"}], my_spider)
                    time.sleep(0.06)
            elif key == "move":
                seq = ("move", "back", "turn_left", "turn_right")
                i = 0
                while not web_mode_stop_evt.is_set():
                    dispatch_actions([{"action": seq[i], "steps": 1}], my_spider)
                    i = (i + 1) % len(seq)
                    time.sleep(0.12)
            elif key == "avoid":
                if sonar is not None:
                    behavior_modes.start_avoidance(my_spider, sonar, robot_move_lock)
                    while not web_mode_stop_evt.is_set():
                        time.sleep(0.15)
            elif key in ("treasure_hunt", "emotional_robot"):
                if with_img:
                    _start_camera_follow()
                    while not web_mode_stop_evt.is_set():
                        time.sleep(0.15)
            elif key == "bull_fight":
                if with_img:
                    _start_camera_follow()
                    while not web_mode_stop_evt.is_set():
                        dispatch_actions([{"action": "turn_left", "steps": 1}], my_spider)
                        time.sleep(0.22)
            elif key == "do_single_leg":
                while not web_mode_stop_evt.is_set():
                    dispatch_actions([{"action": "look_up"}], my_spider)
                    dispatch_actions([{"action": "look_down"}], my_spider)
                    time.sleep(0.16)
            elif key == "color_names":
                # Live MJPEG: color boxes + on-screen name (see ``color_name_live.py``). No robot motion.
                if with_img and _ensure_camera_started():
                    import color_name_live as _cl

                    _cl.install_color_name_overlay()
                    colors = _cl.COLOR_LIST
                    ci = 0
                    _cl.apply_color(colors[ci])
                    cycle_s = float((os.environ.get("KAMOUN_COLOR_NAMES_CYCLE_SEC") or "5").strip() or "5")
                    cycle_s = max(2.0, min(30.0, cycle_s))
                    last = time.monotonic()
                    while not web_mode_stop_evt.is_set():
                        time.sleep(0.2)
                        if time.monotonic() - last >= cycle_s:
                            ci = (ci + 1) % len(colors)
                            _cl.apply_color(colors[ci])
                            last = time.monotonic()
            elif key == "vision_see_tell":
                if with_img and _ensure_camera_started():
                    import vision_see_tell as _vst

                    def _vision_speak(text: str) -> bool:
                        try:
                            if _speak_text_blocking(str(text), allow_barge=True):
                                return True
                        except Exception as ex:
                            gray_print(f"vision TTS (primary): {ex}")
                        try:
                            from robot_hat import TTS

                            TTS().say(str(text)[:900])
                            return True
                        except Exception as ex2:
                            gray_print(f"vision TTS (fallback): {ex2}")
                        return False

                    _listen = None
                    if (os.environ.get("KAMOUN_VISION_STT_AFTER_EACH") or "").strip().lower() in (
                        "1",
                        "true",
                        "yes",
                        "on",
                    ):
                        _listen = _vision_listen_stt_once
                    _vst.run_web_mode(
                        web_mode_stop_evt,
                        claude,
                        _vision_speak,
                        listen_fn=_listen,
                        api_lock=web_ai_lock,
                    )
        finally:
            _stop_background_behaviors()

    try:
        web_mode_name = key
        web_mode_thread = threading.Thread(target=_runner, daemon=True)
        web_mode_thread.start()
        return True, f"started {key}"
    except Exception as e:
        web_mode_thread = None
        web_mode_name = None
        return False, f"could not run {key}: {e}"


def _split_text_for_tts_chunks(text: str, max_chars: int = 2600) -> List[str]:
    """Break long replies into chunks so edge-tts stays reliable; prefer sentence boundaries."""
    t = (text or "").strip()
    if not t:
        return []
    if len(t) <= max_chars:
        return [t]
    out: List[str] = []
    rest = t
    while rest:
        if len(rest) <= max_chars:
            out.append(rest)
            break
        window = rest[:max_chars]
        br = max(window.rfind(". "), window.rfind("? "), window.rfind("! "))
        if br < max_chars // 3:
            br = window.rfind("\n")
        if br < max_chars // 3:
            br = window.rfind(" ")
        if br < max_chars // 4:
            br = max_chars - 1
        chunk = rest[: br + 1].strip()
        if not chunk:
            chunk = rest[:max_chars].strip()
        out.append(chunk)
        rest = rest[len(chunk) :].strip()
    return [c for c in out if c]


def _speak_text_blocking(text: str, allow_barge: bool = True) -> bool:
    """TTS helper shared by voice loop and web endpoints. Long text is spoken in sequential chunks."""
    global speech_loaded, tts_file, _tts_skip_pending_actions
    if not isinstance(text, str) or not text.strip():
        return False
    chunks = _split_text_for_tts_chunks(text.strip())
    if not chunks:
        return False
    any_ok = False
    for i, piece in enumerate(chunks):
        _time = time.strftime("%y-%m-%d_%H-%M-%S", time.localtime())
        if i:
            _time = f"{_time}_{i}"
        _raw = f"./tts/{_time}_raw.wav"
        ok = claude.text_to_speech(piece, _raw, TTS_VOICE, response_format="wav")
        if not ok:
            return any_ok
        tts_out = f"./tts/{_time}_{VOLUME_DB}dB.wav"
        ok = sox_volume(_raw, tts_out, VOLUME_DB)
        if not ok:
            return any_ok
        _tts_skip_pending_actions = False
        with speech_lock:
            tts_file = tts_out
            speech_loaded = True
        _wait_speech_with_barge_in(allow_barge=allow_barge)
        any_ok = True
    return any_ok


def _run_text_command(text: str, source: str = "web", mode_commands: bool = True) -> Tuple[bool, str]:
    """Handle text from web (typed or browser mic). If ``mode_commands`` is False, skip voice/dance mode
    parsing so the Message & AI box always talks to the model (dance menu / follow / etc. stay voice-only)."""
    t = web_lookup.fix_common_stt_mishearings((text or "").strip())
    if not t:
        return False, "empty text"
    if _is_global_stop_command(t):
        _global_stop_hardware()
        return True, "stopped"
    emergency_stop_evt.clear()
    if mode_commands and _try_mode_commands(t):
        return True, "mode command handled"
    msg_for_model = web_lookup.augment_user_message_with_web(t)
    math_help = _is_math_help_request(t)
    wants_vision = _is_vision_request(t) or math_help
    if wants_vision and not CAMERA_STARTED:
        _ensure_camera_started()
    use_vision = (with_img or CAMERA_STARTED) and wants_vision

    if use_vision:
        if VISION_CONFIRM_TTS:
            try:
                _speak_text_blocking("Let me take a look.", allow_barge=False)
            except Exception:
                pass
        try:
            dispatch_actions([{"action": "look_up"}], my_spider)
        except Exception:
            pass
        img_path = "./img_input.jpg"
        cap_ok = _capture_image(img_path)
        with web_ai_lock:
            if cap_ok:
                _prompt = msg_for_model
                if math_help:
                    _prompt = (
                        msg_for_model
                        + "\n\nINSTRUCTION: If the image contains a sheet of paper, worksheet, chalkboard, screen, or handwritten/printed math, "
                        "carefully read the problem(s), transcribe them if needed, and solve step-by-step. "
                        "Show brief reasoning and final answer(s). If multiple questions are visible, answer each succinctly. "
                        "If nothing math-related is visible, say so briefly."
                    )
                response = claude.dialogue_with_img(_prompt, img_path, history=web_chat_history)
            else:
                response = claude.dialogue(msg_for_model, history=web_chat_history)
            answer = (response.get("answer") or "").strip()
            actions = response.get("actions") or []
            web_chat_history.append({"role": "user", "content": msg_for_model})
            web_chat_history.append({"role": "assistant", "content": answer})
    else:
        with web_ai_lock:
            response = claude.dialogue(msg_for_model, history=web_chat_history)
            answer = (response.get("answer") or "").strip()
            actions = response.get("actions") or []
            web_chat_history.append({"role": "user", "content": msg_for_model})
            web_chat_history.append({"role": "assistant", "content": answer})
    if answer:
        # Web replies (incl. live search): do not run mic barge-in during TTS — room noise / false
        # "stop" was cutting long answers before they played; keyboard/typed users are not stopping via mic.
        _speak_text_blocking(answer, allow_barge=False)
    if not _tts_skip_pending_actions:
        dispatch_actions(actions, my_spider)
    return True, answer or "done"


def _ensure_web_drive_loop():
    global web_drive_thread
    if web_drive_thread is not None and web_drive_thread.is_alive():
        return
    web_drive_stop_evt.clear()

    def _loop():
        while not web_drive_stop_evt.is_set():
            with web_drive_lock:
                cmd = web_drive_cmd
            if not cmd or emergency_stop_evt.is_set():
                time.sleep(0.03)
                continue
            if cmd == "forward":
                dispatch_actions([{"action": "move", "steps": 1}], my_spider)
            elif cmd == "back":
                dispatch_actions([{"action": "back", "steps": 1}], my_spider)
            elif cmd == "left":
                dispatch_actions([{"action": "turn_left", "steps": 1}], my_spider)
            elif cmd == "right":
                dispatch_actions([{"action": "turn_right", "steps": 1}], my_spider)
            time.sleep(0.055)

    web_drive_thread = threading.Thread(target=_loop, daemon=True)
    web_drive_thread.start()


def _set_web_drive_cmd(cmd: Optional[str]) -> None:
    global web_drive_cmd
    _ensure_web_drive_loop()
    with web_drive_lock:
        web_drive_cmd = cmd


def _web_ptt_release_if_stale() -> None:
    """If browser left PTT on but stopped sending audio, clear latch so the robot listens locally again."""
    global web_ptt_last_activity
    if not web_ptt_active_evt.is_set():
        return
    try:
        sec = float((os.environ.get("KAMOUN_WEB_PTT_STALE_SEC") or "75").strip())
    except ValueError:
        sec = 75.0
    if sec <= 0:
        return
    if web_ptt_last_activity <= 0:
        return
    if time.monotonic() - web_ptt_last_activity > sec:
        web_ptt_active_evt.clear()
        web_ptt_last_activity = 0.0
        gray_print(
            f"Web PTT auto-off after {sec:.0f}s idle (no relay audio). "
            "Local voice listening resumed — tap PTT off in the browser next time, or set KAMOUN_WEB_PTT_STALE_SEC."
        )


def _play_web_audio_blob(raw_audio: bytes, content_type: str = "") -> Tuple[bool, str]:
    """
    Play browser-recorded mic audio on robot speaker (push-to-talk relay).
    Expects webm/ogg/opus-like payload; decodes to wav via ffmpeg.
    """
    global web_ptt_last_activity
    if not raw_audio:
        return False, "empty audio payload"
    web_ptt_last_activity = time.monotonic()
    if not PTT_RELAY_TO_ROBOT:
        return (
            True,
            "skipped (relay to robot speaker off; set KAMOUN_PTT_RELAY_TO_ROBOT=1 to enable)",
        )
    # Keep PTT relay low-latency and avoid overlapping TTS/audio.
    with web_audio_play_lock:
        _silence_tts_now(from_user_interrupt=False)
        _stop_music_and_pygame()
        ff = shutil.which("ffmpeg")
        if not ff:
            return False, "ffmpeg not found (install ffmpeg for web mic relay)"
        ct = (content_type or "").lower()
        if "ogg" in ct:
            in_suffix = ".ogg"
        elif "mp4" in ct or "mpeg" in ct:
            in_suffix = ".m4a"
        else:
            in_suffix = ".webm"
        in_tmp = tempfile.NamedTemporaryFile(suffix=in_suffix, delete=False)
        in_path = in_tmp.name
        in_tmp.close()
        out_tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        out_path = out_tmp.name
        out_tmp.close()
        try:
            with open(in_path, "wb") as f:
                f.write(raw_audio)
            p = subprocess.run(
                [
                    ff,
                    "-y",
                    "-i",
                    in_path,
                    "-ac",
                    "1",
                    "-ar",
                    "22050",
                    "-af",
                    f"volume={WEB_PTT_GAIN_DB}dB,alimiter=limit=0.96",
                    out_path,
                ],
                capture_output=True,
                timeout=20,
            )
            if p.returncode != 0 or not os.path.isfile(out_path) or os.path.getsize(out_path) <= 0:
                err = (p.stderr or b"").decode("utf-8", errors="replace").strip()
                return False, f"audio decode failed: {err[:180] if err else 'ffmpeg error'}"
            try:
                speak_block(music, out_path)
            except Exception as e:
                return False, f"speaker playback failed: {e}"
            return True, "played web mic audio"
        finally:
            for pth in (in_path, out_path):
                try:
                    os.unlink(pth)
                except OSError:
                    pass


def _capture_robot_mic_wav(max_sec: float = 0.9) -> Tuple[bool, bytes]:
    """
    Capture short robot-mic audio chunk for web monitor playback.
    Returns (ok, wav_bytes).
    """
    # Prefer arecord subprocess to isolate ALSA crashes from the main Python process.
    dur = max(0.25, min(2.2, float(max_sec)))
    ar = shutil.which("arecord")

    def _wav_has_signal(wav_bytes: bytes) -> bool:
        if not wav_bytes or len(wav_bytes) < 120:
            return False
        try:
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                fr = wf.readframes(min(8000, wf.getnframes()))
            if not fr:
                return False
            # 16-bit little-endian mono expected; simple RMS proxy.
            # Use average abs sample to detect non-silence.
            n = len(fr) // 2
            if n <= 0:
                return False
            s = 0
            for i in range(0, min(len(fr), 16000), 2):
                v = int.from_bytes(fr[i:i+2], byteorder="little", signed=True)
                s += abs(v)
            avg = s / max(1, min(n, 8000))
            return avg > ROBOT_MIC_MIN_AVG
        except Exception:
            return len(wav_bytes) > 256

    def _capture_with_device(dev: Optional[str], seconds: float) -> Tuple[bool, bytes]:
        if not ar:
            return False, b""
        for rate in _robot_mic_rates():
            cmd = [
                ar,
                "-q",
                "-f",
                "S16_LE",
                "-r",
                str(rate),
                "-c",
                "1",
                "-d",
                f"{seconds:.2f}",
                "-t",
                "wav",
                "-",
            ]
            if dev:
                cmd = [ar, "-D", dev] + cmd[1:]
            try:
                p = subprocess.run(
                    cmd,
                    capture_output=True,
                    timeout=max(2, int(seconds) + 5),
                )
                data = p.stdout or b""
                if p.returncode == 0 and len(data) > 128:
                    return True, data
            except Exception:
                pass
        return False, b""

    def _ffmpeg_try_chain() -> Tuple[bool, bytes]:
        global _AUTO_ARECORD_DEVICE, _ROBOT_MIC_FFMPEG_HOT_TAG
        ffbin = shutil.which("ffmpeg")
        if not ROBOT_MIC_FFMPEG_FIRST or not ffbin:
            return False, b""
        # Web monitor polls aggressively; reuse last working FFmpeg input instead of probing.
        if _ROBOT_MIC_FFMPEG_HOT_TAG is not None:
            if _ROBOT_MIC_FFMPEG_HOT_TAG == "PULSE_DEFAULT":
                pul = shutil.which("pactl")
                if pul:
                    try:
                        p = subprocess.run(
                            [
                                ffbin,
                                "-nostdin",
                                "-hide_banner",
                                "-loglevel",
                                "error",
                                "-f",
                                "pulse",
                                "-thread_queue_size",
                                "4096",
                                "-i",
                                "default",
                                "-t",
                                f"{dur:.2f}",
                                "-ac",
                                "1",
                                "-ar",
                                "16000",
                                "-sample_fmt",
                                "s16",
                                "-f",
                                "wav",
                                "-",
                            ],
                            capture_output=True,
                            timeout=max(3, int(dur) + 4),
                        )
                        d2 = p.stdout or b""
                        if p.returncode == 0 and len(d2) > 128:
                            return True, d2
                    except Exception:
                        pass
                _ROBOT_MIC_FFMPEG_HOT_TAG = None
            elif _ROBOT_MIC_FFMPEG_HOT_TAG == "DEFAULT":
                ok_hot, wav_hot = _ffmpeg_capture_pcm_wav(None, dur)
                if ok_hot and len(wav_hot or b"") > 128:
                    return True, wav_hot
                _ROBOT_MIC_FFMPEG_HOT_TAG = None
            else:
                ok_hot, wav_hot = _ffmpeg_capture_pcm_wav(_ROBOT_MIC_FFMPEG_HOT_TAG, dur)
                if ok_hot and len(wav_hot or b"") > 128:
                    return True, wav_hot
                _ROBOT_MIC_FFMPEG_HOT_TAG = None
        seq: List[Optional[str]] = []
        if ARECORD_CAPTURE_DEVICE:
            seq.append(ARECORD_CAPTURE_DEVICE.strip())
        if _AUTO_ARECORD_DEVICE:
            seq.append(_AUTO_ARECORD_DEVICE)
        seq.append(None)
        cards = _list_arecord_cards()
        for c in cards:
            seq.append(f"plughw:{c},0")
            seq.append(f"hw:{c},0")
        seen = set()
        for devspec in seq:
            key = devspec if devspec is not None else "__default__"
            if key in seen:
                continue
            seen.add(key)
            ok, data = _ffmpeg_capture_pcm_wav(devspec, dur)
            if ok and len(data or b"") > 128:
                if devspec:
                    _AUTO_ARECORD_DEVICE = devspec
                    _ROBOT_MIC_FFMPEG_HOT_TAG = devspec
                    _robot_mic_log_once(f"Robot mic monitor: ffmpeg ALSA `{devspec}`")
                else:
                    _ROBOT_MIC_FFMPEG_HOT_TAG = "DEFAULT"
                    _robot_mic_log_once("Robot mic monitor: ffmpeg ALSA `default`")
                return True, data
        if shutil.which("pactl") or os.path.isdir("/proc/asound"):
            pul = shutil.which("pactl")
            ff = shutil.which("ffmpeg")
            if pul and ff:
                try:
                    p = subprocess.run(
                        [
                            ff,
                            "-nostdin",
                            "-hide_banner",
                            "-loglevel",
                            "error",
                            "-f",
                            "pulse",
                            "-thread_queue_size",
                            "4096",
                            "-i",
                            "default",
                            "-t",
                            f"{dur:.2f}",
                            "-ac",
                            "1",
                            "-ar",
                            "16000",
                            "-sample_fmt",
                            "s16",
                            "-f",
                            "wav",
                            "-",
                        ],
                        capture_output=True,
                        timeout=max(3, int(dur) + 4),
                    )
                    d2 = p.stdout or b""
                    if p.returncode == 0 and len(d2) > 128:
                        _ROBOT_MIC_FFMPEG_HOT_TAG = "PULSE_DEFAULT"
                        _robot_mic_log_once(
                            "Robot mic monitor: ffmpeg PulseAudio `default`"
                        )
                        return True, d2
                except Exception:
                    pass
        return False, b""

    ok_ff, wav_ff = _ffmpeg_try_chain()
    if ok_ff:
        return True, wav_ff

    if ar:
        try:
            global _AUTO_ARECORD_DEVICE
            last_any: Optional[bytes] = None
            # 1) explicit env device always first (trust user: return valid wav even if quiet)
            if ARECORD_CAPTURE_DEVICE:
                ok, data = _capture_with_device(ARECORD_CAPTURE_DEVICE, dur)
                if ok and len(data or b"") > 128:
                    if _wav_has_signal(data):
                        return True, data
                    last_any = data
                    return True, data
            # 2) remembered auto-picked device
            if _AUTO_ARECORD_DEVICE:
                ok, data = _capture_with_device(_AUTO_ARECORD_DEVICE, dur)
                if ok and len(data or b"") > 128:
                    last_any = data
                    if _wav_has_signal(data):
                        return True, data
            # 3) try default
            ok, data = _capture_with_device(None, dur)
            if ok and len(data or b"") > 128:
                last_any = data
                if _wav_has_signal(data):
                    return True, data
            # 4) device scan fallback: arecord -l -> hw:N,0 then plughw:N,0
            cards = _list_arecord_cards()
            tried = set()
            for c in cards:
                for dev in (f"hw:{c},0", f"plughw:{c},0"):
                    if dev in tried:
                        continue
                    tried.add(dev)
                    ok, data = _capture_with_device(dev, min(0.7, dur))
                    if ok and len(data or b"") > 128:
                        last_any = data
                        if _wav_has_signal(data):
                            _AUTO_ARECORD_DEVICE = dev
                            _robot_mic_log_once(f"Robot mic monitor: arecord `{dev}`")
                            # recapture full duration on selected device
                            ok2, data2 = _capture_with_device(dev, dur)
                            if ok2 and len(data2) > 128:
                                return True, data2
                            return True, data
            # 5) best-effort: stream something if arecord produced wav but was "too quiet"
            if last_any and len(last_any) > 128:
                return True, last_any
        except Exception:
            pass
    if ROBOT_MIC_PORTAUDIO_FALLBACK:
        # Last resort — often triggers paInvalidSampleRate on Raspberry Pi ALSA quirks.
        try:
            for rate in _robot_mic_rates():
                try:
                    with sr.Microphone(sample_rate=rate, chunk_size=1024) as source:
                        stream = getattr(source, "stream", None)
                        if stream is None:
                            continue
                        frames = []
                        n_reads = max(1, int((rate * dur) / 1024))
                        for _ in range(n_reads):
                            try:
                                data = stream.read(1024, exception_on_overflow=False)
                            except Exception:
                                data = b""
                            if data:
                                frames.append(data)
                        if not frames:
                            continue
                        bio = io.BytesIO()
                        with wave.open(bio, "wb") as wf:
                            wf.setnchannels(1)
                            wf.setsampwidth(2)
                            wf.setframerate(rate)
                            wf.writeframes(b"".join(frames))
                        return True, bio.getvalue()
                except Exception:
                    continue
        except Exception:
            pass
    return False, b""


_battery_pct_cache = {"t": 0.0, "pct": None, "v": None, "src": ""}


def _voltage_to_battery_percent(volts: float) -> int:
    """Map pack voltage to percent (default curve: 2S Li-ion, SunFounder-style ~6.4V–8.35V)."""
    try:
        vmin = float((os.environ.get("KAMOUN_BATTERY_V_MIN") or "6.4").strip())
        vmax = float((os.environ.get("KAMOUN_BATTERY_V_MAX") or "8.35").strip())
    except ValueError:
        vmin, vmax = 6.4, 8.35
    if vmax <= vmin:
        vmax = vmin + 0.01
    v = max(vmin, min(vmax, float(volts)))
    pct = int(round(100.0 * (v - vmin) / (vmax - vmin)))
    return max(0, min(100, pct))


def _read_ps_file(path: str) -> Optional[int]:
    try:
        if not os.path.isfile(path):
            return None
        raw = (open(path, "r", encoding="utf-8").read() or "").strip()
        return int(raw)
    except Exception:
        return None


def _battery_percent_from_power_supply() -> Optional[Tuple[int, str]]:
    """Linux /sys/class/power_supply — capacity file or charge/energy ratio."""
    ps = "/sys/class/power_supply"
    if not os.path.isdir(ps):
        return None
    try:
        names = os.listdir(ps)
    except OSError:
        return None
    for name in names:
        base = os.path.join(ps, name)
        capf = os.path.join(base, "capacity")
        if os.path.isfile(capf):
            try:
                v = int((open(capf, "r", encoding="utf-8").read() or "").strip())
                return max(0, min(100, v)), f"power_supply:{name}:capacity"
            except Exception:
                pass
    for name in names:
        base = os.path.join(ps, name)
        now = _read_ps_file(os.path.join(base, "charge_now"))
        full = _read_ps_file(os.path.join(base, "charge_full"))
        if now is not None and full is not None and full > 0:
            return max(0, min(100, int(round(100.0 * now / full)))), f"power_supply:{name}:charge"
        enow = _read_ps_file(os.path.join(base, "energy_now"))
        efull = _read_ps_file(os.path.join(base, "energy_full"))
        if enow is not None and efull is not None and efull > 0:
            return max(0, min(100, int(round(100.0 * enow / efull)))), f"power_supply:{name}:energy"
    return None


def _battery_percent_from_robot_hat() -> Optional[Tuple[int, float, str]]:
    """SunFounder Robot HAT: utils helper, ADC A4 divider, or SunfounderBattery (newer lib)."""
    # 1) Legacy / helper API on some installs
    try:
        import robot_hat.utils as rhu

        gv = getattr(rhu, "get_battery_voltage", None)
        if callable(gv):
            vbat = float(gv())
            if 3.0 < vbat < 20.0:
                return _voltage_to_battery_percent(vbat), vbat, "robot_hat.utils"
    except Exception:
        pass

    # 2) ADC channel (default A4 — voltage divider to 2S pack per SunFounder docs)
    try:
        from robot_hat import ADC

        ch = (os.environ.get("KAMOUN_BATTERY_ADC_CHANNEL") or "A4").strip() or "A4"
        adc = ADC(ch)
        raw = adc.read()
        if raw is None:
            return None
        raw_i = int(raw)
        denom = float((os.environ.get("KAMOUN_BATTERY_ADC_DENOM") or "4095").strip() or "4095")
        if denom < 1:
            denom = 4095.0
        mult = float((os.environ.get("KAMOUN_BATTERY_ADC_VMULT") or "").strip() or "9.9")
        try:
            vmult = float(mult)
        except ValueError:
            vmult = 9.9
        vbat = (raw_i / denom) * vmult
        if vbat < 2.0 or vbat > 20.0:
            return None
        return _voltage_to_battery_percent(vbat), vbat, f"robot_hat:ADC:{ch}"
    except Exception:
        pass

    # 3) Newer robot_hat SunfounderBattery
    try:
        from robot_hat import SunfounderBattery

        ch = (os.environ.get("KAMOUN_BATTERY_ADC_CHANNEL") or "A4").strip() or "A4"
        b = SunfounderBattery(channel=ch, address=[0x14, 0x15], bus=1)
        vbat = float(b.get_battery_voltage())
        if 3.0 < vbat < 20.0:
            return _voltage_to_battery_percent(vbat), vbat, "SunfounderBattery"
    except Exception:
        pass

    return None


def _read_battery_status_uncached() -> dict:
    """Return dict: ok (bool), percent (int|None), voltage (float|None), source (str)."""
    ps = _battery_percent_from_power_supply()
    if ps is not None:
        pct, src = ps
        return {"ok": True, "percent": pct, "voltage": None, "source": src}
    rh = _battery_percent_from_robot_hat()
    if rh is not None:
        pct, vbat, src = rh
        return {"ok": True, "percent": pct, "voltage": vbat, "source": src}
    return {"ok": False, "percent": None, "voltage": None, "source": "unavailable"}


def read_battery_status() -> dict:
    """Cached battery reading for /api/battery (reduces I2C / sysfs churn)."""
    global _battery_pct_cache
    now = time.monotonic()
    if _battery_pct_cache["pct"] is not None and (now - _battery_pct_cache["t"]) < 2.8:
        return {
            "ok": True,
            "percent": _battery_pct_cache["pct"],
            "voltage": _battery_pct_cache.get("v"),
            "source": _battery_pct_cache.get("src", ""),
        }
    st = _read_battery_status_uncached()
    _battery_pct_cache["t"] = now
    if st.get("ok") and st.get("percent") is not None:
        _battery_pct_cache["pct"] = st["percent"]
        _battery_pct_cache["v"] = st.get("voltage")
        _battery_pct_cache["src"] = st.get("source", "")
    else:
        _battery_pct_cache["pct"] = None
        _battery_pct_cache["v"] = None
        _battery_pct_cache["src"] = st.get("source", "")
    return st


def _read_battery_percent() -> Optional[int]:
    """Backward-compatible: 0..100 or None."""
    st = read_battery_status()
    return st["percent"] if st.get("ok") else None


def _web_apply_command(cmd: str) -> Tuple[bool, str]:
    global action_status, actions_to_be_done
    c = (cmd or "").strip().lower()
    if not c:
        return False, "empty command"
    if c == "stop":
        _global_stop_hardware()
        return True, "stopped"
    if c in ("stop_motion", "halt_motion"):
        _set_web_drive_cmd(None)
        with action_lock:
            action_status = "standby"
            actions_to_be_done.clear()
        return True, "motion stopped"
    if c == "drive_stop":
        _set_web_drive_cmd(None)
        return True, "drive stopped"
    if c.startswith("drive:"):
        d = c.split(":", 1)[1].strip().lower()
        if d in ("forward", "back", "left", "right"):
            emergency_stop_evt.clear()
            _set_web_drive_cmd(d)
            return True, f"driving {d}"
        return False, f"unknown drive direction: {d}"
    # New command clears stop latch.
    emergency_stop_evt.clear()
    if c in ("forward", "move"):
        _set_web_drive_cmd(None)
        dispatch_actions([{"action": "move", "steps": 1}], my_spider)
        return True, "forward"
    if c in ("back", "backward", "reverse"):
        _set_web_drive_cmd(None)
        dispatch_actions([{"action": "back", "steps": 1}], my_spider)
        return True, "back"
    if c in ("left", "turn_left"):
        _set_web_drive_cmd(None)
        dispatch_actions([{"action": "turn_left", "steps": 1}], my_spider)
        return True, "left"
    if c in ("right", "turn_right"):
        _set_web_drive_cmd(None)
        dispatch_actions([{"action": "turn_right", "steps": 1}], my_spider)
        return True, "right"
    if c in ("look_up", "lookup"):
        dispatch_actions([{"action": "look_up"}], my_spider)
        return True, "look_up"
    if c in ("look_down", "lookdown"):
        dispatch_actions([{"action": "look_down"}], my_spider)
        return True, "look_down"
    if c == "sit":
        dispatch_actions([{"action": "sit"}], my_spider)
        return True, "sit"
    if c == "stand":
        dispatch_actions([{"action": "stand"}], my_spider)
        return True, "stand"
    if c in ("wave", "wave_hand"):
        dispatch_actions([{"action": "wave_hand"}], my_spider)
        return True, "wave"
    if c in ("peekaboo", "peek-a-boo", "peek_a_boo"):
        dispatch_actions([{"action": "peekaboo"}], my_spider)
        return True, "peekaboo"
    if c in ("applause", "clap", "clapping"):
        dispatch_actions([{"action": "applause"}], my_spider)
        return True, "applause"
    if c in ("stretch", "stretch_out", "reach_up"):
        dispatch_actions([{"action": "stretch"}], my_spider)
        return True, "stretch"
    if c in ("side_step", "sidestep", "side_step_left_right", "shuffle_side"):
        dispatch_actions([{"action": "side_step"}], my_spider)
        return True, "side_step"
    if c == "beckon":
        dispatch_actions([{"action": "beckon"}], my_spider)
        return True, "beckon"
    if c == "salute":
        dispatch_actions([{"action": "salute"}], my_spider)
        return True, "salute"
    if c in ("bow", "take_a_bow"):
        dispatch_actions([{"action": "bow"}], my_spider)
        return True, "bow"
    if c == "curtsy":
        dispatch_actions([{"action": "curtsy"}], my_spider)
        return True, "curtsy"
    if c in ("celebrate", "victory", "victory_pose", "cheer"):
        dispatch_actions([{"action": "celebrate"}], my_spider)
        return True, "celebrate"
    if c in ("double_wave", "doublewave", "wave_both"):
        dispatch_actions([{"action": "double_wave"}], my_spider)
        return True, "double_wave"
    if c in ("wave_right", "waveright", "wave_other"):
        dispatch_actions([{"action": "wave_right"}], my_spider)
        return True, "wave_right"
    if c in ("dance", "dance_menu"):
        _offer_dance_music_menu()
        return True, "dance menu"
    if c in ("follow", "follow_me"):
        if not with_img:
            return False, "follow needs camera (--no-img disabled)"
        _silence_tts_now(from_user_interrupt=False)
        ok = _start_camera_follow()
        return ok, "follow on" if ok else "follow unavailable"
    if c in ("avoid", "avoidance"):
        if sonar is None:
            return False, "ultrasonic sonar not found"
        _silence_tts_now(from_user_interrupt=False)
        _stop_background_behaviors()
        ok = behavior_modes.start_avoidance(my_spider, sonar, robot_move_lock)
        return ok, "avoidance on" if ok else "avoidance failed"
    if c in ("stop_modes", "stop_background"):
        _stop_background_behaviors()
        _clear_dance_menu()
        return True, "background stopped"
    if c in ("stop_script", "stop_scripts"):
        _stop_web_script()
        _stop_background_behaviors()
        return True, "extra mode stopped"
    if c in ("video_start", "start_video", "record_video"):
        return _web_video_record_start()
    if c in ("video_stop", "stop_video", "stop_recording"):
        return _web_video_record_stop()
    if c in ("capture_photo", "take_photo", "snapshot"):
        ok, msg = _capture_photo_now()
        return ok, msg
    if c.startswith("run_script:"):
        return _start_web_script(c.split(":", 1)[1])
    return False, f"unknown command: {cmd}"


def _web_media_dirs() -> Tuple[str, str]:
    """Absolute paths for saved pictures and videos (web library + capture)."""
    base = os.path.abspath(current_path)
    pics = os.path.abspath(
        (os.environ.get("KAMOUN_MEDIA_PICTURES_DIR") or "").strip()
        or os.path.join(base, "Pictures")
    )
    vids = os.path.abspath(
        (os.environ.get("KAMOUN_MEDIA_VIDEOS_DIR") or "").strip()
        or os.path.join(base, "Videos")
    )
    return pics, vids


_PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_VIDEO_EXT = {".mp4", ".avi", ".webm", ".mov", ".mkv", ".mpeg", ".mpg"}


def _web_media_safe_file(folder: str, name: str) -> Optional[str]:
    """Return absolute path if ``name`` is a single basename under ``folder``."""
    if not folder or not name:
        return None
    base = os.path.abspath(folder)
    clean = os.path.basename(str(name).strip())
    if not clean or clean != str(name).strip():
        return None
    full = os.path.abspath(os.path.join(base, clean))
    if not full.startswith(base + os.sep):
        return None
    return full


def _web_media_list_json() -> dict:
    pics_dir, vids_dir = _web_media_dirs()
    try:
        lim = int((os.environ.get("KAMOUN_MEDIA_LIST_MAX") or "120").strip() or "120")
    except ValueError:
        lim = 120
    lim = max(20, min(400, lim))

    def scan_pairs(kind: str, d: str, exts: set) -> List[Tuple[float, dict]]:
        out: List[Tuple[float, dict]] = []
        if not os.path.isdir(d):
            return out
        try:
            for fn in os.listdir(d):
                ext = os.path.splitext(fn.lower())[1]
                if ext not in exts:
                    continue
                p = os.path.join(d, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if not os.path.isfile(p):
                    continue
                out.append(
                    (
                        st.st_mtime,
                        {"kind": kind, "name": fn, "size": int(st.st_size), "mtime": int(st.st_mtime)},
                    )
                )
        except OSError:
            pass
        out.sort(key=lambda x: -x[0])
        return out[:lim]

    pairs = scan_pairs("photo", pics_dir, _PHOTO_EXT) + scan_pairs("video", vids_dir, _VIDEO_EXT)
    pairs.sort(key=lambda x: -x[0])
    merged = [p[1] for p in pairs[: lim * 2]]
    return {"ok": True, "pictures_dir": pics_dir, "videos_dir": vids_dir, "items": merged}


def _web_media_mime(path: str) -> str:
    low = path.lower()
    if low.endswith(".png"):
        return "image/png"
    if low.endswith(".webp"):
        return "image/webp"
    if low.endswith(".gif"):
        return "image/gif"
    if low.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if low.endswith(".mp4"):
        return "video/mp4"
    if low.endswith(".webm"):
        return "video/webm"
    if low.endswith(".mov"):
        return "video/quicktime"
    if low.endswith(".avi"):
        return "video/x-msvideo"
    if low.endswith((".mkv", ".mpeg", ".mpg")):
        return "application/octet-stream"
    return "application/octet-stream"


def _web_media_delete(kind: str, name: str) -> Tuple[bool, str]:
    k = (kind or "").strip().lower()
    if k not in ("photo", "video"):
        return False, "kind must be photo or video"
    pics_dir, vids_dir = _web_media_dirs()
    folder = pics_dir if k == "photo" else vids_dir
    full = _web_media_safe_file(folder, name)
    if not full or not os.path.isfile(full):
        return False, "file not found"
    ext = os.path.splitext(full.lower())[1]
    if k == "photo" and ext not in _PHOTO_EXT:
        return False, "not a picture file"
    if k == "video" and ext not in _VIDEO_EXT:
        return False, "not a video file"
    try:
        os.remove(full)
    except OSError as e:
        return False, str(e)
    return True, f"deleted {os.path.basename(full)}"


def _capture_photo_now() -> Tuple[bool, str]:
    """Save one JPEG from the live camera into ``Pictures/`` (same helper as vision_see_tell)."""
    if not with_img:
        return False, "camera disabled (--no-img)"
    if not _ensure_camera_started():
        return False, "camera not ready"
    try:
        import vision_see_tell as _vst
    except Exception as e:
        return False, f"vision helper: {e}"
    pics_dir, _ = _web_media_dirs()
    try:
        os.makedirs(pics_dir, exist_ok=True)
    except OSError as e:
        return False, str(e)
    fn = time.strftime("pic-%Y-%m-%d-%H.%M.%S.jpg", time.localtime())
    path = os.path.join(pics_dir, fn)
    if not _vst.take_snapshot_for_vision(path):
        return False, "could not capture frame (check camera stream)"
    try:
        from kamoun_sound_paths import play_sound_notify

        play_sound_notify(music, "bell.wav", volume=58)
    except Exception:
        pass
    return True, f"saved {fn} in Pictures"


def _web_list_dance_tracks() -> list:
    tracks = _refresh_dance_menu_paths()
    out = []
    for i, p in enumerate(tracks, start=1):
        out.append({"index": i, "name": os.path.basename(p), "path": p})
    return out


def _web_play_dance_track(index: int) -> Tuple[bool, str]:
    tracks = _refresh_dance_menu_paths()
    if not tracks:
        return False, "no dance tracks found"
    if index < 1 or index > len(tracks):
        return False, f"choose 1..{len(tracks)}"
    path = tracks[index - 1]
    _stop_background_behaviors()
    _clear_dance_menu()
    # Bell must survive ``start_dance_playback`` → ``stop_dance_playback`` inside the dance worker.
    # HAT/pygame WAV is cancelled there; use ``aplay`` when available (same pattern as dance_music).
    try:
        from kamoun_sound_paths import play_sound_notify, play_wav_via_aplay_async, sound_effect_file

        bell_path = sound_effect_file("bell.wav")
        if not play_wav_via_aplay_async(bell_path):
            play_sound_notify(music, "bell.wav", volume=70)
        time.sleep(0.14)
    except Exception:
        pass
    _start_dance_music_thread(path, initial_stop=False)
    return True, f"playing: {os.path.basename(path)}"


def _web_control_html() -> str:
    cam = WEB_CAM_URL.replace('"', "&quot;")
    reboot_btn = ""
    if WEB_REBOOT_ENABLE:
        reboot_btn = (
            '<button type="button" class="btn btn--danger btn--sm hdr__reboot" '
            'id="rebootRobotBtn" title="Reboot the robot">Reboot</button>'
        )
    script_buttons = "\n".join(
        [
            (
                f"<button type=\"button\" class=\"btn btn--ghost\" "
                f"title=\"run_script:{k}\" "
                f"onclick=\"send('run_script:{k}')\">"
                f"{html.escape(WEB_SCRIPT_LABELS.get(k, k.replace('_', ' ').title()))}</button>"
            )
            for k in WEB_SCRIPT_FILES
        ]
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content, maximum-scale=5, user-scalable=yes" />
  <meta name="theme-color" content="#080a12" />
  <meta name="color-scheme" content="dark" />
  <title>Kamoun · Control</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@400;500;600;700&amp;family=JetBrains+Mono:wght@400;500&amp;display=swap" rel="stylesheet" />
  <style>
    :root {{
      --bg0: #05060a;
      --bg1: #0b0d14;
      --bg2: #12151f;
      --surface: rgba(18, 22, 34, 0.82);
      --surface2: rgba(30, 36, 52, 0.55);
      --surface-ink: rgba(8, 10, 18, 0.55);
      --border: rgba(100, 130, 200, 0.14);
      --border-glow: rgba(94, 234, 212, 0.22);
      --text: #f0f2fa;
      --muted: #8b92a8;
      --accent: #5eead4;
      --accent-mid: #2dd4bf;
      --accent-dim: rgba(45, 212, 191, 0.2);
      --accent2: #7dd3fc;
      --violet: #a78bfa;
      --danger: #fb7185;
      --ok: #4ade80;
      --radius: 16px;
      --radius-sm: 11px;
      --radius-xs: 9px;
      --shadow: 0 8px 40px rgba(0, 0, 0, 0.45);
      --shadow-inset: inset 0 1px 0 rgba(255, 255, 255, 0.06);
      --tap: 46px;
      --cam-row: 36dvh;
      --cam-object-fit: contain;
      --font: "Outfit", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, monospace;
    }}
    *, *::before, *::after {{ box-sizing: border-box; }}
    /* Mobile: avoid long-press text selection / iOS callout over controls (hold-to-drive, rapid taps). */
    button, .chip, .chip--link,
    .cam-toolbar, .cam-toolbar *,
    .cam-card__title, .panel__head,
    .control-section .section-title,
    .status, select.input, .cam-slider label {{
      -webkit-user-select: none;
      user-select: none;
      -webkit-touch-callout: none;
    }}
    #sayText {{
      -webkit-user-select: text;
      user-select: text;
      -webkit-touch-callout: default;
    }}
    .info__body {{
      -webkit-user-select: text;
      user-select: text;
    }}
    /* height:auto + min-height so content taller than the viewport can scroll (esp. iOS Safari). */
    html {{
      height: auto;
      min-height: 100%;
      min-height: 100dvh;
      scroll-behavior: smooth;
      -webkit-overflow-scrolling: touch;
      touch-action: pan-y pinch-zoom;
    }}
    body {{
      margin: 0;
      min-height: 100%;
      min-height: 100dvh;
      overflow-x: hidden;
      overflow-y: auto;
      -webkit-overflow-scrolling: touch;
      touch-action: pan-y pinch-zoom;
      font-family: var(--font);
      font-size: clamp(14px, 2.6vw, 16px);
      line-height: 1.45;
      color: var(--text);
      background-color: var(--bg0);
      background-image:
        radial-gradient(ellipse 100% 70% at 50% -15%, rgba(94, 234, 212, 0.11), transparent 52%),
        radial-gradient(ellipse 55% 45% at 100% 0%, rgba(167, 139, 250, 0.07), transparent 42%),
        radial-gradient(ellipse 50% 40% at 0% 100%, rgba(56, 189, 248, 0.06), transparent 48%),
        linear-gradient(165deg, var(--bg0) 0%, var(--bg1) 42%, #06080f 100%);
      padding: max(10px, env(safe-area-inset-top)) max(12px, env(safe-area-inset-right)) max(12px, env(safe-area-inset-bottom)) max(12px, env(safe-area-inset-left));
    }}
    .app {{
      box-sizing: border-box;
      max-width: 1320px;
      margin: 0 auto;
      min-height: min(100dvh, 100%);
      height: calc(100dvh - max(20px, env(safe-area-inset-top)) - max(16px, env(safe-area-inset-bottom)));
      max-height: calc(100dvh - max(20px, env(safe-area-inset-top)) - max(16px, env(safe-area-inset-bottom)));
      display: flex;
      flex-direction: column;
      gap: 10px;
      overflow: hidden;
    }}
    @supports not (height: 100dvh) {{
      .app {{ height: calc(100vh - 28px); max-height: calc(100vh - 28px); }}
    }}
    .hdr {{
      flex-shrink: 0;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px 16px;
      padding: 8px 4px 14px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 2px;
    }}
    .hdr__brand {{ display: flex; flex-wrap: wrap; align-items: center; gap: 12px 16px; }}
    .hdr__mark {{
      width: 44px;
      height: 44px;
      border-radius: 14px;
      background: linear-gradient(145deg, rgba(94, 234, 212, 0.28) 0%, rgba(56, 189, 248, 0.12) 100%);
      border: 1px solid rgba(94, 234, 212, 0.38);
      display: grid;
      place-items: center;
      font-weight: 700;
      font-size: 1.05rem;
      color: var(--accent);
      box-shadow: 0 4px 22px rgba(45, 212, 191, 0.18);
      flex-shrink: 0;
    }}
    .hdr__titles {{ display: flex; flex-direction: column; gap: 3px; }}
    .hdr__title {{
      margin: 0;
      font-size: clamp(1.28rem, 4.5vw, 1.72rem);
      font-weight: 700;
      letter-spacing: -0.03em;
      color: #fff;
      line-height: 1.12;
    }}
    .hdr__sub {{
      font-size: 0.72rem;
      color: var(--muted);
      font-weight: 500;
      text-transform: uppercase;
      letter-spacing: 0.12em;
    }}
    .hdr__meta {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
    .hdr__reboot {{ flex-shrink: 0; min-height: 38px; padding-left: 14px; padding-right: 14px; }}
    .chip {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      min-height: 38px;
      padding: 0 14px;
      font-size: 0.8rem;
      font-weight: 600;
      font-family: var(--font-mono);
      border-radius: 999px;
      background: var(--surface2);
      border: 1px solid var(--border);
      color: var(--text);
      box-shadow: var(--shadow-inset);
    }}
    .chip--link {{
      text-decoration: none;
      color: var(--accent2);
      transition: border-color 0.2s ease, background 0.2s ease, transform 0.15s ease;
    }}
    .chip--link:hover {{
      background: rgba(94, 234, 212, 0.1);
      border-color: var(--border-glow);
    }}
    .chip--bat.low {{ color: #fecaca; border-color: rgba(251, 113, 133, 0.4); }}
    .info {{
      flex-shrink: 0;
      margin: 0;
      border-radius: var(--radius-sm);
      border: 1px solid var(--border);
      background: var(--surface);
      backdrop-filter: blur(16px) saturate(140%);
      overflow: hidden;
      box-shadow: var(--shadow-inset);
    }}
    .info summary {{
      cursor: pointer;
      list-style: none;
      padding: 12px 16px;
      font-weight: 600;
      font-size: 0.84rem;
      letter-spacing: 0.02em;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      user-select: none;
      color: var(--text);
      transition: background 0.15s ease;
    }}
    .info summary:hover {{ background: rgba(255, 255, 255, 0.03); }}
    .info summary::-webkit-details-marker {{ display: none; }}
    .info summary::after {{
      content: "";
      width: 7px;
      height: 7px;
      border-right: 2px solid var(--muted);
      border-bottom: 2px solid var(--muted);
      transform: rotate(45deg);
      transition: transform 0.2s ease;
      opacity: 0.65;
    }}
    .info[open] summary::after {{ transform: rotate(225deg); }}
    .info__body {{
      padding: 4px 16px 14px;
      font-size: 0.8rem;
      color: var(--muted);
      line-height: 1.62;
    }}
    .info__body .info__line {{ margin: 0 0 10px; }}
    .info__body .info__line--last {{ margin-bottom: 0; }}
    .info__body strong {{ color: var(--text); font-weight: 600; }}
    .info__body code {{
      font-family: var(--font-mono);
      font-size: 0.78em;
      background: rgba(0, 0, 0, 0.45);
      padding: 3px 7px;
      border-radius: 6px;
      color: #99f6e4;
      border: 1px solid rgba(255, 255, 255, 0.06);
    }}
    .info__body a {{ color: var(--accent2); text-underline-offset: 3px; }}
    .layout--workspace {{
      flex: 1;
      min-height: 0;
      display: grid;
      gap: clamp(10px, 1.8vw, 16px);
      align-items: stretch;
      grid-template-columns: 1fr;
      grid-template-rows: auto minmax(0, 1fr);
    }}
    @media (orientation: landscape) and (max-width: 879px) {{
      .layout--workspace {{
        grid-template-columns: minmax(0, 1.08fr) minmax(220px, 0.92fr);
        grid-template-rows: minmax(0, 1fr);
      }}
    }}
    @media (min-width: 880px) {{
      .layout--workspace {{
        grid-template-columns: minmax(0, 1fr) minmax(288px, min(36vw, 420px));
        grid-template-rows: minmax(0, 1fr);
      }}
    }}
    .card {{
      border-radius: var(--radius);
      border: 1px solid var(--border);
      background: linear-gradient(165deg, rgba(26, 30, 44, 0.88) 0%, rgba(16, 18, 28, 0.92) 100%);
      backdrop-filter: blur(18px) saturate(150%);
      box-shadow: var(--shadow), var(--shadow-inset);
      padding: clamp(12px, 2vw, 16px);
      min-height: 0;
      display: flex;
      flex-direction: column;
    }}
    @media (min-width: 880px) {{
      .cam-card {{
        position: sticky;
        top: max(8px, env(safe-area-inset-top));
        align-self: start;
        max-height: calc(100dvh - 88px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
      }}
    }}
    .cam-card {{ overflow: hidden; }}
    .cam-card__title {{ margin-bottom: 12px; }}
    .cam-wrap {{
      position: relative;
      flex: 0 0 auto;
      box-sizing: border-box;
      width: 100%;
      min-width: 0;
      height: max(108px, var(--cam-row, 36dvh));
      max-height: min(88dvh, 92vh);
      border-radius: var(--radius-sm);
      overflow: hidden;
      background: radial-gradient(ellipse at center, #0f1419 0%, #030508 70%);
      border: 1px solid rgba(255, 255, 255, 0.07);
      box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.03);
    }}
    .cam-rec-layer {{
      position: absolute;
      top: 10px;
      left: 10px;
      z-index: 4;
      display: flex;
      align-items: center;
      justify-content: center;
      pointer-events: none;
    }}
    .cam-rec-layer[hidden] {{
      display: none !important;
    }}
    .cam-rec-layer__dot {{
      width: 14px;
      height: 14px;
      border-radius: 50%;
      background: #f87171;
      box-shadow: 0 0 0 4px rgba(248, 113, 113, 0.4);
      animation: camRecPulse 1.1s ease-in-out infinite;
    }}
    @keyframes camRecPulse {{
      0%, 100% {{ opacity: 1; transform: scale(1); }}
      50% {{ opacity: 0.62; transform: scale(0.9); }}
    }}
    .cam-wrap::after {{
      content: "";
      position: absolute;
      left: 0;
      right: 0;
      bottom: 0;
      height: 40%;
      pointer-events: none;
      background: linear-gradient(transparent, rgba(0, 0, 0, 0.35));
      z-index: 1;
    }}
    .cam-wrap img {{
      position: absolute;
      left: 0;
      top: 0;
      right: 0;
      bottom: 0;
      display: block;
      width: 100%;
      height: 100%;
      margin: 0;
      object-fit: contain;
      object-position: center;
      vertical-align: middle;
      z-index: 0;
      /* Let vertical drags scroll the page instead of trapping on the MJPEG layer (phones). */
      pointer-events: none;
      -webkit-user-drag: none;
    }}
    .cam-wrap.cam-fill img {{ object-fit: cover; }}
    @media (min-width: 880px), (orientation: landscape) and (max-width: 879px) {{
      .cam-card {{ align-self: stretch; display: flex; flex-direction: column; min-height: 0; }}
      .cam-wrap {{
        flex: 1 1 auto;
        height: auto;
        min-height: max(128px, var(--cam-row, 36dvh));
        max-height: 100%;
      }}
    }}
    @media (max-width: 879px) and (orientation: portrait) {{
      .cam-card {{ max-height: none; }}
    }}
    .cam-toolbar {{
      flex-shrink: 0;
      display: flex;
      gap: 8px;
      margin-top: 12px;
      padding: 6px;
      background: rgba(0, 0, 0, 0.35);
      border-radius: var(--radius-sm);
      border: 1px solid rgba(255, 255, 255, 0.05);
    }}
    .cam-toolbar .btn {{ flex: 1; min-height: 40px; }}
    .cam-slider {{ flex-shrink: 0; margin-top: 10px; }}
    .cam-slider label {{
      display: block;
      font-size: 0.68rem;
      color: var(--muted);
      margin-bottom: 6px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.08em;
    }}
    input[type="range"] {{
      width: 100%;
      height: 8px;
      accent-color: var(--accent-mid);
      border-radius: 999px;
      cursor: pointer;
    }}
    .panel {{ min-height: 0; }}
    .panel__head {{
      flex-shrink: 0;
      font-size: 0.7rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.11em;
      color: var(--muted);
      margin: 0 0 10px 2px;
      padding-bottom: 10px;
      border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    }}
    .panel__body.controls {{
      flex: 1;
      min-height: 0;
      display: flex;
      flex-direction: column;
      gap: 12px;
      overflow-y: auto;
      overflow-x: hidden;
      -webkit-overflow-scrolling: touch;
      touch-action: pan-y pinch-zoom;
      padding: 4px 2px 8px 0;
      overscroll-behavior: contain;
    }}
    .controls::-webkit-scrollbar {{ width: 6px; }}
    .controls::-webkit-scrollbar-track {{ background: transparent; }}
    .controls::-webkit-scrollbar-thumb {{
      background: rgba(255, 255, 255, 0.12);
      border-radius: 99px;
    }}
    .control-section {{
      padding: 14px 14px 16px;
      background: rgba(255, 255, 255, 0.028);
      border: 1px solid rgba(255, 255, 255, 0.07);
      border-radius: var(--radius-sm);
      box-shadow: var(--shadow-inset);
    }}
    .control-section:focus-within {{
      border-color: rgba(94, 234, 212, 0.2);
    }}
    .field label {{
      display: block;
      font-size: 0.68rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--muted);
      margin-bottom: 8px;
    }}
    .field {{ margin: 0; }}
    .input, select.input {{
      width: 100%;
      min-height: 48px;
      padding: 12px 14px;
      border-radius: var(--radius-xs);
      border: 1px solid var(--border);
      background: var(--surface-ink);
      color: var(--text);
      font-family: inherit;
      font-size: 0.94rem;
      transition: border-color 0.2s ease, box-shadow 0.2s ease, background 0.2s ease;
    }}
    .input:focus, select.input:focus {{
      outline: none;
      border-color: rgba(94, 234, 212, 0.45);
      box-shadow: 0 0 0 3px rgba(94, 234, 212, 0.12);
    }}
    .input:focus-visible, select.input:focus-visible {{
      outline: 2px solid var(--accent-mid);
      outline-offset: 2px;
    }}
    .input.input--sent {{
      border-color: rgba(74, 222, 128, 0.65) !important;
      box-shadow: 0 0 0 3px rgba(74, 222, 128, 0.15);
      background: rgba(74, 222, 128, 0.08);
    }}
    .input.input--err {{
      border-color: rgba(251, 113, 133, 0.75) !important;
      box-shadow: 0 0 0 3px rgba(251, 113, 133, 0.12);
      background: rgba(251, 113, 133, 0.06);
    }}
    .btn {{
      appearance: none;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      min-height: var(--tap);
      padding: 11px 14px;
      border: 0;
      border-radius: var(--radius-xs);
      font-family: inherit;
      font-size: 0.87rem;
      font-weight: 600;
      cursor: pointer;
      color: #f8fafc;
      touch-action: manipulation;
      -webkit-touch-callout: none;
      transition: transform 0.1s ease, filter 0.15s ease, box-shadow 0.15s ease;
      background: linear-gradient(160deg, #3d4a6e 0%, #283152 55%, #1e2538 100%);
      border: 1px solid rgba(255, 255, 255, 0.1);
      box-shadow: 0 2px 8px rgba(0, 0, 0, 0.25), var(--shadow-inset);
    }}
    .btn:focus-visible {{
      outline: 2px solid var(--accent2);
      outline-offset: 2px;
    }}
    .btn:hover {{ filter: brightness(1.08); }}
    .btn:active {{ transform: scale(0.98); }}
    .btn--primary {{
      background: linear-gradient(160deg, #14b8a6 0%, #0d9488 50%, #0f766e 100%);
      border-color: rgba(94, 234, 212, 0.4);
      color: #ecfdf5;
      box-shadow: 0 4px 20px rgba(13, 148, 136, 0.35), var(--shadow-inset);
    }}
    .btn--danger {{
      background: linear-gradient(160deg, #fb7185 0%, #f43f5e 45%, #be123c 100%);
      border-color: rgba(255, 180, 190, 0.45);
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      font-size: 0.8rem;
      box-shadow: 0 0 0 1px rgba(251, 113, 133, 0.25), 0 6px 24px rgba(190, 18, 60, 0.35);
    }}
    .btn--ghost {{
      background: rgba(255, 255, 255, 0.05);
      border: 1px solid var(--border);
      color: #e2e8f0;
      font-weight: 500;
    }}
    .btn--ghost:hover {{ background: rgba(255, 255, 255, 0.09); }}
    .btn--sm {{ min-height: 40px; font-size: 0.8rem; padding: 7px 11px; }}
    .btn--wide {{ grid-column: 1 / -1; }}
    .btn.active {{
      box-shadow: 0 0 0 2px rgba(251, 113, 133, 0.55), 0 4px 16px rgba(251, 113, 133, 0.25);
      filter: brightness(1.1);
    }}
    .grid3 {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 9px;
    }}
    @media (max-width: 380px) {{
      .grid3 {{ gap: 7px; }}
      .btn {{ font-size: 0.78rem; padding: 9px 8px; }}
    }}
    .grid2 {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }}
    .stack-btns {{ display: flex; flex-direction: column; gap: 10px; }}
    .section-title {{
      display: flex;
      align-items: center;
      gap: 10px;
      font-size: 0.68rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.1em;
      color: var(--muted);
      margin: 0 0 10px;
    }}
    .section-title::before {{
      content: "";
      width: 4px;
      height: 14px;
      border-radius: 3px;
      background: linear-gradient(180deg, var(--accent) 0%, var(--accent2) 100%);
      opacity: 0.9;
    }}
    .control-section__head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px 14px;
      flex-wrap: wrap;
      margin: 0 0 12px 0;
      padding-bottom: 10px;
      border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    }}
    .control-section__head .section-title {{
      margin: 0;
      flex: 1 1 auto;
      min-width: 0;
    }}
    .control-section__actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      justify-content: flex-end;
      flex-shrink: 0;
    }}
    /* 2×2 on phones so Take video / Stop are never pushed off-screen; 4-across on wider layouts. */
    .media-lib__toolbar {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px;
      align-items: stretch;
      margin-bottom: 8px;
    }}
    .media-lib__toolbar .btn {{ min-width: 0; width: 100%; }}
    @media (min-width: 520px) {{
      .media-lib__toolbar {{
        grid-template-columns: repeat(4, minmax(0, 1fr));
      }}
    }}
    .media-lib__toolbar .btn:disabled {{ opacity: 0.42; cursor: not-allowed; }}
    .media-tabs {{ display: flex; gap: 6px; margin-bottom: 8px; }}
    .media-tab {{ flex: 1; min-height: 40px; }}
    .media-tab.active {{
      border-color: rgba(94, 234, 212, 0.45);
      color: var(--accent);
      background: rgba(94, 234, 212, 0.08);
    }}
    .media-list {{
      max-height: min(28dvh, 300px);
      overflow-y: auto;
      -webkit-overflow-scrolling: touch;
      touch-action: pan-y pinch-zoom;
      padding: 2px 0 6px;
    }}
    .media-empty {{ font-size: 0.8rem; color: var(--muted); padding: 10px 4px; }}
    .media-row {{
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto auto;
      gap: 6px 8px;
      align-items: center;
      padding: 8px 10px;
      margin-bottom: 6px;
      border-radius: var(--radius-xs);
      background: rgba(0, 0, 0, 0.28);
      border: 1px solid rgba(255, 255, 255, 0.06);
      font-size: 0.78rem;
    }}
    .media-row__name {{
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      font-family: var(--font-mono);
      color: var(--text);
    }}
    .media-row__meta {{ color: var(--muted); font-size: 0.72rem; white-space: nowrap; }}
    .media-row__btns {{ display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }}
    .media-row__btns .btn {{ min-height: 34px; font-size: 0.72rem; padding: 5px 9px; }}
    .msg-ai {{ display: flex; flex-direction: column; gap: 0; flex-shrink: 0; }}
    .msg-ai .status {{
      margin-top: 10px;
      padding: 12px 14px;
      border-radius: var(--radius-xs);
      font-family: var(--font-mono);
      font-size: 0.78rem;
      line-height: 1.5;
      color: #cbd5e8;
      background: rgba(3, 5, 12, 0.65);
      border: 1px solid var(--border);
      border-left: 3px solid var(--accent-mid);
      min-height: 2.8em;
      max-height: min(22dvh, 200px);
      overflow-y: auto;
      -webkit-overflow-scrolling: touch;
      touch-action: pan-y pinch-zoom;
      resize: vertical;
      white-space: pre-wrap;
      word-break: break-word;
    }}
    @media (min-width: 880px), (orientation: landscape) {{
      .msg-ai .status {{ max-height: min(28dvh, 280px); }}
    }}
    .ctrl-row {{
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 8px;
    }}
    @media (max-width: 520px) {{
      .ctrl-row {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    }}
    .ctrl-row .btn {{ min-height: 44px; font-size: 0.78rem; padding: 8px 6px; }}
    /* Modes + gestures grid (stop control lives in section header). */
    .modes-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 10px;
    }}
    @media (max-width: 520px) {{
      .modes-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    }}
    .modes-grid .btn {{
      min-width: 0;
      min-height: 48px;
      font-size: 0.8rem;
      padding: 8px 10px;
      line-height: 1.2;
      text-align: center;
      overflow-wrap: break-word;
      word-break: break-word;
      white-space: normal;
    }}
    /* Narrow / phone: do not lock the whole UI to one viewport height (browser chrome + huge preview hid Control deck). */
    @media (max-width: 880px) {{
      .app {{
        height: auto;
        min-height: 100dvh;
        min-height: 100svh;
        max-height: none;
        overflow-x: hidden;
        overflow-y: visible;
        touch-action: pan-y pinch-zoom;
        -webkit-overflow-scrolling: touch;
      }}
    }}
    /* Portrait phones: stack preview + deck; hard-cap preview band so deck is always reachable. */
    @media (max-width: 880px) and (orientation: portrait) {{
      .layout--workspace {{
        display: flex;
        flex-direction: column;
        flex: 1 1 auto;
        gap: 12px;
        min-height: 0;
        width: 100%;
        max-width: 100%;
      }}
      .cam-card {{
        flex: 0 1 auto;
        width: 100%;
        max-width: 100%;
        min-width: 0;
        overflow: visible;
      }}
      .cam-card .cam-wrap {{
        height: clamp(92px, 28dvh, 200px);
        max-height: min(32dvh, 220px);
        flex: 0 0 auto;
      }}
      .panel {{
        flex: 0 1 auto;
        width: 100%;
        max-width: 100%;
        min-width: 0;
      }}
      .panel__body.controls {{
        max-height: none;
      }}
    }}
    /* Landscape on a small device: keep two columns but let the page scroll and limit preview height. */
    @media (max-width: 880px) and (orientation: landscape) {{
      .layout--workspace {{
        display: grid;
        grid-template-columns: minmax(0, 1.05fr) minmax(200px, 1fr);
        grid-template-rows: minmax(0, 1fr);
        min-height: min(88dvh, 620px);
      }}
      .cam-card, .panel {{
        min-width: 0;
        min-height: 0;
      }}
      .cam-card .cam-wrap {{
        max-height: min(48dvh, 280px);
      }}
      .panel__body.controls {{
        max-height: min(70dvh, 420px);
      }}
    }}
    .mt-sm {{ margin-top: 10px; }}
    .dance-select {{ margin-top: 10px; }}
  </style>
</head>
<body>
  <div class="app">
    <header class="hdr">
      <div class="hdr__brand">
        <div class="hdr__mark" aria-hidden="true">K</div>
        <div class="hdr__titles">
          <h1 class="hdr__title">Kamoun</h1>
          <span class="hdr__sub">Web controller</span>
        </div>
      </div>
      <div class="hdr__meta">
        <span class="chip chip--bat" id="batteryPct" title="Battery">--%</span>
        {reboot_btn}
        <a class="chip chip--link" href="{cam}" target="_blank" rel="noopener noreferrer">Open stream</a>
      </div>
    </header>

    <details class="info">
      <summary>Help &amp; connection</summary>
      <div class="info__body">
        <p class="info__line"><strong>Stream URL</strong> — <a href="{cam}" target="_blank" rel="noopener">{cam}</a></p>
        <p class="info__line"><strong>Movement</strong> — hold Forward / Back / Turn; release to stop. <strong>Emergency</strong> — STOP.</p>
        <p class="info__line"><strong>Voice</strong> — The robot still listens on its <strong>local mic</strong> by default (set <code>KAMOUN_LOCAL_MIC_ENABLE=0</code> for web-only). <strong>Talk</strong> relays your browser mic to the robot speaker; if it is left on with no audio, it auto-releases after <code>KAMOUN_WEB_PTT_STALE_SEC</code> (default 75s). <code>KAMOUN_PTT_RELAY_TO_ROBOT=0</code> = listen-only (robot mic to browser).</p>
        <p class="info__line"><strong>Web answers</strong> — <code>KAMOUN_GOOGLE_CSE_API_KEY</code> + <code>KAMOUN_GOOGLE_CSE_CX</code> enable <strong>Google</strong> (up to <code>KAMOUN_GOOGLE_CSE_MAX_PAGES</code> pages ×10 hits, default 5 pages; <code>KAMOUN_GOOGLE_CSE_MAX_RESULTS</code> default 35; <code>KAMOUN_GOOGLE_CSE_SAFE=off</code>; optional <code>KAMOUN_GOOGLE_GL=us</code>). Few Google hits? <code>KAMOUN_WEB_GOOGLE_DD_MERGE=1</code> (default) adds DuckDuckGo. Page text: <code>KAMOUN_WEB_FETCH_PAGES</code> (default 4). Say &quot;who is …&quot;, &quot;Google …&quot;, or <code>KAMOUN_WEB_SEARCH_FORCE=1</code>.</p>
        <p class="info__line"><strong>Scripts</strong> — <strong>Photos &amp; videos</strong> — <strong>Take picture now</strong> / <strong>Take video now</strong> do not use the script runner; <strong>Stop video</strong> ends recording (MP4 in <code>Videos/</code> with <code>ffmpeg</code>). <code>color_names</code> on stream — <strong>Stop script</strong> when done.</p>
        <p class="info__line"><strong>Battery %</strong> — uses Linux <code>power_supply</code> when present, else SunFounder Robot HAT (<code>robot_hat.utils.get_battery_voltage</code>, <code>ADC</code> on <code>KAMOUN_BATTERY_ADC_CHANNEL</code> default A4, or <code>SunfounderBattery</code>). Tune voltage curve with <code>KAMOUN_BATTERY_V_MIN</code> / <code>KAMOUN_BATTERY_V_MAX</code> (default 6.4 / 8.35 V for 2S). Optional <code>KAMOUN_BATTERY_ADC_DENOM</code> (4095) and <code>KAMOUN_BATTERY_ADC_VMULT</code> (9.9).</p>
        <p class="info__line"><strong>Reboot</strong> — immediate <code>reboot -f</code> / <code>shutdown -r now</code> (direct <code>exec</code> or <code>sudo -n</code> with NOPASSWD). Optional <code>KAMOUN_WEB_REBOOT_SYNC=1</code> calls <code>sync</code> first (slower, flushes SD). Override with <code>KAMOUN_WEB_REBOOT_CMD</code>. Hide with <code>KAMOUN_WEB_REBOOT_ENABLE=0</code>.</p>
        <p class="info__line info__line--last"><strong>Audio</strong> — install <code>ffmpeg</code> on the robot for reliable mic capture; optional <code>KAMOUN_ROBOT_MIC_CHUNK_SEC</code> (e.g. 1.5) for smoother streaming.</p>
      </div>
    </details>

    <div class="layout layout--workspace">
      <section class="card cam-card" aria-label="Live camera">
        <p class="section-title cam-card__title">Live preview</p>
        <div class="cam-wrap">
          <img id="cam" src="{cam}" alt="Live camera" />
          <div class="cam-rec-layer" id="camRecLayer" hidden aria-hidden="true">
            <span class="cam-rec-layer__dot" title="Recording"></span>
          </div>
        </div>
        <div class="cam-toolbar" id="camToolbar" role="toolbar" aria-label="Camera view">
          <button type="button" class="btn btn--ghost btn--sm" data-cam-fit="contain">Fit</button>
          <button type="button" class="btn btn--ghost btn--sm" data-cam-fit="cover">Fill</button>
          <button type="button" class="btn btn--ghost btn--sm" data-cam-fullscreen="1">Full</button>
        </div>
        <div class="cam-slider">
          <label for="camSize">Preview height</label>
          <input id="camSize" type="range" min="22" max="78" step="1" value="36" />
        </div>
      </section>

      <aside class="card panel" aria-label="Robot controls">
        <div class="panel__head">Control deck</div>
        <div class="panel__body controls">
          <section class="control-section" aria-label="Voice and PTT">
            <div class="control-section__head">
              <p class="section-title">Voice</p>
            </div>
            <div class="stack-btns">
              <button type="button" class="btn btn--wide" id="pttBtn">Talk</button>
              <button type="button" class="btn btn--ghost btn--wide" id="cmdBtn">Command mode</button>
            </div>
          </section>
          <section class="control-section" aria-label="Drive and pose">
            <div class="control-section__head">
              <p class="section-title">Drive · hold to move</p>
            </div>
            <div class="grid3">
              <button type="button" class="btn btn--ghost" onclick="send('look_up')">Look up</button>
              <button type="button" class="btn" data-hold="forward">Forward</button>
              <button type="button" class="btn btn--ghost" onclick="send('look_down')">Look down</button>
              <button type="button" class="btn" data-hold="left">Turn left</button>
              <button type="button" class="btn btn--danger" onclick="send('stop')">STOP</button>
              <button type="button" class="btn" data-hold="right">Turn right</button>
              <button type="button" class="btn btn--ghost" onclick="send('sit')">Sit</button>
              <button type="button" class="btn" data-hold="back">Back</button>
              <button type="button" class="btn btn--ghost" onclick="send('stand')">Stand</button>
            </div>
          </section>
          <section class="control-section" aria-label="Behavior modes">
            <div class="control-section__head">
              <p class="section-title">Modes</p>
              <div class="control-section__actions">
                <button type="button" class="btn btn--ghost btn--sm" onclick="send('stop_modes')">Stop modes</button>
              </div>
            </div>
            <div class="modes-grid" role="group" aria-label="Modes and gestures">
              <button type="button" class="btn btn--ghost" onclick="send('follow')">Follow</button>
              <button type="button" class="btn btn--ghost" onclick="send('avoid')">Avoid</button>
              <button type="button" class="btn btn--ghost" onclick="send('salute')">Salute</button>
              <button type="button" class="btn btn--ghost" onclick="send('wave')">Wave L</button>
              <button type="button" class="btn btn--ghost" onclick="send('wave_right')">Wave R</button>
              <button type="button" class="btn btn--ghost" onclick="send('double_wave')">2× Wave</button>
              <button type="button" class="btn btn--ghost" onclick="send('bow')">Bow</button>
              <button type="button" class="btn btn--ghost" onclick="send('curtsy')">Curtsy</button>
              <button type="button" class="btn btn--ghost" onclick="send('celebrate')">Celebrate</button>
              <button type="button" class="btn btn--ghost" onclick="send('peekaboo')">Peekaboo</button>
              <button type="button" class="btn btn--ghost" onclick="send('applause')">Applause</button>
              <button type="button" class="btn btn--ghost" onclick="send('stretch')">Stretch</button>
              <button type="button" class="btn btn--ghost" onclick="send('side_step')">Side step</button>
              <button type="button" class="btn btn--ghost" onclick="send('beckon')">Beckon</button>
            </div>
          </section>
          <section class="control-section" aria-label="Scripts">
            <div class="control-section__head">
              <p class="section-title">Scripts</p>
              <div class="control-section__actions">
                <button type="button" class="btn btn--ghost btn--sm" onclick="send('stop_script')">Stop script</button>
              </div>
            </div>
            <div class="modes-grid" role="group" aria-label="Runnable scripts">{script_buttons}</div>
          </section>
          <section class="control-section media-lib" aria-label="Saved photos and videos">
            <div class="control-section__head">
              <p class="section-title">Photos &amp; videos</p>
            </div>
            <div class="media-lib__toolbar">
              <button type="button" class="btn btn--primary btn--sm" onclick="send('capture_photo')">Take picture now</button>
              <button type="button" class="btn btn--primary btn--sm" id="mediaVideoStartBtn" onclick="send('video_start')">Take video now</button>
              <button type="button" class="btn btn--danger btn--sm" id="mediaVideoStopBtn" onclick="send('video_stop')" disabled>Stop video</button>
              <button type="button" class="btn btn--ghost btn--sm" onclick="loadMediaLibrary()">Refresh list</button>
            </div>
            <div class="media-tabs" role="tablist" aria-label="Media type">
              <button type="button" class="btn btn--ghost btn--sm media-tab active" data-tab="photo" id="mediaTabPhoto">Photos</button>
              <button type="button" class="btn btn--ghost btn--sm media-tab" data-tab="video" id="mediaTabVideo">Videos</button>
            </div>
            <div id="mediaList" class="media-list" role="region" aria-label="File list"></div>
          </section>
          <section class="control-section" aria-label="Dance music">
            <div class="control-section__head">
              <p class="section-title">Dance</p>
              <div class="control-section__actions">
                <button type="button" class="btn btn--ghost btn--sm" onclick="send('stop_modes')">Stop dance</button>
              </div>
            </div>
            <div class="grid2">
              <button type="button" class="btn btn--ghost" onclick="loadDanceTracks()">Load tracks</button>
              <button type="button" class="btn btn--primary" onclick="playSelectedDance()">Play</button>
            </div>
            <select class="input dance-select" id="danceSelect">
              <option value="">No tracks loaded yet</option>
            </select>
          </section>
          <section class="control-section msg-ai" aria-label="Message and status">
            <div class="control-section__head">
              <p class="section-title">Message &amp; AI</p>
            </div>
            <input class="input" id="sayText" type="text" enterkeyhint="send" placeholder="Message Kamoun — Enter to send" />
            <div class="grid3 mt-sm">
              <button type="button" class="btn btn--primary btn--wide" onclick="sendText()">Send to Kamoun</button>
            </div>
            <div id="status" class="status" role="status">Ready.</div>
          </section>
        </div>
      </aside>
    </div>
  </div>
  <script>
    function setCamFit(mode) {{
      const cover = (mode === 'cover');
      const fit = cover ? 'cover' : 'contain';
      const wrap = document.querySelector('.cam-wrap');
      const cam = document.getElementById('cam');
      if (wrap) wrap.classList.toggle('cam-fill', cover);
      document.documentElement.style.setProperty('--cam-object-fit', fit);
      if (cam) {{
        cam.style.objectFit = fit;
        cam.style.objectPosition = 'center';
      }}
      try {{ localStorage.setItem('kamoun_cam_object_fit', fit); }} catch (e) {{}}
    }}
    function toggleFullscreenCam() {{
      const wrap = document.querySelector('.cam-wrap');
      if (!wrap) return;
      const fsEl = document.fullscreenElement || document.webkitFullscreenElement || document.mozFullScreenElement;
      if (!fsEl) {{
        const req = wrap.requestFullscreen
          || wrap.webkitRequestFullscreen
          || wrap.webkitRequestFullScreen
          || wrap.mozRequestFullScreen
          || wrap.msRequestFullscreen;
        if (req) {{
          Promise.resolve(req.call(wrap)).catch(function(err) {{
            const st = document.getElementById('status');
            if (st) st.textContent = 'Fullscreen not allowed: ' + (err && err.message ? err.message : err);
          }});
        }} else {{
          const st = document.getElementById('status');
          if (st) st.textContent = 'Fullscreen not supported in this browser';
        }}
      }} else {{
        const ex = document.exitFullscreen
          || document.webkitExitFullscreen
          || document.webkitCancelFullScreen
          || document.mozCancelFullScreen
          || document.msExitFullscreen;
        if (ex) Promise.resolve(ex.call(document)).catch(function() {{}});
      }}
    }}
    (function wireCamToolbar() {{
      const bar = document.getElementById('camToolbar');
      if (!bar) return;
      bar.addEventListener('click', function(ev) {{
        const btn = ev.target && ev.target.closest ? ev.target.closest('button') : null;
        if (!btn || !bar.contains(btn)) return;
        if (btn.hasAttribute('data-cam-fit')) {{
          ev.preventDefault();
          setCamFit(btn.getAttribute('data-cam-fit') || 'contain');
          return;
        }}
        if (btn.hasAttribute('data-cam-fullscreen')) {{
          ev.preventDefault();
          toggleFullscreenCam();
        }}
      }});
      try {{
        const saved = localStorage.getItem('kamoun_cam_object_fit');
        if (saved === 'cover' || saved === 'contain') setCamFit(saved);
      }} catch (e) {{}}
    }})();
    function _camRowCap() {{
      try {{
        if (window.matchMedia && window.matchMedia('(max-width: 880px) and (orientation: portrait)').matches)
          return 34;
      }} catch (e) {{}}
      return 78;
    }}
    function applyCamPreviewSize(v) {{
      const cap = _camRowCap();
      const n = Math.max(22, Math.min(cap, Number(v) || 36));
      const unit = (typeof CSS !== 'undefined' && CSS.supports && CSS.supports('height', '1dvh')) ? 'dvh' : 'vh';
      document.documentElement.style.setProperty('--cam-row', n + unit);
      try {{
        localStorage.setItem('kamoun_cam_row_dvh', String(n));
      }} catch (e) {{}}
    }}
    (function initCamPreviewSize() {{
      const el = document.getElementById('camSize');
      let v = Number((el && el.value) || 36);
      try {{
        const saved = localStorage.getItem('kamoun_cam_row_dvh');
        if (saved != null && el) {{
          const sn = parseInt(saved, 10);
          if (!Number.isNaN(sn) && sn >= 22 && sn <= 78) {{
            v = sn;
            el.value = String(sn);
          }}
        }}
      }} catch (e) {{}}
      const cap = _camRowCap();
      if (v > cap) {{
        v = cap;
        if (el) el.value = String(v);
      }}
      applyCamPreviewSize(v);
    }})();
    document.getElementById('camSize').addEventListener('input', (e) => {{
      applyCamPreviewSize(e.target.value);
    }});
    (function camPreviewResizeReflow() {{
      let t = null;
      function tick() {{
        t = null;
        const el = document.getElementById('camSize');
        if (el) applyCamPreviewSize(el.value);
      }}
      window.addEventListener('resize', function () {{
        if (t) clearTimeout(t);
        t = setTimeout(tick, 120);
      }});
      try {{
        const m = window.matchMedia && window.matchMedia('(orientation: portrait)');
        if (m) {{
          if (m.addEventListener) m.addEventListener('change', tick);
          else if (m.addListener) m.addListener(tick);
        }}
      }} catch (e) {{}}
    }})();
    async function driveSet(cmd) {{
      try {{
        const r = await fetch('/api/action', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ cmd: 'drive:' + cmd }})
        }});
        const j = await r.json();
        document.getElementById('status').textContent = (j.ok ? 'DRIVE: ' : 'ERR: ') + (j.message || '');
      }} catch (e) {{
        document.getElementById('status').textContent = 'Drive error: ' + e;
      }}
    }}
    async function driveStop() {{
      try {{
        await fetch('/api/action', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ cmd: 'drive_stop' }})
        }});
      }} catch (e) {{}}
    }}
    async function send(cmd) {{
      if (cmd === 'stop') {{
        document.getElementById('status').textContent = 'Sending emergency stop...';
      }}
      try {{
        const r = await fetch('/api/action', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ cmd }})
        }});
        const j = await r.json();
        document.getElementById('status').textContent = (j.ok ? 'OK: ' : 'ERR: ') + (j.message || '');
      }} catch (e) {{
        document.getElementById('status').textContent = 'Network error: ' + e;
      }}
    }}
    let _sayFlashTimer = null;
    /** Green immediately — call as soon as user sends (Enter / button), before network returns. */
    function flashSayGreen(ms) {{
      const inp = document.getElementById('sayText');
      if (!inp) return;
      if (_sayFlashTimer) {{
        clearTimeout(_sayFlashTimer);
        _sayFlashTimer = null;
      }}
      inp.classList.remove('input--err');
      inp.classList.add('input--sent');
      void inp.offsetWidth;
      _sayFlashTimer = setTimeout(() => {{
        inp.classList.remove('input--sent', 'input--err');
        _sayFlashTimer = null;
      }}, ms);
    }}
    function flashSayFieldErr() {{
      const inp = document.getElementById('sayText');
      if (!inp) return;
      if (_sayFlashTimer) {{
        clearTimeout(_sayFlashTimer);
        _sayFlashTimer = null;
      }}
      inp.classList.remove('input--sent');
      inp.classList.add('input--err');
      _sayFlashTimer = setTimeout(() => {{
        inp.classList.remove('input--sent', 'input--err');
        _sayFlashTimer = null;
      }}, 2600);
    }}
    async function sendText() {{
      const inp = document.getElementById('sayText');
      const text = (inp && inp.value || '').trim();
      if (!text) return;
      flashSayGreen(5000);
      document.getElementById('status').textContent = 'Sending…';
      try {{
        const r = await fetch('/api/command', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ text, chat_only: true }})
        }});
        const j = await r.json();
        document.getElementById('status').textContent = (j.ok ? 'Sent — ' : 'Error — ') + (j.message || '');
        if (j.ok) {{
          flashSayGreen(2200);
          setTimeout(() => {{ inp.value = ''; inp.focus(); }}, 120);
        }} else {{
          flashSayFieldErr();
        }}
      }} catch (e) {{
        document.getElementById('status').textContent = 'Network error: ' + e;
        flashSayFieldErr();
      }}
    }}
    document.getElementById('sayText').addEventListener('keydown', (e) => {{
      if (e.key === 'Enter' && !e.shiftKey) {{
        e.preventDefault();
        sendText();
      }}
    }});
    async function loadDanceTracks() {{
      try {{
        const r = await fetch('/api/dance_tracks');
        const j = await r.json();
        const sel = document.getElementById('danceSelect');
        sel.innerHTML = '';
        const arr = j.tracks || [];
        if (!arr.length) {{
          sel.innerHTML = '<option value="">No dance tracks found</option>';
          document.getElementById('status').textContent = 'No dance tracks found';
          return;
        }}
        for (const t of arr) {{
          const op = document.createElement('option');
          op.value = String(t.index);
          op.textContent = t.index + '. ' + t.name;
          sel.appendChild(op);
        }}
        document.getElementById('status').textContent = 'Loaded ' + arr.length + ' dance tracks';
      }} catch (e) {{
        document.getElementById('status').textContent = 'Could not load tracks: ' + e;
      }}
    }}
    async function playSelectedDance() {{
      const sel = document.getElementById('danceSelect');
      const idx = Number(sel.value || 0);
      if (!idx) {{
        document.getElementById('status').textContent = 'Select a dance track first';
        return;
      }}
      try {{
        const r = await fetch('/api/dance_play', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ index: idx }})
        }});
        const j = await r.json();
        document.getElementById('status').textContent = (j.ok ? 'OK: ' : 'ERR: ') + (j.message || '');
      }} catch (e) {{
        document.getElementById('status').textContent = 'Dance play error: ' + e;
      }}
    }}
    async function setPtt(active) {{
      try {{
        await fetch('/api/ptt', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ active }})
        }});
      }} catch (e) {{}}
    }}
    async function setupBrowserPTT() {{
      const pttBtn = document.getElementById('pttBtn');
      const cmdBtn = document.getElementById('cmdBtn');
      let relayWebMicToRobot = false;
      try {{
        const sr = await fetch('/api/ptt_settings');
        const sj = await sr.json();
        if (sj && typeof sj.relay_web_mic_to_robot === 'boolean')
          relayWebMicToRobot = sj.relay_web_mic_to_robot;
      }} catch (e) {{
        relayWebMicToRobot = true;
      }}
      pttBtn.textContent = relayWebMicToRobot
        ? 'Talk'
        : 'Robot mic → your speaker';
      const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      let stream = null;
      let relayRecorder = null;
      let relayActive = false;
      let cmdActive = false;
      let monitorActive = false;
      let monitorAudioCtx = null;
      let monitorPlayAt = 0;
      let recog = null;
      async function ensureMic() {{
        if (stream) return stream;
        stream = await navigator.mediaDevices.getUserMedia({{
          audio: {{
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true
          }}
        }});
        return stream;
      }}
      async function pushAudioBlob(blob) {{
        if (!blob || blob.size <= 0) return;
        const buf = await blob.arrayBuffer();
        const r = await fetch('/api/ptt_audio', {{
          method: 'POST',
          headers: {{ 'Content-Type': blob.type || 'audio/webm' }},
          body: buf
        }});
        const j = await r.json();
        document.getElementById('status').textContent = (j.ok ? 'Talk: ' : 'Talk ERR: ') + (j.message || '');
      }}
      async function relayCycleOnce() {{
        if (!relayActive || !relayWebMicToRobot) return;
        await ensureMic();
        await new Promise((resolve) => {{
          let localRec = null;
          let chunks = [];
          try {{
            try {{
              localRec = new MediaRecorder(stream, {{ mimeType: 'audio/webm' }});
            }} catch (e) {{
              localRec = new MediaRecorder(stream);
            }}
          }} catch (e) {{
            document.getElementById('status').textContent = 'Mic recorder error: ' + e;
            resolve();
            return;
          }}
          relayRecorder = localRec;
          localRec.ondataavailable = (e) => {{
            if (e.data && e.data.size > 0) chunks.push(e.data);
          }};
          localRec.onstop = async () => {{
            try {{
              if (chunks.length > 0) {{
                const blob = new Blob(chunks, {{ type: localRec.mimeType || 'audio/webm' }});
                await pushAudioBlob(blob).catch(() => {{}});
              }}
            }} finally {{
              resolve();
            }}
          }};
          try {{
            localRec.start();
            setTimeout(() => {{
              try {{
                if (localRec && localRec.state !== 'inactive') localRec.stop();
              }} catch (e) {{
                resolve();
              }}
            }}, 900);
          }} catch (e) {{
            document.getElementById('status').textContent = 'Mic start error: ' + e;
            resolve();
          }}
        }});
      }}
      async function startRelayLoop() {{
        while (relayActive) {{
          await relayCycleOnce();
          await new Promise(res => setTimeout(res, 30));
        }}
      }}
      async function startMonitor() {{
        if (monitorActive) return;
        monitorActive = true;
        try {{
          if (!monitorAudioCtx) {{
            monitorAudioCtx = new (window.AudioContext || window.webkitAudioContext)();
          }}
          if (monitorAudioCtx.state === 'suspended') {{
            await monitorAudioCtx.resume();
          }}
          monitorPlayAt = Math.max(monitorAudioCtx.currentTime + 0.08, monitorPlayAt || 0);
        }} catch (e) {{
          monitorActive = false;
          document.getElementById('status').textContent = 'Monitor audio init failed: ' + e;
          return;
        }}
        function pullRobotMicBuf() {{
          return fetch('/api/robot_mic').then(async (r) => {{
            if (!r.ok) {{
              const t = await r.text();
              throw new Error('robot mic unavailable: ' + t);
            }}
            return r.arrayBuffer();
          }});
        }}
        let nextBufPromise = pullRobotMicBuf();
        while (monitorActive) {{
          try {{
            const buf = await nextBufPromise;
            nextBufPromise = pullRobotMicBuf();
            if (buf.byteLength > 88) {{
              try {{
                const audioBuf = await monitorAudioCtx.decodeAudioData(buf.slice(0));
                const src = monitorAudioCtx.createBufferSource();
                const gain = monitorAudioCtx.createGain();
                gain.gain.value = 1.55;
                src.buffer = audioBuf;
                src.connect(gain);
                gain.connect(monitorAudioCtx.destination);
                const t0 = monitorAudioCtx.currentTime + 0.01;
                const when = Math.max(t0, monitorPlayAt);
                src.start(when);
                monitorPlayAt = when + audioBuf.duration;
              }} catch (de) {{
                const blob = new Blob([buf], {{ type: 'audio/wav' }});
                const url = URL.createObjectURL(blob);
                const a = new Audio(url);
                a.volume = 1.0;
                await a.play().catch(() => {{}});
                setTimeout(() => URL.revokeObjectURL(url), 2800);
              }}
              document.getElementById('status').textContent = relayWebMicToRobot
                ? 'Talk + robot mic monitor live'
                : 'Robot mic → your speaker';
            }}
          }} catch (e) {{
            const msg = (e && e.message) ? String(e.message) : String(e);
            document.getElementById('status').textContent = 'Robot mic: ' + msg.slice(0, 120);
            nextBufPromise = pullRobotMicBuf();
            await new Promise(res => setTimeout(res, 160));
          }}
        }}
      }}
      function stopMonitor() {{
        monitorActive = false;
        monitorPlayAt = 0;
      }}
      async function setRelayActive(active) {{
        if (active === relayActive) return;
        relayActive = active;
        if (relayActive) {{
          cmdActive = false;
          cmdBtn.classList.remove('active');
          cmdBtn.textContent = 'Talk To Robot (Command Mode)';
          await setPtt(true);
          pttBtn.classList.add('active');
          pttBtn.textContent = relayWebMicToRobot ? 'Talking… (tap to stop)' : 'Monitor ON (tap to stop)';
          try {{
            if (relayWebMicToRobot) {{
              await ensureMic();
              document.getElementById('status').textContent = 'Talk is on — your voice plays on the robot.';
              startRelayLoop();
            }} else {{
              document.getElementById('status').textContent = 'Robot mic streams to your phone/browser speaker (no browser mic needed).';
            }}
          }} catch (e) {{
            document.getElementById('status').textContent = 'Mic error: ' + e;
          }}
          startMonitor();
        }} else {{
          try {{ if (relayRecorder && relayRecorder.state !== 'inactive') relayRecorder.stop(); }} catch (e) {{}}
          relayRecorder = null;
          pttBtn.classList.remove('active');
          pttBtn.textContent = relayWebMicToRobot
            ? 'Talk'
            : 'Robot mic → your speaker';
          stopMonitor();
          if (!cmdActive) await setPtt(false);
        }}
      }}
      async function setCmdActive(active) {{
        if (active === cmdActive) return;
        if (!SpeechRecognition && active) {{
          document.getElementById('status').textContent = 'Browser speech recognition not supported';
          return;
        }}
        cmdActive = active;
        if (cmdActive) {{
          relayActive = false;
          await setRelayActive(false);
          await setPtt(true);
          cmdBtn.classList.add('active');
          cmdBtn.textContent = 'COMMAND MODE ON (tap to stop)';
          recog = new SpeechRecognition();
          recog.lang = 'en-US';
          recog.interimResults = false;
          recog.continuous = true;
          recog.maxAlternatives = 2;
          recog.onresult = async (ev) => {{
            const i = ev.results.length - 1;
            const txt = (ev.results[i][0] && ev.results[i][0].transcript || '').trim();
            if (!txt) return;
            try {{
              const r = await fetch('/api/command', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json' }},
                body: JSON.stringify({{ text: txt }})
              }});
              const j = await r.json();
              document.getElementById('status').textContent = 'CMD: ' + txt + ' -> ' + (j.ok ? 'OK' : 'ERR');
            }} catch (e) {{
              document.getElementById('status').textContent = 'Command send failed: ' + e;
            }}
          }};
          recog.onerror = () => {{}};
          recog.onend = () => {{
            if (cmdActive) {{
              try {{ recog.start(); }} catch (e) {{}}
            }}
          }};
          try {{ recog.start(); }} catch (e) {{}}
        }} else {{
          try {{ if (recog) recog.stop(); }} catch (e) {{}}
          recog = null;
          cmdBtn.classList.remove('active');
          cmdBtn.textContent = 'Talk To Robot (Command Mode)';
          if (!relayActive) await setPtt(false);
        }}
      }}
      pttBtn.addEventListener('click', async () => {{
        await setRelayActive(!relayActive);
      }});
      cmdBtn.addEventListener('click', async () => {{
        await setCmdActive(!cmdActive);
      }});
    }}
    async function refreshBattery() {{
      const el = document.getElementById('batteryPct');
      if (!el) return;
      try {{
        const r = await fetch('/api/battery', {{ cache: 'no-store' }});
        const j = await r.json();
        el.classList.add('chip--bat');
        if (j && j.ok && typeof j.percent === 'number' && Number.isFinite(j.percent)) {{
          el.textContent = j.percent + '%';
          if (j.percent <= 20) el.classList.add('low');
          else el.classList.remove('low');
          let tip = 'Battery';
          if (j.voltage != null && Number.isFinite(Number(j.voltage))) {{
            tip += ' ~' + Number(j.voltage).toFixed(2) + ' V';
          }}
          if (j.source) tip += ' — ' + j.source;
          el.title = tip;
        }} else {{
          el.textContent = '--%';
          el.classList.remove('low');
          el.title = (j && j.source) ? String(j.source) : 'No battery data (set KAMOUN_BATTERY_V_MIN/MAX if voltage looks wrong)';
        }}
      }} catch (e) {{
        el.textContent = '--%';
        el.classList.add('chip--bat');
        el.classList.remove('low');
        el.title = 'Battery request failed';
      }}
    }}
    refreshBattery();
    setInterval(refreshBattery, 7000);
    (function setupReboot() {{
      const b = document.getElementById('rebootRobotBtn');
      if (!b) return;
      b.addEventListener('click', async () => {{
        if (!confirm('Reboot the robot now? This page will disconnect.')) return;
        b.disabled = true;
        try {{
          const r = await fetch('/api/reboot', {{
            method: 'POST',
            headers: {{ 'Content-Type': 'application/json' }},
            body: '{{}}',
          }});
          const j = await r.json().catch(() => ({{}}));
          if (j && j.ok) {{
            b.textContent = 'Rebooting…';
            const st = document.getElementById('status');
            if (st) st.textContent = j.message || 'Reboot scheduled';
          }} else {{
            b.disabled = false;
            alert((j && j.message) ? j.message : 'Reboot not available');
          }}
        }} catch (e) {{
          b.disabled = false;
          alert('Reboot request failed');
        }}
      }});
    }})();
    let _mediaTab = 'photo';
    let _mediaItems = [];
    function formatBytes(n) {{
      if (n == null || !Number.isFinite(Number(n))) return '';
      const b = Number(n);
      if (b < 1024) return b + ' B';
      if (b < 1048576) return (b / 1024).toFixed(1) + ' KB';
      return (b / 1048576).toFixed(1) + ' MB';
    }}
    function mediaServeUrl(kind, name) {{
      return '/api/media/serve?kind=' + encodeURIComponent(kind) + '&name=' + encodeURIComponent(name);
    }}
    function renderMediaList() {{
      const box = document.getElementById('mediaList');
      if (!box) return;
      const rows = _mediaItems.filter((it) => it.kind === _mediaTab);
      box.textContent = '';
      if (!rows.length) {{
        const empty = document.createElement('div');
        empty.className = 'media-empty';
        empty.textContent = 'No files in this folder yet.';
        box.appendChild(empty);
        return;
      }}
      for (const it of rows) {{
        const row = document.createElement('div');
        row.className = 'media-row';
        const nm = document.createElement('span');
        nm.className = 'media-row__name';
        nm.title = it.name;
        nm.textContent = it.name;
        const meta = document.createElement('span');
        meta.className = 'media-row__meta';
        meta.textContent = formatBytes(it.size);
        const btns = document.createElement('span');
        btns.className = 'media-row__btns';
        const bo = document.createElement('button');
        bo.type = 'button';
        bo.className = 'btn btn--ghost btn--sm';
        bo.textContent = 'Open';
        bo.addEventListener('click', () => {{
          window.open(mediaServeUrl(it.kind, it.name), '_blank', 'noopener,noreferrer');
        }});
        const bd = document.createElement('button');
        bd.type = 'button';
        bd.className = 'btn btn--danger btn--sm';
        bd.textContent = 'Delete';
        bd.addEventListener('click', () => {{ deleteMediaFile(it.kind, it.name); }});
        btns.appendChild(bo);
        btns.appendChild(bd);
        row.appendChild(nm);
        row.appendChild(meta);
        row.appendChild(btns);
        box.appendChild(row);
      }}
    }}
    async function loadMediaLibrary() {{
      const box = document.getElementById('mediaList');
      if (!box) return;
      try {{
        const r = await fetch('/api/media/list', {{ cache: 'no-store' }});
        const j = await r.json();
        _mediaItems = (j && j.items) ? j.items : [];
        renderMediaList();
        const st = document.getElementById('status');
        if (st) st.textContent = 'Media library: ' + _mediaItems.length + ' file(s) total.';
      }} catch (e) {{
        const st = document.getElementById('status');
        if (st) st.textContent = 'Media list failed: ' + e;
      }}
    }}
    async function deleteMediaFile(kind, name) {{
      if (!confirm('Delete ' + name + '?')) return;
      try {{
        const r = await fetch('/api/media/delete', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ kind: kind, name: name }})
        }});
        const j = await r.json();
        const st = document.getElementById('status');
        if (st) st.textContent = (j.ok ? 'OK: ' : 'ERR: ') + (j.message || '');
        if (j.ok) await loadMediaLibrary();
      }} catch (e) {{
        const st = document.getElementById('status');
        if (st) st.textContent = 'Delete failed: ' + e;
      }}
    }}
    (function initMediaLibrary() {{
      const bar = document.querySelector('.media-tabs');
      if (bar) {{
        bar.addEventListener('click', (ev) => {{
          const b = ev.target && ev.target.closest ? ev.target.closest('.media-tab') : null;
          if (!b || !bar.contains(b)) return;
          const t = b.getAttribute('data-tab');
          if (!t) return;
          _mediaTab = t;
          bar.querySelectorAll('.media-tab').forEach((x) => x.classList.toggle('active', x === b));
          renderMediaList();
        }});
      }}
      loadMediaLibrary();
    }})();
    let _prevRec = false;
    async function pollRecStatus() {{
      try {{
        const r = await fetch('/api/rec_status', {{ cache: 'no-store' }});
        const j = await r.json();
        const rec = !!(j && j.recording);
        const layer = document.getElementById('camRecLayer');
        if (layer) layer.hidden = !rec;
        const btnVs = document.getElementById('mediaVideoStartBtn');
        const btnVst = document.getElementById('mediaVideoStopBtn');
        if (btnVs) btnVs.disabled = rec;
        if (btnVst) btnVst.disabled = !rec;
        if (_prevRec && !rec && j && j.last_message) {{
          const st = document.getElementById('status');
          if (st) st.textContent = j.last_message;
          loadMediaLibrary();
        }}
        _prevRec = rec;
      }} catch (e) {{}}
    }}
    pollRecStatus();
    setInterval(pollRecStatus, 850);
    for (const b of document.querySelectorAll('[data-hold]')) {{
      const cmd = b.getAttribute('data-hold');
      const onDown = (e) => {{
        /* Do not preventDefault on touch — it blocks page scroll when the gesture starts on a drive button. */
        if (e.pointerType === 'mouse') e.preventDefault();
        for (const x of document.querySelectorAll('[data-hold]')) x.classList.remove('active');
        b.classList.add('active');
        driveSet(cmd);
      }};
      const onUp = (e) => {{
        if (e.pointerType === 'mouse') e.preventDefault();
        b.classList.remove('active');
        driveStop();
      }};
      b.addEventListener('pointerdown', onDown);
      b.addEventListener('pointerup', onUp);
      b.addEventListener('pointercancel', onUp);
      b.addEventListener('pointerleave', onUp);
      b.addEventListener('contextmenu', (e) => {{ e.preventDefault(); }});
    }}
    setupBrowserPTT();
  </script>
</body>
</html>"""


def _web_reboot_subprocess_shell() -> None:
    """Last-resort reboot: POSIX sh, ``reboot -f`` first, no sleeps (no dependency on fork)."""
    custom = (os.environ.get("KAMOUN_WEB_REBOOT_CMD") or "").strip()
    if custom:
        subprocess.Popen(
            custom,
            shell=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        return
    # ``reboot -f`` first (immediate). No sleeps. Optional ``KAMOUN_WEB_REBOOT_SYNC=1``
    # in the grandchild path runs ``os.sync()`` once before exec (slower, safer on SD).
    script = r"""test -x /sbin/reboot && exec /sbin/reboot -f
test -x /usr/sbin/reboot && exec /usr/sbin/reboot -f
test -x /sbin/shutdown && exec /sbin/shutdown -r now
test -x /usr/sbin/shutdown && exec /usr/sbin/shutdown -r now
test -x /sbin/reboot && exec /sbin/reboot
test -x /usr/sbin/reboot && exec /usr/sbin/reboot
test -x /usr/bin/systemctl && exec /usr/bin/systemctl reboot
test -x /bin/systemctl && exec /bin/systemctl reboot
command -v sudo >/dev/null 2>&1 || exit 1
sudo -n /sbin/reboot -f 2>/dev/null
sudo -n /usr/sbin/reboot -f 2>/dev/null
sudo -n /sbin/shutdown -r now 2>/dev/null
sudo -n /usr/sbin/shutdown -r now 2>/dev/null
sudo -n /sbin/reboot 2>/dev/null
sudo -n /usr/sbin/reboot 2>/dev/null
exit 1
"""
    subprocess.Popen(
        ["/bin/sh", "-c", script],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def _web_reboot_grandchild_exec() -> None:
    """Detached process: optional sync, then exec immediate reboot (Linux)."""
    try:
        os.chdir("/")
    except Exception:
        pass
    if (os.environ.get("KAMOUN_WEB_REBOOT_SYNC") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    ):
        try:
            os.sync()
        except Exception:
            pass
    custom = (os.environ.get("KAMOUN_WEB_REBOOT_CMD") or "").strip()
    if custom:
        try:
            os.execl("/bin/sh", "sh", "-c", custom)
        except Exception as ex:
            gray_print(f"Web reboot custom execl failed: {ex}")
            os._exit(127)

    # Prefer ``reboot -f`` (fast) before graceful ``shutdown`` / plain ``reboot``.
    candidates: List[Tuple[str, List[str]]] = []
    for p in ("/sbin/reboot", "/usr/sbin/reboot"):
        if os.path.isfile(p):
            candidates.append((p, [p, "-f"]))
            candidates.append((p, [p]))
    for p in ("/sbin/shutdown", "/usr/sbin/shutdown"):
        if os.path.isfile(p):
            candidates.append((p, [p, "-r", "now"]))
    for p in ("/usr/bin/systemctl", "/bin/systemctl"):
        if os.path.isfile(p):
            candidates.append((p, [p, "reboot"]))
    sudo = shutil.which("sudo")
    if sudo and os.path.isfile(sudo):
        for p in ("/sbin/reboot", "/usr/sbin/reboot"):
            if os.path.isfile(p):
                candidates.append((sudo, [sudo, "-n", p, "-f"]))
                candidates.append((sudo, [sudo, "-n", p]))
        for p in ("/sbin/shutdown", "/usr/sbin/shutdown"):
            if os.path.isfile(p):
                candidates.append((sudo, [sudo, "-n", p, "-r", "now"]))

    for exe, argv in candidates:
        try:
            os.execv(exe, argv)
        except OSError:
            continue
        except Exception:
            continue
    gray_print("Web reboot: direct exec failed; trying detached /bin/sh chain.")
    try:
        _web_reboot_subprocess_shell()
    except Exception as ex2:
        gray_print(f"Web reboot subprocess fallback failed: {ex2}")
        os._exit(1)
    os._exit(0)


def _web_schedule_host_reboot() -> None:
    """Reboot Linux immediately after HTTP returns: double-fork + exec, else subprocess shell."""

    def _run():
        custom = (os.environ.get("KAMOUN_WEB_REBOOT_CMD") or "").strip()
        if not hasattr(os, "fork"):
            try:
                _web_reboot_subprocess_shell()
            except Exception as ex:
                gray_print(f"Web reboot schedule failed: {ex}")
            return
        try:
            pid = os.fork()
            if pid != 0:
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass
                return
            try:
                os.setsid()
            except Exception:
                pass
            pid2 = os.fork()
            if pid2 != 0:
                os._exit(0)
            _web_reboot_grandchild_exec()
        except OSError as ex:
            gray_print(f"Web reboot fork failed ({ex}); using subprocess only.")
            try:
                if custom:
                    subprocess.Popen(
                        custom,
                        shell=True,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                        close_fds=True,
                    )
                else:
                    _web_reboot_subprocess_shell()
            except Exception as ex2:
                gray_print(f"Web reboot schedule failed: {ex2}")

    threading.Thread(target=_run, daemon=True).start()


def _start_web_control_server():
    global web_ctrl_server, web_ctrl_thread
    if not WEB_CTRL_ENABLE or web_ctrl_server is not None:
        return

    class _WebCtrlHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _reply_json(self, payload: dict, code: int = 200):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            try:
                route = urlparse(self.path).path
                if route in ("/", "/index.html"):
                    body = _web_control_html().encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                    self.send_header("Pragma", "no-cache")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if route == "/api/robot_mic":
                    ok, wav_bytes = _capture_robot_mic_wav(max_sec=ROBOT_MIC_CHUNK_SEC)
                    if not ok or not wav_bytes:
                        self._reply_json({"ok": False, "message": "robot mic unavailable"}, code=503)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(wav_bytes)))
                    self.end_headers()
                    self.wfile.write(wav_bytes)
                    return
                if route == "/api/dance_tracks":
                    tracks = _web_list_dance_tracks()
                    self._reply_json({"ok": True, "tracks": tracks})
                    return
                if route == "/api/battery":
                    st = read_battery_status()
                    self._reply_json(
                        {
                            "ok": bool(st.get("ok")),
                            "percent": st.get("percent"),
                            "voltage": st.get("voltage"),
                            "source": st.get("source") or "",
                        }
                    )
                    return
                if route == "/api/rec_status":
                    with web_rec_lock:
                        self._reply_json(
                            {
                                "ok": True,
                                "recording": bool(web_recording_active),
                                "event_id": int(web_recording_event_id),
                                "last_message": web_last_recording_message or "",
                            }
                        )
                    return
                if route == "/api/media/list":
                    self._reply_json(_web_media_list_json())
                    return
                if route == "/api/media/serve":
                    q = parse_qs(urlparse(self.path).query or "")
                    kind = (q.get("kind", [""])[0] or "").strip().lower()
                    name = (q.get("name", [""])[0] or "").strip()
                    if kind not in ("photo", "video") or not name:
                        self._reply_json({"ok": False, "message": "need kind=photo|video and name"}, code=400)
                        return
                    pics_dir, vids_dir = _web_media_dirs()
                    folder = pics_dir if kind == "photo" else vids_dir
                    full = _web_media_safe_file(folder, name)
                    if not full or not os.path.isfile(full):
                        self.send_response(404)
                        self.end_headers()
                        return
                    ext = os.path.splitext(full.lower())[1]
                    if (kind == "photo" and ext not in _PHOTO_EXT) or (kind == "video" and ext not in _VIDEO_EXT):
                        self.send_response(403)
                        self.end_headers()
                        return
                    try:
                        with open(full, "rb") as fh:
                            blob = fh.read()
                    except OSError:
                        self.send_response(500)
                        self.end_headers()
                        return
                    ctype = _web_media_mime(full)
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(blob)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(blob)
                    return
                if route == "/api/ptt_settings":
                    self._reply_json(
                        {
                            "ok": True,
                            "relay_web_mic_to_robot": PTT_RELAY_TO_ROBOT,
                        }
                    )
                    return
                self.send_response(404)
                self.end_headers()
            except Exception as ex:
                err = f"Web GET error: {ex}"
                gray_print(err)
                body = err.encode("utf-8", errors="replace")
                self.send_response(500)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        def do_POST(self):
            route = urlparse(self.path).path
            if route not in (
                "/api/action",
                "/api/command",
                "/api/ptt",
                "/api/ptt_audio",
                "/api/dance_play",
                "/api/capture_photo",
                "/api/media/delete",
                "/api/video_record_start",
                "/api/video_record_stop",
                "/api/reboot",
            ):
                self.send_response(404)
                self.end_headers()
                return
            try:
                n = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(max(0, n))
                if route == "/api/dance_play":
                    data = json.loads(raw.decode("utf-8") or "{}")
                    idx = int(data.get("index", 0))
                    ok, msg = _web_play_dance_track(idx)
                    self._reply_json({"ok": ok, "message": msg})
                    return
                if route == "/api/ptt_audio":
                    ct = self.headers.get("Content-Type", "")
                    ok, msg = _play_web_audio_blob(raw, ct)
                    self._reply_json({"ok": ok, "message": msg})
                    return
                if route == "/api/capture_photo":
                    ok, msg = _capture_photo_now()
                    self._reply_json({"ok": ok, "message": msg})
                    return
                if route == "/api/video_record_start":
                    ok, msg = _web_video_record_start()
                    self._reply_json({"ok": ok, "message": msg})
                    return
                if route == "/api/video_record_stop":
                    ok, msg = _web_video_record_stop()
                    self._reply_json({"ok": ok, "message": msg})
                    return
                if route == "/api/media/delete":
                    data = json.loads(raw.decode("utf-8") or "{}")
                    ok, msg = _web_media_delete(str(data.get("kind", "")), str(data.get("name", "")))
                    self._reply_json({"ok": ok, "message": msg})
                    return
                if route == "/api/reboot":
                    if not WEB_REBOOT_ENABLE:
                        self._reply_json(
                            {"ok": False, "message": "reboot disabled (KAMOUN_WEB_REBOOT_ENABLE=0)"},
                            code=403,
                        )
                        return
                    self._reply_json({"ok": True, "message": "Rebooting now"})
                    self.wfile.flush()
                    _web_schedule_host_reboot()
                    return
                data = json.loads(raw.decode("utf-8") or "{}")
                if route == "/api/action":
                    cmd = str(data.get("cmd", "")).strip()
                    ok, msg = _web_apply_command(cmd)
                    self._reply_json({"ok": ok, "message": msg, "cmd": cmd})
                    return
                if route == "/api/ptt":
                    active = bool(data.get("active", False))
                    global web_ptt_last_activity
                    if active:
                        web_ptt_active_evt.set()
                        web_ptt_last_activity = time.monotonic()
                    else:
                        web_ptt_active_evt.clear()
                        web_ptt_last_activity = 0.0
                        # If web PTT is released and local mic was disabled by a crash,
                        # keep it disabled until restart to avoid ALSA hard abort loops.
                    self._reply_json({"ok": True, "message": "ptt on" if active else "ptt off"})
                    return
                text = str(data.get("text", "")).strip()
                chat_only = bool(data.get("chat_only", False))
                ok, msg = _run_text_command(text, source="web", mode_commands=not chat_only)
                self._reply_json({"ok": ok, "message": msg})
            except Exception as ex:
                self._reply_json({"ok": False, "message": f"request error: {ex}"}, code=500)

    try:
        web_ctrl_server = ThreadingHTTPServer((WEB_CTRL_HOST, WEB_CTRL_PORT), _WebCtrlHandler)
    except Exception as e:
        gray_print(f"Web controller start failed: {e}")
        web_ctrl_server = None
        return
    web_ctrl_thread = threading.Thread(target=web_ctrl_server.serve_forever, daemon=True)
    web_ctrl_thread.start()
    cam_hint = WEB_CAM_URL
    if with_img and CAMERA_STARTED:
        try:
            cam_hint = f"http://{Vilib.ip}:9000/mjpg"
        except Exception:
            cam_hint = WEB_CAM_URL
    gray_print("Web display on:")
    gray_print(f"      {cam_hint}")
    gray_print("Starting web streaming ...")
    gray_print(f"Web control ready: http://{WEB_CTRL_HOST}:{WEB_CTRL_PORT} (camera: {WEB_CAM_URL})")
    gray_print(
        f"Web Talk: relay browser mic → robot speaker = {'ON' if PTT_RELAY_TO_ROBOT else 'OFF'} "
        f"(KAMOUN_PTT_RELAY_TO_ROBOT). Local robot mic listens too unless KAMOUN_LOCAL_MIC_ENABLE=0 "
        f"or web Talk is held (idle { (os.environ.get('KAMOUN_WEB_PTT_STALE_SEC') or '75').strip() }s → auto-off)."
    )
    if not shutil.which("ffmpeg"):
        gray_print(
            "Robot mic in browser: install `ffmpeg` on the robot for reliable capture "
            "(apt install ffmpeg)."
        )
    try:
        from kamoun_sound_paths import play_sound_notify

        play_sound_notify(music, "connected.mp3", volume=82)
    except Exception:
        pass


def main():
    global speech_loaded, action_status, actions_to_be_done, tts_file, _voice_listen_count, _tts_skip_pending_actions
    with robot_move_lock:
        my_spider.do_action('sit', speed=60)
        my_spider.do_action('stand', speed=60)
    speak_thread.start()
    action_thread.start()
    _start_web_control_server()
    # Intro: no standby fidgets (action_status=think), stand, speak, wave, then still until you talk.
    try:
        with action_lock:
            action_status = 'think'
        with robot_move_lock:
            my_spider.do_action('stand', speed=pose_speed())
        intro_text = "Hi, I'm Kamoun and ready to assist you."
        _time_i = time.strftime("%y-%m-%d_%H-%M-%S", time.localtime())
        _tts_f_i = f"./tts/{_time_i}_raw.wav"
        _ok = claude.text_to_speech(intro_text, _tts_f_i, TTS_VOICE, response_format='wav')
        if _ok:
            tts_file = f"./tts/{_time_i}_{VOLUME_DB}dB.wav"
            _ok = sox_volume(_tts_f_i, tts_file, VOLUME_DB)
        if _ok:
            _tts_skip_pending_actions = False
            with speech_lock:
                speech_loaded = True
            # Intro should play fully; do not let barge-in/noise cut it off.
            _wait_speech_with_barge_in(allow_barge=False)
            try:
                if not _tts_skip_pending_actions:
                    dispatch_actions([{"action": "wave_hand"}], my_spider)
            except Exception:
                pass
            _tts_skip_pending_actions = False
    except Exception:
        pass
    finally:
        with action_lock:
            action_status = 'standby'
    history = []
    audio_error_streak = 0
    mic_disabled_notice_printed = False
    while True:
        try:
            if input_mode == 'voice':
                if not LOCAL_MIC_ENABLE:
                    if not mic_disabled_notice_printed:
                        gray_print(
                            "Local mic is disabled (KAMOUN_LOCAL_MIC_ENABLE=0). "
                            "Use web Talk controls."
                        )
                        mic_disabled_notice_printed = True
                    time.sleep(0.25)
                    continue
                if local_mic_disabled_evt.is_set():
                    if not mic_disabled_notice_printed:
                        gray_print(
                            "Local mic disabled after ALSA/PortAudio crash. "
                            "Use Web Talk buttons now, or restart app to re-enable local mic."
                        )
                        mic_disabled_notice_printed = True
                    time.sleep(0.25)
                    continue
                _web_ptt_release_if_stale()
                if web_ptt_active_evt.is_set():
                    time.sleep(0.08)
                    continue
                with robot_move_lock:
                    if AUTO_STAND_BEFORE_LISTEN:
                        my_spider.do_action('stand', speed=60)
                gray_print("listening ...")
                with action_lock:
                    action_status = 'standby'
                _st = time.time()
                _result = None
                _n_att = 1 + max(0, int(VOICE_STT_RETRIES))
                for _vattempt in range(_n_att):
                    if _vattempt > 0:
                        gray_print("no speech heard — listening again, speak a bit closer or louder")
                    _stderr_back = redirect_error_2_null()
                    with sr.Microphone(chunk_size=4096) as source:
                        cancel_redirect_error(_stderr_back)
                        global _voice_listen_count
                        _voice_listen_count += 1
                        if VOICE_RECAL_EVERY <= 1 or (_voice_listen_count % VOICE_RECAL_EVERY) == 1:
                            recognizer.adjust_for_ambient_noise(
                                source, duration=min(0.28, max(0.08, VOICE_AMBIENT_SEC))
                            )
                        _plim = VOICE_PHRASE_MAX_SEC + (4 if _vattempt > 0 else 0)
                        try:
                            audio = recognizer.listen(
                                source,
                                timeout=VOICE_LISTEN_TIMEOUT + (_vattempt * 2),
                                phrase_time_limit=_plim,
                            )
                        except sr.WaitTimeoutError:
                            continue
                    _result = _stt_best_effort_text(audio)
                    if _result and str(_result).strip():
                        break
                gray_print(f"stt takes: {time.time() - _st:.3f} s")
                if not _result or (isinstance(_result, str) and not str(_result).strip()):
                    gray_print("No speech recognized. Try speaking closer, reduce background noise, or raise VOICE_STT_RETRIES.")
                    print()
                    continue
                if _is_wake_word(_result):
                    tts_text = WAKE_TTS_QUICK
                    _tts_status = False
                    st = time.time()
                    _time = time.strftime("%y-%m-%d_%H-%M-%S", time.localtime())
                    _tts_f = f"./tts/{_time}_raw.wav"
                    _tts_status = claude.text_to_speech(tts_text, _tts_f, TTS_VOICE, response_format='wav')
                    if _tts_status:
                        tts_file = f"./tts/{_time}_{VOLUME_DB}dB.wav"
                        _tts_status = sox_volume(_tts_f, tts_file, VOLUME_DB)
                    gray_print(f'tts takes: {time.time() - st:.3f} s')
                    if _tts_status:
                        _tts_skip_pending_actions = False
                        with speech_lock:
                            speech_loaded = True
                    if _tts_status:
                        _wait_speech_with_barge_in()
                    # Fast wake: no wave (saves time); one short LED pulse
                    try:
                        led.off()
                        time.sleep(0.04)
                        led.on()
                    except Exception:
                        pass
                    # Follow-up: shorter ambient calibration for snappier hand-off
                    try:
                        gray_print("listening for follow-up ...")
                        with sr.Microphone(chunk_size=4096) as source:
                            recognizer.adjust_for_ambient_noise(
                                source, duration=min(0.24, max(0.07, VOICE_FOLLOW_AMBIENT_SEC))
                            )
                            audio2 = recognizer.listen(
                                source,
                                timeout=max(6, VOICE_LISTEN_TIMEOUT),
                                phrase_time_limit=max(8, min(VOICE_FOLLOW_PHRASE_MAX, 25)),
                            )
                        st2 = time.time()
                        followup = _stt_best_effort_text(audio2)
                        gray_print(f"stt (follow-up) takes: {time.time() - st2:.3f} s")
                        if followup and not _is_wake_word(followup):
                            _result = followup
                        else:
                            # no valid follow-up, restart loop
                            print()
                            continue
                    except Exception:
                        # timeout or error -> restart loop
                        print()
                        continue
            elif input_mode == 'keyboard':
                with robot_move_lock:
                    if AUTO_STAND_BEFORE_LISTEN:
                        my_spider.do_action('stand', speed=60)
                with action_lock:
                    action_status = 'standby'
                _result = input(f'input: ').encode(sys.stdin.encoding).decode('utf-8')
                if not _result:
                    print()
                    continue
                _result = web_lookup.fix_common_stt_mishearings(_result)
                # Wake word in keyboard mode: respond immediately without sending to model
                if _is_wake_word(_result):
                    tts_text = WAKE_TTS_QUICK
                    _tts_status = False
                    st = time.time()
                    _time = time.strftime("%y-%m-%d_%H-%M-%S", time.localtime())
                    _tts_f = f"./tts/{_time}_raw.wav"
                    _tts_status = claude.text_to_speech(tts_text, _tts_f, TTS_VOICE, response_format='wav')
                    if _tts_status:
                        tts_file = f"./tts/{_time}_{VOLUME_DB}dB.wav"
                        _tts_status = sox_volume(_tts_f, tts_file, VOLUME_DB)
                    gray_print(f'tts takes: {time.time() - st:.3f} s')
                    if _tts_status:
                        _tts_skip_pending_actions = False
                        with speech_lock:
                            speech_loaded = True
                    if _tts_status:
                        _wait_speech_with_barge_in()
                    try:
                        led.off()
                        time.sleep(0.04)
                        led.on()
                    except Exception:
                        pass
                    continue
            else:
                raise ValueError("Invalid input mode")
            if _is_global_stop_command(_result):
                _global_stop_hardware()
                gray_print("Stopped — motion, dance, and speech.")
                print()
                continue
            # New command arrived after a stop: allow action execution again.
            emergency_stop_evt.clear()
            if _try_mode_commands(_result):
                if KAMOUN_MODE_IN_HISTORY and isinstance(_result, str) and _result.strip():
                    history.append({"role": "user", "content": _result.strip()})
                    history.append(
                        {
                            "role": "assistant",
                            "content": "Understood — I used your voice command on the robot (hardware / mode on this device).",
                        }
                    )
                print()
                continue
            speech_cancel_evt.clear()
            _result = web_lookup.augment_user_message_with_web(_result)
            if STOP_BG_ON_CHAT:
                _stop_background_behaviors()
            # ChatGPT with or without image (only include image if explicitly requested)
            st = time.time()
            with action_lock:
                action_status = 'think'
            math_help = _is_math_help_request(_result)
            wants_vision = _is_vision_request(_result) or math_help
            # If the user intent needs vision but camera isn't up, try to start it on-demand
            if wants_vision and not CAMERA_STARTED:
                _ensure_camera_started()
            use_vision = (with_img or CAMERA_STARTED) and wants_vision
            if use_vision:
                # Optional short TTS before capture (off by default for lower latency to answer)
                if VISION_CONFIRM_TTS:
                    try:
                        confirm_text = "Let me take a look."
                        _tts_status = False
                        _timec = time.strftime("%y-%m-%d_%H-%M-%S", time.localtime())
                        _tts_fc = f"./tts/{_timec}_raw.wav"
                        _tts_status = claude.text_to_speech(confirm_text, _tts_fc, TTS_VOICE, response_format='wav')
                        if _tts_status:
                            tts_out = f"./tts/{_timec}_{VOLUME_DB}dB.wav"
                            _tts_status = sox_volume(_tts_fc, tts_out, VOLUME_DB)
                        if _tts_status:
                            _tts_skip_pending_actions = False
                            with speech_lock:
                                tts_file = tts_out
                                speech_loaded = True
                        if _tts_status:
                            _wait_speech_with_barge_in()
                    except Exception:
                        pass
                # Small look up gesture to signal visual attention
                try:
                    dispatch_actions([{"action": "look_up"}], my_spider)
                except Exception:
                    pass
                img_path = './img_input.jpg'
                if _capture_image(img_path):
                    # If user asked for help with math, bias the prompt to detect paper and solve
                    _prompt = _result
                    if math_help:
                        _prompt = (
                            _result
                            + "\n\nINSTRUCTION: If the image contains a sheet of paper, worksheet, chalkboard, screen, or handwritten/printed math, "
                              "carefully read the problem(s), transcribe them if needed, and solve step-by-step. "
                              "Show brief reasoning and final answer(s). If multiple questions are visible, answer each succinctly. "
                              "If nothing math-related is visible, say so briefly."
                        )
                    response = claude.dialogue_with_img(_prompt, img_path, history=history)
                else:
                    # Fallback to text-only if camera frame not available
                    response = claude.dialogue(_result, history=history)
            else:
                response = claude.dialogue(_result, history=history)
            gray_print(f'chat takes: {time.time() - st:.3f} s')
            answer = response.get('answer', '')
            actions = response.get('actions', [])
            # Add to conversation history
            history.append({"role": "user", "content": _result})
            history.append({"role": "assistant", "content": answer})
            # If the assistant introduces itself, add a wave_hand action
            intro_phrases = [
                'i am kamoun',
                'my name is kamoun',
                'i am your assistant',
                'i am a robot',
                'i am kamoun the robot',
                'i am your robot',
                'i am an ai assistant',
                'i am an ai robot',
                'i am your ai assistant',
                'i am your ai robot',
            ]
            if any(phrase in answer.lower() for phrase in intro_phrases):
                if not any(a.get('action') == 'wave_hand' for a in actions if isinstance(a, dict)):
                    actions = [{"action": "wave_hand"}] + actions
            # Optional: prepend nod/shake from assistant tone (off by default — only model JSON actions).
            if ENABLE_SENTIMENT_GESTURES:
                try:
                    sentiment = _infer_sentiment(answer)
                    act = _sentiment_to_action(sentiment) if sentiment else None
                    if act and not any(isinstance(a, dict) and a.get('action') == act for a in actions):
                        actions = [{"action": act}] + actions
                except Exception:
                    pass
            # TTS the assistant's reply/description
            _tts_status = False
            if answer:
                st = time.time()
                _time = time.strftime("%y-%m-%d_%H-%M-%S", time.localtime())
                _tts_f = f"./tts/{_time}_raw.wav"
                _tts_status = claude.text_to_speech(answer, _tts_f, TTS_VOICE, response_format='wav')
                if _tts_status:
                    tts_file = f"./tts/{_time}_{VOLUME_DB}dB.wav"
                    _tts_status = sox_volume(_tts_f, tts_file, VOLUME_DB)
                gray_print(f'tts takes: {time.time() - st:.3f} s')
            # Speak first, then do actions
            if _tts_status:
                _tts_skip_pending_actions = False
                with speech_lock:
                    speech_loaded = True
                _wait_speech_with_barge_in()
                if _tts_skip_pending_actions:
                    gray_print("(stopped — skipping moves for this reply)")
                    _tts_skip_pending_actions = False
                else:
                    dispatch_actions(actions, my_spider)
            else:
                # no TTS or failure -> perform actions immediately
                dispatch_actions(actions, my_spider)
            print()
            audio_error_streak = 0
            mic_disabled_notice_printed = False
        except Exception as e:
            print(f'Error in main loop: {e}')
            if _is_audio_stream_error(e):
                audio_error_streak += 1
                if _is_fatal_audio_crash(e) and audio_error_streak >= 1:
                    local_mic_disabled_evt.set()
                    gray_print(
                        "Fatal microphone driver failure detected. "
                        "Local mic is paused to prevent process abort; web control stays active."
                    )
                    time.sleep(0.6)
                    continue
                backoff = min(2.2, 0.5 + (audio_error_streak * 0.25))
                gray_print(f"Audio input error detected — recovering microphone (attempt {audio_error_streak}) ...")
                _recover_audio_input(delay_sec=backoff)
                continue
            audio_error_streak = 0

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print(f"\033[31mERROR: {e}\033[m")
    finally:
        try:
            if web_ctrl_server is not None:
                web_ctrl_server.shutdown()
                web_ctrl_server.server_close()
        except Exception:
            pass
        web_ptt_active_evt.clear()
        web_drive_stop_evt.set()
        with web_drive_lock:
            web_drive_cmd = None
        _stop_web_script()
        _stop_background_behaviors()
        if with_img:
            try:
                Vilib.camera_close()
            except Exception:
                pass
        with robot_move_lock:
            my_spider.do_action('sit', speed=60)

