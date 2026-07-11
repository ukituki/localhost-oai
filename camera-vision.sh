#!/usr/bin/env bash
# Capture frames from a macOS camera and analyze them with Qwen3-VL via Ollama.
#
# Usage:
#   ./camera-vision.sh                          # interactive loop
#   ./camera-vision.sh --once                   # single capture
#   ./camera-vision.sh --once "Is there a person?"
#   CAMERA=1 ./camera-vision.sh                 # use iPhone / Desk View camera
#   ./camera-vision.sh --list-cameras
#
# Requires: ffmpeg, python3, curl, ollama (with qwen3-vl:2b-instruct pulled)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT_DIR="${OUTPUT_DIR:-${SCRIPT_DIR}/captures}"

MODEL="${MODEL:-qwen3-vl:2b-instruct}"
OLLAMA_URL="${OLLAMA_URL:-http://localhost:11434}"
CAMERA="${CAMERA:-0}"
VIDEO_SIZE="${VIDEO_SIZE:-640x480}"
PROMPT="${PROMPT:-What do you see? Describe objects, people, and the scene.}"
ONCE=false
LIST_CAMERAS=false

usage() {
  cat <<'EOF'
Capture webcam frames and analyze them with Qwen3-VL (Ollama).

Usage:
  camera-vision.sh [options] [prompt]

Options:
  --once              Capture once, print result, and exit
  --list-cameras      List available avfoundation video devices
  -c, --camera N      Camera device index (default: 0)
  -m, --model NAME    Ollama model (default: qwen3-vl:2b-instruct)
  -s, --size WxH      Frame size (default: 640x480)
  -o, --output-dir D  Save captures here (default: ./captures)
  -h, --help          Show this help

Environment:
  CAMERA, MODEL, OLLAMA_URL, VIDEO_SIZE, PROMPT, OUTPUT_DIR

Examples:
  ./camera-vision.sh
  ./camera-vision.sh --once "What text is visible?"
  CAMERA=1 ./camera-vision.sh --once
EOF
}

log() {
  echo "$@" >&2
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    log "Error: required command not found: $1"
    exit 1
  fi
}

check_ollama() {
  if ! curl -sf "${OLLAMA_URL}/api/tags" >/dev/null; then
    log "Error: Ollama is not reachable at ${OLLAMA_URL}"
    log "Start the Ollama app or run: ollama serve"
    exit 1
  fi
}

list_cameras() {
  require_cmd ffmpeg
  ffmpeg -f avfoundation -list_devices true -i "" 2>&1 | awk '
    /AVFoundation video devices:/ { show=1; print; next }
    /AVFoundation audio devices:/ { show=0 }
    show && /\[AVFoundation indev/ { print }
  '
}

capture_frame() {
  local out="$1"
  local err
  err="$(mktemp /tmp/camera-vision-err-XXXXXX)"

  if ffmpeg -f avfoundation \
    -framerate 30 \
    -video_size "$VIDEO_SIZE" \
    -i "${CAMERA}:none" \
    -frames:v 1 \
    -update 1 \
    -y "$out" \
    2>"$err" && [[ -s "$out" ]]; then
    rm -f "$err"
    return 0
  fi

  log "ffmpeg error:"
  grep -E 'Error|error|not supported|Permission|denied' "$err" | sed 's/^/  /' >&2 || sed 's/^/  /' "$err" >&2
  rm -f "$err" "$out"
  return 1
}

next_capture_path() {
  mkdir -p "$OUTPUT_DIR"
  echo "${OUTPUT_DIR}/capture-$(date +%Y-%m-%d_%H%M%S).jpg"
}

analyze_image() {
  local image_path="$1"
  local prompt="$2"

  python3 - "$image_path" "$prompt" "$MODEL" "$OLLAMA_URL" <<'PY'
import base64
import json
import sys
import urllib.error
import urllib.request

image_path, prompt, model, ollama_url = sys.argv[1:5]

with open(image_path, "rb") as f:
    image_b64 = base64.b64encode(f.read()).decode("ascii")

payload = {
    "model": model,
    "messages": [
        {
            "role": "user",
            "content": prompt,
            "images": [image_b64],
        }
    ],
    "stream": False,
}

req = urllib.request.Request(
    f"{ollama_url.rstrip('/')}/api/chat",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)

try:
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.load(resp)
except urllib.error.HTTPError as exc:
    body = exc.read().decode("utf-8", errors="replace")
    print(f"Ollama API error ({exc.code}): {body}", file=sys.stderr)
    sys.exit(1)
except urllib.error.URLError as exc:
    print(f"Failed to reach Ollama: {exc.reason}", file=sys.stderr)
    sys.exit(1)

print(data["message"]["content"])
PY
}

run_once() {
  local prompt="$1"
  local snap
  snap="$(next_capture_path)"

  log "Capturing from camera ${CAMERA} (${VIDEO_SIZE})..."
  if ! capture_frame "$snap"; then
    log "Error: camera capture failed."
    log "Grant camera access to Terminal/Cursor in System Settings → Privacy → Camera."
    log "Run: $0 --list-cameras"
    exit 1
  fi

  log "Saved: ${snap}"
  log "Analyzing with ${MODEL}..."
  analyze_image "$snap" "$prompt"
}

run_interactive() {
  local prompt="$1"

  log "Camera vision ready."
  log "Model: ${MODEL}  Camera: ${CAMERA}  Size: ${VIDEO_SIZE}"
  log "Saving to: ${OUTPUT_DIR}"
  log "Press Enter to capture, q to quit."

  while true; do
    read -r -p "> " key || break
    case "$key" in
      q|Q|quit|exit)
        break
        ;;
      "")
        run_once "$prompt"
        echo
        ;;
      *)
        run_once "$key"
        echo
        ;;
    esac
  done
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --once)
      ONCE=true
      shift
      ;;
    --list-cameras)
      LIST_CAMERAS=true
      shift
      ;;
    -c|--camera)
      CAMERA="$2"
      shift 2
      ;;
    -m|--model)
      MODEL="$2"
      shift 2
      ;;
    -s|--size)
      VIDEO_SIZE="$2"
      shift 2
      ;;
    -o|--output-dir)
      OUTPUT_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      log "Unknown option: $1"
      usage
      exit 1
      ;;
    *)
      PROMPT="$1"
      shift
      ;;
  esac
done

require_cmd ffmpeg
require_cmd python3
require_cmd curl

if $LIST_CAMERAS; then
  list_cameras
  exit 0
fi

check_ollama

if $ONCE; then
  run_once "$PROMPT"
else
  run_interactive "$PROMPT"
fi
