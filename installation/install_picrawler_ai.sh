#!/usr/bin/env bash
# =============================================================================
# PiCrawler AI kit — install script (lives OUTSIDE the Python app folder)
# =============================================================================
# Layout on disk (this repo):
#   installation/install_picrawler_ai.sh   ← you are here
#   gpt_examples/requirements.txt          ← app code + deps list
#
# Run ON THE PI. Examples:
#   chmod +x installation/install_picrawler_ai.sh
#   ./installation/install_picrawler_ai.sh
#       → installs into ../gpt_examples (default)
#
#   ./installation/install_picrawler_ai.sh /home/pi/picrawler/gpt_examples
#       → installs into that folder (must contain requirements.txt)
#
#   ./installation/install_picrawler_ai.sh venv /home/pi/picrawler/gpt_examples
#       → same path, pip into that folder's .venv
#
# BEFORE THIS: SunFounder PiCrawler / Robot HAT / Vilib from:
#   https://docs.sunfounder.com/projects/pi-crawler/en/latest/python/python_start/download_and_run_code.html
# =============================================================================
set -euo pipefail

INSTALL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$INSTALL_DIR/.." && pwd)"
DEFAULT_CODE_DIR="$REPO_ROOT/gpt_examples"

MODE="system"
POSITIONAL=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    venv|system) MODE="$1"; shift ;;
    *) POSITIONAL+=("$1"); shift ;;
  esac
done

if [[ -n "${POSITIONAL[0]:-}" ]]; then
  CODE_DIR="$(cd "${POSITIONAL[0]}" && pwd)"
else
  CODE_DIR="$DEFAULT_CODE_DIR"
fi

if [[ ! -d "$CODE_DIR" ]]; then
  echo "ERROR: code directory does not exist: $CODE_DIR"
  echo "Pass the folder that contains requirements.txt, e.g.:"
  echo "  $0 /home/pi/picrawler/gpt_examples"
  exit 1
fi

if [[ ! -f "$CODE_DIR/requirements.txt" ]]; then
  echo "ERROR: requirements.txt not found in: $CODE_DIR"
  exit 1
fi

echo "==> PiCrawler AI install"
echo "    Install script dir:  $INSTALL_DIR"
echo "    App / code dir:      $CODE_DIR"
echo "    pip mode:            $MODE"

need_cmd() { command -v "$1" >/dev/null 2>&1; }

if ! need_cmd sudo; then
  echo "ERROR: sudo not found."
  exit 1
fi

echo "==> apt: update and install system packages (may ask for password)..."
sudo apt-get update -qq
sudo apt-get install -y \
  python3 \
  python3-pip \
  python3-venv \
  python3-dev \
  build-essential \
  git \
  flac \
  ffmpeg \
  sox \
  libsox-fmt-all \
  portaudio19-dev \
  python3-pyaudio

mkdir -p "$CODE_DIR/tts"

if [[ "$MODE" == "venv" ]]; then
  echo "==> Python venv in $CODE_DIR/.venv ..."
  python3 -m venv "$CODE_DIR/.venv"
  # shellcheck source=/dev/null
  source "$CODE_DIR/.venv/bin/activate"
  pip install --upgrade pip setuptools wheel
  pip install -r "$CODE_DIR/requirements.txt"
  echo ""
  echo "Done (venv). Run the robot with:"
  echo "  source $CODE_DIR/.venv/bin/activate"
  echo "  sudo -E env PATH=\"\$PATH\" VIRTUAL_ENV=\"\$VIRTUAL_ENV\" python3 $CODE_DIR/gpt_spider.py"
else
  echo "==> pip (system Python) ..."
  sudo pip3 install --upgrade pip setuptools wheel --break-system-packages 2>/dev/null || \
    sudo pip3 install --upgrade pip setuptools wheel
  sudo pip3 install -r "$CODE_DIR/requirements.txt" --break-system-packages 2>/dev/null || \
    sudo pip3 install -r "$CODE_DIR/requirements.txt"
  echo ""
  echo "Done (system). Run:"
  echo "  cd $CODE_DIR"
  echo "  export ANTHROPIC_API_KEY='sk-ant-...'"
  echo "  sudo python3 gpt_spider.py"
fi

if [[ ! -f "$CODE_DIR/keys.py" ]] && [[ -f "$CODE_DIR/keys.example.py" ]]; then
  echo ""
  echo "==> Creating keys.py from keys.example.py"
  cp -n "$CODE_DIR/keys.example.py" "$CODE_DIR/keys.py" || true
fi

echo ""
echo "============================================================================"
echo "Next steps:"
echo "  1) SunFounder Picrawler / vilib / robot_hat must already be installed."
echo "  2) Set ANTHROPIC_API_KEY or edit $CODE_DIR/keys.py (never commit keys)."
echo "  3) Optional: export KAMOUN_GPT_EXAMPLES=\"$CODE_DIR\""
echo "  4) SFTP / copy help: $INSTALL_DIR/COPY_TO_PI.txt"
echo "============================================================================"
