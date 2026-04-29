import os
import re
import json
import base64
import mimetypes
import shutil
import subprocess

import speech_recognition as sr

try:
    import anthropic
except ImportError:  # pragma: no cover
    anthropic = None  # type: ignore


def _claude_text(response) -> str:
    for block in getattr(response, "content", []) or []:
        if hasattr(block, "text") and block.text:
            return block.text
        if isinstance(block, dict) and block.get("type") == "text":
            return block.get("text") or ""
    return ""


def _media_type_for_image(path: str) -> str:
    mt, _ = mimetypes.guess_type(path)
    if mt in ("image/jpeg", "image/png", "image/gif", "image/webp"):
        return mt
    pl = (path or "").lower()
    if pl.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if pl.endswith(".png"):
        return "image/png"
    if pl.endswith(".gif"):
        return "image/gif"
    if pl.endswith(".webp"):
        return "image/webp"
    return "image/jpeg"


def _gtts_lang_from_voice(voice: str) -> str:
    v = (voice or "en").lower()
    if v in ("coral", "sage", "shimmer", "zh") or "zh" in v or "chinese" in v:
        return "zh"
    return "en"


def _detect_reply_lang_code(text: str) -> str:
    """
    ISO 639-1-ish code for TTS when ``TTS_LANG`` is not set: infer from reply text so the robot
    can speak French/Spanish/etc. when the model answered in that language (or after the user asked).
    Optional: ``pip install langdetect`` for better accuracy. ``KAMOUN_TTS_DETECT_LANG=0`` skips detection (use ``en``).
    """
    if not text or not str(text).strip():
        return "en"
    if (os.environ.get("KAMOUN_TTS_DETECT_LANG") or "1").strip().lower() in ("0", "false", "no", "off"):
        return "en"
    sample = str(text).strip()[:2400]
    try:
        from langdetect import detect  # type: ignore

        c = detect(sample)
        if c and isinstance(c, str) and len(c) >= 2:
            return c[:2].lower()
    except Exception:
        pass
    # Script hints when langdetect is missing or unsure
    for ch in sample[:1200]:
        o = ord(ch)
        if 0x3040 <= o <= 0x30FF or 0x31F0 <= o <= 0x31FF:
            return "ja"
        if 0xAC00 <= o <= 0xD7AF:
            return "ko"
        if 0x4E00 <= o <= 0x9FFF:
            return "zh"
        if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F:
            return "ar"
        if 0x0400 <= o <= 0x04FF:
            return "ru"
        if 0x0590 <= o <= 0x05FF:
            return "he"
    return "en"


def _edge_neural_voice_for_lang(lang: str, want_male: bool) -> str:
    """Pick an Edge neural voice for a BCP-ish language code (e.g. fr, en, zh)."""
    lc = (lang or "en").lower().strip()
    if len(lc) > 2 and lc[2] in "-_":
        lc = lc[:2]
    if lc.startswith("zh"):
        return "zh-CN-YunjianNeural" if want_male else "zh-CN-XiaoxiaoNeural"
    male_map = {
        "fr": "fr-FR-HenriNeural",
        "es": "es-ES-AlvaroNeural",
        "de": "de-DE-ConradNeural",
        "it": "it-IT-DiegoNeural",
        "pt": "pt-BR-AntonioNeural",
        "ja": "ja-JP-KeitaNeural",
        "ko": "ko-KR-InJoonNeural",
        "ar": "ar-SA-HamedNeural",
        "ru": "ru-RU-DmitryNeural",
        "hi": "hi-IN-MadhurNeural",
        "pl": "pl-PL-MarekNeural",
        "nl": "nl-NL-MaartenNeural",
        "tr": "tr-TR-AhmetNeural",
        "sv": "sv-SE-MattiasNeural",
    }
    female_map = {
        "fr": "fr-FR-DeniseNeural",
        "es": "es-ES-ElviraNeural",
        "de": "de-DE-KatjaNeural",
        "it": "it-IT-ElsaNeural",
        "pt": "pt-BR-FranciscaNeural",
        "ja": "ja-JP-NanamiNeural",
        "ko": "ko-KR-SunHiNeural",
        "ar": "ar-SA-ZariyahNeural",
        "ru": "ru-RU-SvetlanaNeural",
        "hi": "hi-IN-SwaraNeural",
        "pl": "pl-PL-ZofiaNeural",
        "nl": "nl-NL-FennaNeural",
        "tr": "tr-TR-EmelNeural",
        "sv": "sv-SE-SofieNeural",
    }
    m = male_map if want_male else female_map
    if lc in m:
        return m[lc]
    use_ml = (os.environ.get("KAMOUN_TTS_MULTILINGUAL") or "1").strip().lower() not in ("0", "false", "no", "off")
    if use_ml:
        return "en-US-AndrewMultilingualNeural" if want_male else "en-US-AvaMultilingualNeural"
    return "en-US-ChristopherNeural" if want_male else "en-US-JennyNeural"


def _tts_robot_name_for_speech(text: str) -> str:
    """
    Spoken name should sound like **Kaah-moon** (KAAH + MOON), not \"kmawn\".
    Default replaces Kamoun/kamoon with \"Kaahmoon\" for edge/gTTS. Screen text stays Kamoun.
    Exact spelling only: export KAMOUN_SPEAK_AS=Kamoun
    Other hint: export KAMOUN_SPEAK_AS=\"Kaah moon\"
    """
    if not text:
        return text
    sub = (os.environ.get("KAMOUN_SPEAK_AS") or "Kaahmoon").strip()
    if not sub or sub.casefold() == "kamoun":
        return text
    t = re.sub(r"(?i)\bkamoun\b", sub, text)
    return re.sub(r"(?i)\bkamoon\b", sub, t)


def _default_edge_voice_id(voice: str, lang: str) -> str:
    """
    Neural TTS — male is default. gpt_spider uses TTS_VOICE = \"male\".
    If you still hear a female: you were probably on the gTTS fallback (no gender) — run: pip install edge-tts; sudo apt install -y ffmpeg
    For a custom *male* override only: TTS_ALLOW_ENV_VOICE=1 and TTS_EDGE_VOICE=en-US-BrianNeural
    """
    v = (voice or "").lower().strip()
    want_male = v in (
        "male", "guy", "man", "m", "dude", "bro", "he", "boy", "sir", "echo",
    )
    female_intent = "female" in v or v in ("nova", "shimmer", "coral", "f", "alloy", "fable", "onyx")
    env_voice = (os.environ.get("TTS_EDGE_VOICE") or "").strip()
    allow_env = os.environ.get("TTS_ALLOW_ENV_VOICE", "").strip() == "1"
    if env_voice and (allow_env or not want_male):
        return env_voice
    if env_voice and want_male and not allow_env:
        return _edge_neural_voice_for_lang(lang, True)
    if female_intent:
        return _edge_neural_voice_for_lang(lang, False)
    return _edge_neural_voice_for_lang(lang, want_male)


def _mp3_to_wav_output(tmp_mp3: str, out_wav: str) -> bool:
    """Decode MP3 to PCM WAV in a temp file, then copy to `out_wav` (avoids /tts write issues for tools)."""
    if not out_wav or not tmp_mp3 or not os.path.isfile(tmp_mp3):
        return False
    import tempfile

    out_abs = os.path.abspath(out_wav)
    fd, temp_wav = tempfile.mkstemp(suffix=".wav", prefix="tts_")
    os.close(fd)
    try:
        if not _mp3_to_wav_from_gtts(tmp_mp3, temp_wav):
            return False
        shutil.copyfile(temp_wav, out_abs)
        return os.path.isfile(out_abs) and os.path.getsize(out_abs) > 0
    finally:
        try:
            os.unlink(temp_wav)
        except OSError:
            pass


def _mp3_to_wav_from_gtts(in_mp3: str, out_wav: str) -> bool:
    """
    gTTS/edge output MP3. Raspberry Pi SoX is often built without MP3. Try ffmpeg, then mpg123, then sox.
    `out_wav` must be on a writable filesystem (e.g. temp); caller copies to ./tts/ if needed.
    """
    if not in_mp3 or not os.path.isfile(in_mp3):
        return False
    ff = shutil.which("ffmpeg")
    if ff:
        try:
            p = subprocess.run(
                [ff, "-y", "-i", in_mp3, "-ac", "1", "-ar", "22050", out_wav],
                capture_output=True,
                timeout=90,
            )
            if p.returncode == 0 and os.path.isfile(out_wav) and os.path.getsize(out_wav) > 0:
                return True
            err = (p.stderr or b"").decode("utf-8", errors="replace")
            if err.strip():
                print(f"TTS: ffmpeg: {err.strip()[:400]}")
        except (OSError, subprocess.SubprocessError) as e:
            print(f"TTS: ffmpeg MP3->WAV: {e}")
    mpg = shutil.which("mpg123")
    if mpg:
        try:
            p = subprocess.run(
                [mpg, "-q", "-w", out_wav, in_mp3],
                capture_output=True,
                timeout=90,
            )
            if p.returncode == 0 and os.path.isfile(out_wav) and os.path.getsize(out_wav) > 0:
                return True
        except (OSError, subprocess.SubprocessError) as e:
            print(f"TTS: mpg123 MP3->WAV: {e}")
    try:
        import sox

        r = sox.Transformer()
        r.build(in_mp3, out_wav)
        if os.path.isfile(out_wav) and os.path.getsize(out_wav) > 0:
            return True
    except Exception as e:
        print(f"TTS: sox MP3->WAV: {e}")
    return False


def _edge_tts_to_mp3(text: str, tmp_mp3: str, voice: str) -> bool:
    """Microsoft Edge neural TTS: male voice, natural-ish rate (TTS_EDGE_RATE, default +15%)."""
    try:
        import asyncio
        import edge_tts
    except ImportError:
        return False
    env_lang = (os.environ.get("TTS_LANG") or "").strip()
    if env_lang:
        lang = env_lang.split("-")[0].lower()[:8] or "en"
    else:
        lang = _detect_reply_lang_code(text) or _gtts_lang_from_voice(voice) or "en"
    voice_id = _default_edge_voice_id(voice, lang)
    # +0% = stock speed. +15–25% = snappier (default for faster replies). +50%+ = too fast.
    rate = os.environ.get("TTS_EDGE_RATE", "+20%").strip() or "+20%"
    pitch = os.environ.get("TTS_EDGE_PITCH", "+0Hz").strip() or "+0Hz"

    async def _run():
        com = edge_tts.Communicate(text, voice_id, rate=rate, pitch=pitch)
        await com.save(tmp_mp3)

    try:
        asyncio.run(_run())
    except Exception as e:
        print(f"TTS (edge-tts): {e}")
        return False
    return os.path.isfile(tmp_mp3) and os.path.getsize(tmp_mp3) > 0


# When users ask who built Kamoun — always this answer (system prompt enforces it).
KAMOUN_CREATOR_INSTRUCTION = (
    "FACT: Your creator is Rafik Tartour. If the user asks who created you, who built you, who made you, "
    "who programmed you, who your developer is, or similar, answer clearly and briefly — e.g. "
    "\"Rafik Tartour made me\" or \"I'm Kamoun; Rafik Tartour built me.\" "
    "Do not name anyone else as your creator unless the user is clearly joking; then stay brief."
)

KAMOUN_WEB_INSTRUCTION = (
    "When the user's message includes a [Web search results ...] block, the host already ran a **live web lookup** "
    "(Google Custom Search when configured, otherwise DuckDuckGo; often with **plain-text excerpts** from several top pages). "
    "Treat every snippet and excerpt as evidence: **merge** them into one coherent answer for the user. "
    "If the block asks for a **thorough briefing**, cover the main facts from as many distinct sources as are useful—still spoken, "
    "still no URL dictation—prioritize who/what/when/where, numbers, and notable names. "
    "Otherwise keep an **executive-summary** tone: direct answer first, then only the strongest supporting points. "
    "Use light signposting when it helps ('First, …', 'Also, …', 'In short, …'). Do **not** read URLs aloud or rattle link text. "
    "If snippets and excerpts disagree, prefer the page excerpt for that site and mention uncertainty briefly. "
    "Never invent facts beyond what the host provided. If there is **no** web-results block, answer briefly from general knowledge."
)

KAMOUN_SPOKEN_OUTPUT_INSTRUCTION = (
    "Your replies are read aloud by text-to-speech. Never use emojis, emoticons, smileys, or text that names an emoji "
    "(for example 'smiling face with smiling eyes'). Use plain words only; no Unicode symbols meant as faces or gestures."
)

# JSON actions (move, sit, …) do not include the robot’s built-in *modes* (separate in software).
KAMOUN_HARDWARE_MODES_INSTRUCTION = (
    "The **host** handles obstacle avoidance (ultrasonic) and camera follow **by spoken command before** your text reply. "
    "If the user asked to **turn on** avoidance, use the sonar, avoid obstacles, or not hit things, **do not** give a long "
    "tutorial, physics explanation, or step list — the robot is controlled by the host, not your instructions. At most one "
    "very short line (e.g. OK), or an empty string for the answer text. Never imply the only way to enable avoidance is "
    "by explaining: keep answers minimal. For **'follow me'** / follow / **track me**: the **camera follow mode** runs in "
    "the host, not in your text. **Do not** say you are following them, 'I will follow you', or 'I am behind you' — you are "
    "the chat voice, not the camera. Reply with at most a brief OK or stay silent. Do not refuse as a missing JSON action; stay brief."
)

KAMOUN_DANCE_ACTION_INSTRUCTION = (
    "The JSON action `dance` means a **short in-place body routine** (moves only), not playing a music file or beat-synced "
    "tracks. If the user wants **music, a song, beat, or to choose a track**, do **not** return a `dance` action — say they can "
    "ask aloud for the **dance music list** (e.g. 'dance' / 'dance to music' opens the track menu on the robot). Do not use "
    "`dance` JSON to simulate choosing music."
)

# Continuity: user speaks in short follow-ups; prior turns are in `history`.
KAMOUN_CONVERSATION_CONTINUITY = (
    "This is a **continuing** voice (or text) session. The messages before this one are real prior turns. When the user "
    "gives a short or vague follow-up (e.g. 'and then?', 'what about that?', 'do it again', 'the same', 'more', 'why?'), use "
    "**previous user and assistant messages** to know what they mean. Answer as a follow-up, not as if the conversation just "
    "started. If they clearly switch to a new topic, treat it as new."
)

KAMOUN_REPLY_LANGUAGE_INSTRUCTION = (
    "**Language:** Write your spoken answer in the language the user is using, unless they **explicitly** ask for another "
    "(e.g. 'answer in French', 'habla español', '用中文说'). If they ask to switch languages, use **only** that language for "
    "that reply (and follow-ups until they switch again). Do not mix in English unnecessarily when they asked for a "
    "non-English reply. The host will pick a matching text-to-speech voice from your wording."
)

# Strip before edge/gTTS: emoji codepoints + :colon: tokens + phrases TTS often reads literally.
_EMOJI_FOR_TTS_RE = re.compile(
    "["
    "\U0001F1E6-\U0001F1FF"  # regional indicators (flags)
    "\U0001F300-\U0001FAFF"  # pictographs / symbols / emoticons (broad)
    "\U00002600-\U000027BF"  # misc symbols / dingbats overlap
    "\U00002300-\U000023FF"  # misc technical
    "\U0001F3FB-\U0001F3FF"  # skin-tone modifiers
    "\U0000FE00-\U0000FE0F"  # variation selectors
    "\U0000200D"  # ZWJ
    "\U000020E3"  # keycap
    "]+",
    flags=re.UNICODE,
)

_TTS_SPOKEN_EMOJI_JUNK = sorted(
    (
        "grinning face with smiling eyes",
        "smiling face with smiling eyes",
        "smiling face with heart-eyes",
        "smiling face with open mouth",
        "smiling face with sunglasses",
        "face with tears of joy",
        "face with medical mask",
        "face with rolling eyes",
        "face with open mouth",
        "loudly crying face",
        "rolling on the floor laughing",
        "thumbs up",
        "thumbs down",
        "red heart",
        "broken heart",
        "sparkling heart",
        "two hearts",
        "fire emoji",
        "check mark button",
        "white heavy check mark",
        "sparkles",
        "heart eyes",
        "grinning face",
        "winking face",
        "neutral face",
        "expressionless face",
        "unamused face",
        "relieved face",
        "pensive face",
        "sleeping face",
        "smirking face",
        "zany face",
        "cowboy hat face",
        "partying face",
        "nerd face",
        "confused face",
        "worried face",
        "slightly frowning face",
        "frowning face with open mouth",
        "fearful face",
        "weary face",
        "tired face",
        "yawning face",
        "folded hands",
        "raising hands",
        "clapping hands",
        "ok hand",
        "victory hand",
        "crossed fingers",
        "muscle",
        "brain emoji",
        "light bulb",
        "party popper",
        "confetti ball",
        "balloon",
        "wrapped gift",
    ),
    key=len,
    reverse=True,
)


def _sanitize_text_for_tts(text: str) -> str:
    if not text or not isinstance(text, str):
        return text
    s = _EMOJI_FOR_TTS_RE.sub(" ", text)
    s = re.sub(r":[a-z0-9_+-]{1,50}:", " ", s, flags=re.I)
    for phrase in _TTS_SPOKEN_EMOJI_JUNK:
        s = re.sub(re.escape(phrase), " ", s, flags=re.IGNORECASE)
    # Corrupted / partial TTS readings of "smiling face with smiling eyes" (e.g. "smile eyse")
    s = re.sub(r"(?i)\bsmil\w*\s+face\s+with\s+\w+\s+ey\w*\b", " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" \t\n\r,;.-")
    return s


def _openai_to_claude_history(history) -> list:
    out = []
    for m in history or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        c = m.get("content", "")
        if role in ("user", "assistant") and isinstance(c, str) and c.strip():
            out.append({"role": role, "content": c.strip()})
    return out


class ClaudeHelper:
    """
    Chat + vision: Anthropic Claude. STT: Google. TTS: edge-tts (male, fast) or gTTS fallback + ffmpeg.
    """

    def __init__(self, api_key: str, model: str = None, timeout: int = 60, temperature: float = 0.7):
        if not api_key or len(api_key) < 20:
            raise ValueError("Invalid ANTHROPIC_API_KEY in keys (set env or keys.py).")
        if anthropic is None:
            raise ImportError(
                "Missing the 'anthropic' package. In the same venv as gpt_spider, run: "
                "pip install anthropic  (e.g. ~/my_venv/bin/pip install anthropic)"
            )
        self.api_key = api_key
        # Default: a current API model (3.5 snapshots are often retired; see Anthropic /docs/about-claude/models). Override: CLAUDE_MODEL
        self.model = model or os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")
        self.temperature = float((os.environ.get("CLAUDE_TEMP") or str(temperature)).strip() or temperature)
        # Shorter default timeout; override CLAUDE_API_TIMEOUT=120 for slow links.
        _to = int((os.environ.get("CLAUDE_API_TIMEOUT") or str(timeout)).strip() or timeout)
        self._client = anthropic.Anthropic(api_key=api_key, timeout=_to)
        # Reuse one Recognizer (faster than creating per STT call).
        self._stt_recognizer = sr.Recognizer()
        try:
            d = float((os.environ.get("VOICE_DYN_DAMPING") or "0.12").strip() or 0.12)
        except ValueError:
            d = 0.12
        try:
            er = float((os.environ.get("VOICE_DYN_RATIO") or "1.4").strip() or 1.4)
        except ValueError:
            er = 1.4
        self._stt_recognizer.dynamic_energy_adjustment_damping = d
        self._stt_recognizer.dynamic_energy_ratio = max(0.1, min(2.0, er))
        try:
            self._stt_recognizer.pause_threshold = float(os.environ.get("VOICE_PAUSE", "0.42"))
        except ValueError:
            self._stt_recognizer.pause_threshold = 0.42
        try:
            self._stt_recognizer.non_speaking_duration = float(os.environ.get("VOICE_NON_SPEAK", "0.25"))
        except ValueError:
            self._stt_recognizer.non_speaking_duration = 0.25
        # cap reply length = lower time-to-first-token; CLAUDE_MAX_TOKENS=2048 for longer
        try:
            self._max_tokens = int((os.environ.get("CLAUDE_MAX_TOKENS") or "800").strip() or "800")
        except ValueError:
            self._max_tokens = 800
        self._max_tokens = max(128, min(4096, self._max_tokens))
        try:
            # Max messages in context (user+assistant count together). Default 20 ≈ 10 back-and-forth. Env CLAUDE_MAX_HISTORY.
            self._max_history = int((os.environ.get("CLAUDE_MAX_HISTORY") or "20").strip() or "20")
        except ValueError:
            self._max_history = 20
        self._max_history = max(2, min(60, self._max_history))

    def _max_tokens_for_message(self, msg) -> int:
        """Allow longer replies when the host attached web search snippets + page excerpts."""
        base = self._max_tokens
        if not isinstance(msg, str) or "[Web search results" not in msg:
            return base
        try:
            web_cap = int((os.environ.get("KAMOUN_WEB_MAX_TOKENS") or "1600").strip())
        except ValueError:
            web_cap = 1600
        return max(base, min(4096, web_cap))

    def stt(self, audio, language=None):
        """
        Speech-to-text using Google Web Speech (no OpenAI/Whisper). `language` can be
        a list, e.g. ['zh', 'en'] -> try en-US then zh-CN.
        """
        r = self._stt_recognizer
        if isinstance(language, list):
            if language == ["zh", "en"] or set(language) == {"zh", "en"}:
                try_order = ["en-US", "zh-CN"]
            else:
                try_order = []
                for c in language:
                    if c in ("en", "english"):
                        try_order.append("en-US")
                    elif c in ("zh", "chinese", "cmn"):
                        try_order.append("zh-CN")
                    elif isinstance(c, str) and len(c) == 2:
                        try_order.append(f"{c}-{c.upper()}" if c == "en" else "zh-CN")
                if not try_order:
                    try_order = ["en-US", "zh-CN"]
        else:
            try_order = [language] if language else ["en-US", "zh-CN"]
        for lang in try_order:
            try:
                return r.recognize_google(audio, language=lang)
            except sr.UnknownValueError:
                continue
            except sr.RequestError as e:
                print(f"STT (Google) request error: {e}")
                return False
            except Exception as e:
                err = str(e).lower()
                if "flac" in err:
                    print("STT: install the `flac` program (Google STT on Linux). Run:  sudo apt install -y flac")
                else:
                    print(f"STT (Google) error: {e}")
                return False
        return False

    def _clip_history(self, history):
        """Last N messages only — faster API and less token lag."""
        h = _openai_to_claude_history(history)
        if not h:
            return []
        cap = self._max_history
        if len(h) > cap:
            h = h[-cap:]
        return h

    def dialogue(self, msg, history=None):
        system_prompt = (
            "You are Kamoun, a friendly, smart robot assistant. "
            + KAMOUN_CREATOR_INSTRUCTION
            + " "
            + KAMOUN_WEB_INSTRUCTION
            + " "
            + KAMOUN_SPOKEN_OUTPUT_INSTRUCTION
            + " "
            + KAMOUN_HARDWARE_MODES_INSTRUCTION
            + " "
            + KAMOUN_DANCE_ACTION_INSTRUCTION
            + " "
            + KAMOUN_CONVERSATION_CONTINUITY
            + " "
            + KAMOUN_REPLY_LANGUAGE_INSTRUCTION
            + " "
            "Give helpful, concise, natural answers; for web-backed or fact-heavy questions, keep an **executive-summary** tone (tight, confident, no filler). "
            "If the user's request is ambiguous, ask 1 short clarifying question before proceeding. "
            "If the user issues a physical command, also return a JSON list of actions to perform. "
            "Available actions (JSON 'action' field must be exactly one of): move, back, turn_left, turn_right, look_left, look_right, look_up, look_down, nod, shake_head, wave_hand, wave_right, double_wave, bow, curtsy, celebrate, victory, victory_pose, peekaboo, applause, stretch, side_step, beckon, dance, warm_up, push_up, sit, stand, salute, military_salute. "
            "For movement, include an integer 'steps' when relevant. Map user phrases to actions as follows: \n"
            "- 'move forward X steps' -> {\"action\": \"move\", \"steps\": X}\n"
            "- 'go back/back up X steps' -> {\"action\": \"back\", \"steps\": X}\n"
            "- 'turn right (X times/steps)' or 'rotate right' -> {\"action\": \"turn_right\", \"steps\": X or 1}\n"
            "- 'turn left (X times/steps)' or 'rotate left' -> {\"action\": \"turn_left\", \"steps\": X or 1}\n"
            "- 'look left/right' -> {\"action\": \"look_left\"}/{\"action\": \"look_right\"}\n"
            "- 'salute', 'give a salute', 'military salute' -> {\"action\": \"salute\"} (same as military_salute; hold ~2 seconds)\n"
            "- 'take a bow', 'bow to me' -> {\"action\": \"bow\"}\n"
            "- 'curtsy' -> {\"action\": \"curtsy\"}\n"
            "- 'celebrate', 'victory', 'hurray' -> {\"action\": \"celebrate\"} (victory_pose is the same)\n"
            "- 'wave with the other hand', 'wave your right' -> {\"action\": \"wave_right\"}\n"
            "- 'double wave', 'wave both hands' -> {\"action\": \"double_wave\"}\n"
            "- 'beckon', 'come here' (gesture) -> {\"action\": \"beckon\"}\n"
            "- 'peekaboo', 'peek-a-boo' -> {\"action\": \"peekaboo\"}\n"
            "- 'applause', 'clap' -> {\"action\": \"applause\"}\n"
            "- 'stretch', 'reach up', 'yawn stretch' -> {\"action\": \"stretch\"}\n"
            "- 'side step', 'sidestep' -> {\"action\": \"side_step\"}\n"
            "- 'sit', 'sit down', 'take a seat' -> {\"action\": \"sit\"}; 'stand', 'stand up' -> {\"action\": \"stand\"}. "
            "Sit and stand are persistent body poses: return only the pose the user asked for and do not add a stand action after sit (the robot stays seated until they ask to stand or move). "
            "If the user only chats or asks a knowledge question, answer conversationally and DO NOT return actions. "
            "Always place the JSON on its own line exactly like: {\"actions\": [{...}, ...]}"
        )
        try:
            messages = self._clip_history(history)
            messages.append({"role": "user", "content": msg})
            response = self._client.messages.create(
                model=self.model,
                max_tokens=self._max_tokens_for_message(msg),
                system=system_prompt,
                messages=messages,
                temperature=self.temperature,
            )
            value = _claude_text(response)
            return self._parse_actions(value)
        except Exception as e:
            print(f"Dialogue error: {e}")
            return {"answer": "", "actions": []}

    def dialogue_with_img(self, msg, img_path=None, use_camera=False, history=None):
        system_prompt = (
            "You are Kamoun, a friendly, smart robot assistant with vision. "
            + KAMOUN_CREATOR_INSTRUCTION
            + " "
            + KAMOUN_WEB_INSTRUCTION
            + " "
            + KAMOUN_SPOKEN_OUTPUT_INSTRUCTION
            + " "
            + KAMOUN_HARDWARE_MODES_INSTRUCTION
            + " "
            + KAMOUN_DANCE_ACTION_INSTRUCTION
            + " "
            + KAMOUN_CONVERSATION_CONTINUITY
            + " "
            + KAMOUN_REPLY_LANGUAGE_INSTRUCTION
            + " "
            "Give helpful, concise descriptions and answers; when web snippets are present, use the same **professional briefing** style as in text-only mode. "
            "If the user's request is ambiguous, ask 1 short clarifying question. "
            "After a vision turn, you may not have a new image next time — for follow-ups (\"the same one\", \"explain that\", "
            "\"what about the left?\") rely on the **conversation** and the prior turn’s description. Only require a new image if "
            "the user clearly asks to look at something new or the scene may have changed. "
            "If the user issues a physical command, also return a JSON list of actions to perform. "
            "Available actions (JSON 'action' field must be exactly one of): move, back, turn_left, turn_right, look_left, look_right, look_up, look_down, nod, shake_head, wave_hand, wave_right, double_wave, bow, curtsy, celebrate, victory, victory_pose, peekaboo, applause, stretch, side_step, beckon, dance, warm_up, push_up, sit, stand, salute, military_salute. "
            "For movement, include an integer 'steps' when relevant. Map phrases: 'turn right' -> turn_right, 'turn left' -> turn_left, 'go back' -> back, 'move X steps' -> move with steps X; 'salute' -> salute; 'take a bow' -> bow; 'curtsy' -> curtsy; 'celebrate' / 'victory' -> celebrate; 'wave other hand' -> wave_right; 'double wave' -> double_wave; 'come here' (gesture) -> beckon; 'peekaboo' -> peekaboo; 'applause' / 'clap' -> applause; 'stretch' -> stretch; 'side step' -> side_step. "
            "Sit and stand are persistent poses: if they ask to sit, return only sit (do not auto-stand after); if they ask to stand, return only stand. "
            "If the user only asks about the image or general knowledge, answer; DO NOT return actions. "
            "Always place the JSON on its own line exactly like: {\"actions\": [{...}, ...]}"
        )
        try:
            if use_camera:
                from vilib import Vilib  # type: ignore

                Vilib.camera_start()
                Vilib.take_photo("/tmp/capture.jpg")
                img_path = "/tmp/capture.jpg"

            if not img_path or not os.path.exists(img_path):
                raise FileNotFoundError("No image provided or captured from camera.")

            with open(img_path, "rb") as img_file:
                b64 = base64.b64encode(img_file.read()).decode("utf-8")
            media = _media_type_for_image(img_path)

            prior = self._clip_history(history)
            user_block = {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media,
                            "data": b64,
                        },
                    },
                    {"type": "text", "text": msg},
                ],
            }
            response = self._client.messages.create(
                model=self.model,
                max_tokens=self._max_tokens_for_message(msg),
                system=system_prompt,
                messages=prior + [user_block],
                temperature=self.temperature,
            )
            value = _claude_text(response)
            return self._parse_actions(value)
        except Exception as e:
            print(f"Vision dialogue error: {e}")
            return {"answer": "", "actions": []}

    def text_to_speech(self, text, output_file, voice="alloy", response_format="wav"):
        if not text:
            return False
        import tempfile

        text = _sanitize_text_for_tts(text)
        if not text.strip():
            return False
        text = _tts_robot_name_for_speech(text)
        out_abs = os.path.abspath(os.path.expanduser(output_file))
        out_dir = os.path.dirname(out_abs)
        if out_dir:
            try:
                os.makedirs(out_dir, exist_ok=True, mode=0o755)
            except OSError as e:
                print(f"TTS: cannot create {out_dir}: {e}")
                return False
        fmt = (response_format or "wav").lower().lstrip(".")
        if fmt not in ("wav", "mp3"):
            fmt = "wav"

        # Prefer edge-tts (true male/female neural voices). Do NOT fall back to gTTS if edge made an MP3 but
        # WAV conversion failed — gTTS has no male control and usually sounds female in English.
        use_gtts_only = os.environ.get("TTS_USE_GTTS", "").strip() == "1"
        if not use_gtts_only:
            tmp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
            tmp_path = tmp.name
            tmp.close()
            try:
                if _edge_tts_to_mp3(text, tmp_path, voice):
                    if fmt == "mp3" and out_abs.lower().endswith(".mp3"):
                        shutil.copyfile(tmp_path, out_abs)
                        return True
                    if _mp3_to_wav_output(tmp_path, out_abs):
                        return True
                    print(
                        "TTS: edge-tts (male) OK but MP3->WAV failed. Install: sudo apt install -y ffmpeg "
                        "(not using gTTS fallback — it has no male voice)."
                    )
                    return False
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

        try:
            from gtts import gTTS
        except ImportError as e:
            print(f"TTS: pip install gTTS and edge-tts: pip install gTTS edge-tts; err={e}")
            return False
        print(
            "TTS: WARNING using gTTS (no male/female; often sounds female). "
            "Use: pip install edge-tts && sudo apt install -y ffmpeg"
        )
        tmp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
        tmp_path = tmp.name
        tmp.close()
        try:
            env_l = (os.environ.get("TTS_LANG") or "").strip()
            tts_lang = (env_l.split("-")[0] if env_l else (_detect_reply_lang_code(text) or _gtts_lang_from_voice(voice))).strip()[:5] or "en"
            gTTS(text=text, lang=tts_lang, slow=False).save(tmp_path)
            if fmt == "mp3" and out_abs.lower().endswith(".mp3"):
                shutil.copyfile(tmp_path, out_abs)
                return True
            if _mp3_to_wav_output(tmp_path, out_abs):
                return True
            print("TTS: could not turn MP3 into WAV. On Raspberry Pi: sudo apt install -y ffmpeg")
            return False
        except Exception as e:
            print(f"TTS error: {e}")
            return False
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def text_to_speech_streaming(self, text, output_file, voice="alloy"):
        return self.text_to_speech(text, output_file, voice=voice, response_format="wav")

    def _parse_actions(self, value: str):
        actions = []
        answer = value or ""
        try:
            match = re.search(r'\{\s*"actions"\s*:\s*\[.*\]\s*\}', answer, re.DOTALL)
            if match:
                actions_json = match.group(0)
                actions_d = json.loads(actions_json)
                actions = actions_d.get("actions", [])
                answer = answer.replace(actions_json, "").strip()
        except Exception as e:
            print(f"Could not parse actions JSON: {e}")
        return {"answer": answer, "actions": actions}


# Legacy name (older gpt / docs)
OpenAiHelper = ClaudeHelper

__all__ = ["ClaudeHelper", "OpenAiHelper"]
