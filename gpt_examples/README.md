# PiCrawler AI Robot Kit (Raspberry Pi)

This folder (**`gpt_examples/`**) is the **Python application** only. The **installer and SFTP instructions** live **outside** it, next to this folder:

- **`../README.md`** — repository layout and quick start  
- **`../installation/install_picrawler_ai.sh`** — run on the Pi to install apt + pip deps into this folder  
- **`../installation/COPY_TO_PI.txt`** — how to copy the repo to the Pi with FileZilla / SFTP  

Python programs for the **SunFounder PiCrawler** quadruped on Raspberry Pi: voice and web control, **Anthropic Claude** for chat and vision, camera streaming (Vilib), ultrasonic avoidance, motion presets, dance/music, web lookup, and several standalone demos.

Official hardware and base library docs: [PiCrawler — Python start](https://docs.sunfounder.com/projects/pi-crawler/en/latest/python/python_start/download_and_run_code.html#install-all-the-modules).

---

## What’s in this repo

| File | Role |
|------|------|
| **`gpt_spider.py`** | Main app: initializes **Picrawler**, **Claude** (`ClaudeHelper`), speech (STT/TTS), optional camera, **HTTP web control**, background **avoid** / **follow** modes, dance, battery status, vision/math intents, barge-in on TTS, and the main conversation loop. Large by design (single entry + helpers). |
| **`openai_helper.py`** | **Claude** API: text chat, vision (`dialogue_with_img`), TTS (Edge-TTS / gTTS paths), history, and helpers. `OpenAiHelper` is an alias of `ClaudeHelper` for older imports. |
| **`claude_helper.py`** | Thin re-export of `ClaudeHelper` / `OpenAiHelper` from `openai_helper.py`. |
| **`keys.py`** | Reads **`ANTHROPIC_API_KEY`** (gitignored). Template: **`keys.example.py`**. Prefer **`export ANTHROPIC_API_KEY=...`**. |
| **`preset_actions.py`** | Named poses and gestures (**sit**, **stand**, **wave**, **look_***, **push_up**, etc.) and speed helpers tunable via **`KAMOUN_*`** env vars. |
| **`utils.py`** | Colored logging, **`sox_volume`**, **`speak_block`**, subprocess helpers. |
| **`behavior_modes.py`** | Background threads: **ultrasonic avoid** and **camera motion follow** (ROI, smoothing, walk-and-scan when no target). Uses `robot_move_lock` from `gpt_spider`. |
| **`avoid.py`** | **`create_sonar()`** for Robot HAT **Ultrasonic** (D2/D3); filtered reads; optional standalone avoid loop. |
| **`web_lookup.py`** | Live facts for the model: Google CSE (optional), DuckDuckGo, optional page fetch; STT phrase fixes for misheard commands. |
| **`dance_music.py`** | Scans music folders, beat-synced random moves with optional BPM from filename or librosa. |
| **`vision_see_tell.py`** | Periodic **vision + TTS** and optional labels on MJPEG; can run standalone or from web integration. |
| **`kamoun_sound_paths.py`** | Resolves **`sounds/`** and **`musics/`** (env: `KAMOUN_GPT_EXAMPLES`, `KAMOUN_SOUNDS_DIR`, etc.). |
| **`sound_paths.py`** | Compatibility shim → `kamoun_sound_paths`. |
| **`kamoun_vilib_color.py`** | Safe **`Vilib.color_detect`** switching (close before reopen) and lenient hit tests for games. |
| **`move.py`** | Simple demo loop: forward / back / turns. |
| **`do_step.py`** | Demo: alternate stand and a custom leg step. |
| **`do_single_leg.py`** | Interactive single-leg tuning with keyboard. |
| **`twist.py`** | Twist dance motion + music. |
| **`bull_fight.py`** | Camera **red** tracking; robot turns toward blob. |
| **`treasure_hunt.py`** | Color-hunt style game with keyboard + TTS. |
| **`color_name_live.py`** | Live MJPEG with color name overlay + detection keys. |
| **`record_video.py`** | Vilib record/pause/stop with keys; saves under `~/Videos/`. |
| **`emotional_robot.py`** | Sit-based “hand” gestures + **push_up** demo. |
| **`requirements.txt`** | Pip dependencies (`anthropic`, `duckduckgo-search` / `ddgs`, `gTTS`, `edge-tts`, `SpeechRecognition`, `sox`, etc.). |

---

## Architecture (high level)

1. **Hardware layer:** `picrawler.Picrawler`, `robot_hat` (**Music**, **Pin**, optional **Ultrasonic**), SunFounder **Vilib** (camera / MJPEG / color detect).
2. **`gpt_spider.py`:** Parses **`--keyboard`** / **`--no-img`**, enables speaker GPIO where needed, builds **`ClaudeHelper`**, starts threads for **speaking** and **actions**, optional **ThreadingHTTPServer** for browser control, and runs the main STT → LLM → TTS → **`dispatch_actions`** pipeline.
3. **Vision:** On-demand **`Vilib.camera_start`**; snapshots for Claude when phrases match vision/math helpers.
4. **Modes:** Voice commands (and web) can start/stop **avoid** and **follow** via `behavior_modes` and intent parsing in `gpt_spider.py`.

---

## Prerequisites (Raspberry Pi)

**Easy install on the Pi:** copy the **whole repository** to the Pi (see **`../installation/COPY_TO_PI.txt`**). From the **repo root** (parent of `gpt_examples/`), run:

```bash
chmod +x installation/install_picrawler_ai.sh
./installation/install_picrawler_ai.sh
```

That installs system packages and everything in **`requirements.txt`** into **`gpt_examples/`** by default. To target another directory that already contains `requirements.txt`:

```bash
./installation/install_picrawler_ai.sh /home/pi/picrawler/gpt_examples
```

1. **PiCrawler + Robot HAT** software from SunFounder (Picrawler library, Vilib, picamera2 stack as in their docs).
2. **System packages** (typical):

   ```bash
   sudo apt update
   sudo apt install -y python3-pyaudio flac ffmpeg sox
   ```

3. **Python packages** (from project directory):

   ```bash
   pip3 install -r requirements.txt
   ```

   On newer Debian/Raspberry Pi OS, if pip refuses user installs, use a venv or the documented `--break-system-packages` flag only if you accept that risk.

4. **Microphone / speaker:** The main app expects Robot HAT audio; run with **`sudo`** if your setup requires it for audio or GPIO (see SunFounder notes).

---

## API key (Anthropic)

The robot uses **Claude** (Anthropic), not the older OpenAI Assistants flow.

1. Create a key in the [Anthropic Console](https://console.anthropic.com/).
2. **Recommended:** set it only in the environment (never commit secrets):

   ```bash
   export ANTHROPIC_API_KEY="sk-ant-api03-..."
   ```

3. If you use **`keys.py`** locally, it is listed in **`.gitignore`** so it is not pushed. After cloning from GitHub, copy **`keys.example.py`** to **`keys.py`** and set the key there, or rely only on **`export ANTHROPIC_API_KEY=...`** (see `keys.example.py`).

**If a real key was ever committed to git, rotate it in the Anthropic console immediately.**

---

## Run the main AI spider

From this folder (on the Pi):

```bash
# Voice (default)
sudo python3 gpt_spider.py

# Typed commands instead of microphone
sudo python3 gpt_spider.py --keyboard

# Text-only to Claude (no image attachment)
sudo python3 gpt_spider.py --keyboard --no-img
```

Optional tuning is documented inline in **`requirements.txt`** (env vars for timeouts, TTS, follow/avoid, web search, dance BPM, etc.).

---

## Run standalone examples

Examples are meant to be run on the Pi with the same SunFounder stack:

```bash
sudo python3 move.py
sudo python3 do_step.py
sudo python3 do_single_leg.py
sudo python3 twist.py
sudo python3 bull_fight.py
sudo python3 treasure_hunt.py
sudo python3 color_name_live.py
sudo python3 record_video.py
sudo python3 emotional_robot.py
sudo python3 vision_see_tell.py
```

Use each script’s `--help` if argparse is present.

---

## Directories the app expects

- **`./tts/`** — generated speech WAVs (created at runtime if missing).
- **`./img_input.jpg`** — last capture path used for vision (when enabled).
- **Sounds / music** — see `kamoun_sound_paths.py` (`KAMOUN_GPT_EXAMPLES`, bundled `sounds/` next to modules, etc.).

---

## Legacy note (OpenAI)

An older version of this project used **OpenAI Assistants + GPT-4o** and `OPENAI_API_KEY` / `ASSISTANT_ID` in `keys.py`. The current **`gpt_spider.py`** entry point uses **`ClaudeHelper`** and **`ANTHROPIC_API_KEY`** only. The table above reflects the current code.

---

## Upload this project to GitHub

**Step-by-step (from the repo root, with Windows paths):** see **`../README.md`** → section **Upload this project to GitHub**.

The short version below assumes you are already in the **repository root** (parent of `gpt_examples/`).

### 1. Create an empty repository on GitHub

1. Log in to [GitHub](https://github.com).
2. **New repository** → choose name (e.g. `picrawler-ai-kit`) → **Public** or **Private** → **do not** add README/license if you already have files locally (avoids merge noise) → **Create repository**.

### 2. Ignore secrets and junk (recommended)

In the project folder, create or edit **`.gitignore`** so you never push API keys or caches, for example:

```gitignore
keys.py
__pycache__/
*.pyc
.env
.venv/
tts/
img_input.jpg
*.wav
```

Keep a **`keys.example.py`** (optional) with empty strings and comments only—**no real keys**.

### 3. Initialize git and commit (on your PC or Pi)

```bash
cd "/path/to/repo-root"   # folder containing gpt_examples/ and installation/
git init
git add .
git status
git commit -m "Initial commit: PiCrawler AI kit and demos"
```

### 4. Add GitHub as remote and push

```bash
git branch -M main
git remote add origin https://github.com/YOUR_USER/YOUR_REPO.git
git push -u origin main
```

If GitHub requires login, use a **Personal Access Token** as the password when using HTTPS, or set up **SSH** and use:

```bash
git remote add origin git@github.com:YOUR_USER/YOUR_REPO.git
git push -u origin main
```

### 5. Updates after you change code

```bash
git add -A
git status
git commit -m "Describe your change in one sentence."
git push
```

---

## License and trademarks

SunFounder **PiCrawler** / **Robot HAT** are their respective trademarks. This repository is your application code on top of their libraries; refer to SunFounder’s license for their SDKs and examples you may have adapted.

---

## Support

- Hardware and library install: [SunFounder PiCrawler docs](https://docs.sunfounder.com/projects/pi-crawler/en/latest/).
- Claude API: [Anthropic documentation](https://docs.anthropic.com/).
