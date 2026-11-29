#!/usr/bin/env bash
# Starts the capture agent (reads the score from the capture card, logs goals, cuts clips). Mac only.
# Start FIFA HQ first (start-mac.command), plug in the capture card, then run this in a second window.
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Run start-mac.command once first: it sets up the app."
  exit 1
fi
command -v ffmpeg >/dev/null 2>&1 || { echo "The capture agent needs ffmpeg: brew install ffmpeg"; exit 1; }
./.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
exec ./.venv/bin/python -m capture.agent "$@"
