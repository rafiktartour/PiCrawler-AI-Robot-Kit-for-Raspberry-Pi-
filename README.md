# PiCrawler AI Robot Kit

## Description
- AI-powered quadruped robot
- Built on SunFounder PiCrawler
- Enhanced and programmed by Rafik Tartour
- Combines voice control, vision, web interaction, and autonomous behaviors
- Powered by Anthropic Claude

## What It Can Do

### AI Conversation
- Natural voice interaction
- Context-aware responses
- Interruptible speech (barge-in)

### Vision System
- Scene understanding
- Image-based Q&A
- Color detection
- Object tracking
- Live MJPEG streaming

### Voice Interface
- Speech-to-text (microphone)
- Text-to-speech (Edge-TTS / gTTS)
- Command recognition

### Movement & Actions
- Walk forward / backward
- Turn left / right
- Sit / stand / wave
- Push-ups and gestures
- Adjustable speed control

### Autonomous Behavior
- Obstacle avoidance (ultrasonic)
- Follow mode (camera tracking)
- Background threads for continuous behavior

### Web Control
- Browser-based interface
- Remote commands
- Camera streaming access

### Entertainment
- Dance with music (BPM sync)
- Sound effects
- Interactive mini-games

### Live Knowledge
- Web search (DuckDuckGo / Google CSE)
- Real-time answers

## Repository Layout

### gpt_examples/
- Main application folder
- gpt_spider.py (entry point)
- requirements.txt
- Helpers and demos
- Run the robot from here

### installation/
- Installer script
- SFTP copy instructions
- Not used by Python runtime

### picrawler/
- Local or vendored PiCrawler package (optional)

### examples/
- Additional demos or calibration tools

## Quick Start (Raspberry Pi)

### Copy to Pi
- Use SFTP (FileZilla / WinSCP) or scp
- Follow installation/COPY_TO_PI.txt

### Run Installer
```bash
chmod +x installation/install_picrawler_ai.sh
./installation/install_picrawler_ai.sh
```

### Install Base Stack
- PiCrawler
- Vilib
- Robot HAT

### Set API Key
```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

### Run Application
```bash
cd gpt_examples
sudo python3 gpt_spider.py
```

## Run Modes

### Voice Mode (default)
- Uses microphone

### Keyboard Mode
```bash
sudo python3 gpt_spider.py --keyboard
```

### No Vision Mode
```bash
sudo python3 gpt_spider.py --keyboard --no-img
```

## Architecture

- Hardware Layer
  - PiCrawler robot
  - Robot HAT
  - Camera (Vilib)

- Software Core
  - gpt_spider.py (main controller)
  - ClaudeHelper (AI interface)

- Systems
  - Speech (STT + TTS)
  - Vision capture
  - Behavior modes (avoid / follow)

- Control Interfaces
  - Voice
  - Web server
  - Keyboard input

## Demos

```bash
sudo python3 move.py
sudo python3 twist.py
sudo python3 bull_fight.py
sudo python3 treasure_hunt.py
sudo python3 color_name_live.py
sudo python3 vision_see_tell.py
```

## Installer Options

```bash
# Default
./installation/install_picrawler_ai.sh

# Custom path
./installation/install_picrawler_ai.sh /home/pi/picrawler/gpt_examples

# Virtual environment
./installation/install_picrawler_ai.sh venv
./installation/install_picrawler_ai.sh venv /home/pi/picrawler/gpt_examples
```

## API Key Setup

```bash
export ANTHROPIC_API_KEY="your_key_here"
```

- Stored in environment variables
- keys.py is ignored by git
- Never commit real API keys

## Notes

- May require sudo (audio / GPIO access)
- Designed for Raspberry Pi OS
- Requires microphone and speaker
- Camera required for vision features

## Summary

- AI voice assistant
- Vision-enabled robot
- Autonomous navigation system
- Web-controlled device
- Interactive AI companion
