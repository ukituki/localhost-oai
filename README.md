# localhost-oai

Local camera vision system that counts drinks (or any target object) using [Ollama](https://ollama.com) and [Qwen3-VL](https://ollama.com/library/qwen3-vl). A FastAPI server streams your webcam, runs periodic vision scans, and serves a web dashboard. When inventory runs low, it can prompt you to reorder or open a grocery store in the browser.

Built for macOS with local-first AI — no cloud APIs required.

## What it does

- **Live camera stream** — MJPEG feed with a scan overlay showing the last counted inventory
- **Object counting** — Uses `qwen3-vl:2b-instruct` via Ollama to count visible items (default target: `drink`)
- **Web dashboard** — "Drink Counter" UI at `http://127.0.0.1:8010` with live preview, inventory display, scan config, and low-stock alerts
- **Low-stock reorder** — When drink count drops to 2 or below, shows a restock modal and can open [Frisco.pl](https://www.frisco.pl/kategoria/soki,i,nektary) via `agent-browser`
- **MCP server** — Exposes vision tools to Cursor and other MCP clients
- **Multiple run modes** — Web server, standalone watcher, OpenCV livestream window, or interactive shell script

## Architecture

```
┌─────────────┐     ┌──────────────────┐     ┌─────────────┐
│   Webcam    │────▶│  StreamService   │────▶│   Ollama    │
│  (OpenCV)   │     │  (FastAPI app)   │     │  Qwen3-VL   │
└─────────────┘     └────────┬─────────┘     └─────────────┘
                             │
                    ┌────────┴────────┐
                    ▼                 ▼
              Web dashboard      MCP server
              (index.html)    (Cursor tools)
```

The main server (`app/main.py`) starts `StreamService` on boot. It runs two background threads:

1. **Camera worker** — Captures frames, encodes MJPEG for `/stream.mjpg`, queues frames for detection
2. **Detection worker** — Saves frames, calls Ollama to count objects, updates status, saves annotated scan images, and triggers reorder when stock is low

## Requirements

| Dependency | Used for |
|---|---|
| Python 3.13+ | Runtime |
| [uv](https://docs.astral.sh/uv/) | Package management |
| [Ollama](https://ollama.com) | Local vision model |
| `qwen3-vl:2b-instruct` | Vision model (pull with `ollama pull qwen3-vl:2b-instruct`) |
| Webcam + camera permission | Frame capture |
| `ffmpeg` | `camera-vision.sh` and `app/watcher.py` (macOS avfoundation) |
| `agent-browser` | Optional — auto-opens reorder URL in a headed browser |

## Quick start

```bash
# Install dependencies
uv sync

# Pull the vision model
ollama pull qwen3-vl:2b-instruct

# Start the server
./run-server.sh
```

Open [http://127.0.0.1:8010](http://127.0.0.1:8010) in your browser. Point the camera at drinks and watch the counter update every few seconds.

### MCP in Cursor

The project includes an MCP server configured in `.cursor/mcp.json`. Start the vision server first, then Cursor can use tools like `observe_scene`, `get_detection_status`, and `analyze_image`.

```bash
./run-server.sh   # required before MCP tools work
```

Or run the MCP server standalone:

```bash
./run-mcp.sh
```

## Configuration

Settings live in `app/config.py` and can be overridden via `.env`:

| Variable | Default | Description |
|---|---|---|
| `HOST` | `127.0.0.1` | Server bind address |
| `PORT` | `8010` | Server port |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama API endpoint |
| `VISION_MODEL` | `qwen3-vl:2b-instruct` | Model name |
| `CAMERA` | `0` | Camera device index |
| `VIDEO_SIZE` | `640x480` | Capture resolution |
| `TARGET_OBJECT` | `drink` | What to count/detect |
| `POLL_INTERVAL` | `3.0` | Seconds between scans |
| `COOLDOWN_SECONDS` | `30.0` | Min seconds between detection events |
| `LOW_STOCK_THRESHOLD` | `2` | Count at or below this triggers reorder |
| `REORDER_STORE_URL` | Frisco.pl juices | URL opened on low stock |

Captured frames are saved to `captures/` (gitignored).

## Run modes

### Web server (primary)

```bash
./run-server.sh
```

Serves the dashboard, MJPEG stream, REST API, and SSE event stream. Detection runs automatically in the background.

### Standalone watcher

Uses `ffmpeg` to capture frames and posts detection events to the API. Useful when the server is already running separately.

```bash
./run-watcher.sh
./run-watcher.sh --target bottle --interval 5
./run-watcher.sh --once
```

### OpenCV livestream window

Opens a native preview window with optional detection overlays. No web UI.

```bash
./run-livestream.sh
./run-livestream.sh --detect --target drink
./run-livestream.sh --detect --notify   # also POSTs to API
```

### Interactive shell script

Low-level capture + Ollama analysis without the Python app.

```bash
./camera-vision.sh --list-cameras
./camera-vision.sh --once "What do you see?"
CAMERA=1 ./camera-vision.sh
```

## API endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | Web dashboard |
| `GET` | `/health` | Health check |
| `GET` | `/stream.mjpg` | Live MJPEG camera stream |
| `GET` | `/api/status` | Current detection status |
| `POST` | `/api/config` | Update target, interval, cooldown, detecting |
| `POST` | `/api/observe` | Capture + analyze current frame on demand |
| `GET` | `/api/events/stream` | SSE stream (scans, detections, reorder events) |
| `POST` | `/api/detection` | Receive a detection event (from watcher/livestream) |
| `GET` | `/api/detections` | List recent detection events |
| `GET` | `/api/detections/latest` | Most recent detection |
| `POST` | `/api/reorder` | Manually trigger reorder browser action |
| `GET` | `/captures/{filename}` | Serve a saved capture image |

## MCP tools

| Tool | Description |
|---|---|
| `get_detection_status` | Current status, scene objects, and config |
| `observe_scene` | Capture current frame and analyze with vision AI |
| `list_detections` | Recent positive detection events |
| `get_latest_detection` | Most recent detection |
| `configure_detection` | Update target, interval, cooldown, or pause scanning |
| `analyze_image` | Analyze a local image file (no camera needed) |
| `vision_health` | Check server and Ollama reachability |

## Project structure

```
localhost-oai/
├── app/
│   ├── main.py              # FastAPI server + REST API
│   ├── stream_service.py    # Camera capture + detection loop
│   ├── vision.py            # Ollama vision prompts (count + detect)
│   ├── vision_client.py     # HTTP client used by MCP server
│   ├── mcp_server.py        # FastMCP server for Cursor
│   ├── browser_service.py   # Low-stock reorder via agent-browser
│   ├── watcher.py           # Standalone ffmpeg-based watcher
│   ├── livestream.py        # OpenCV native window livestream
│   ├── camera.py            # ffmpeg capture (macOS avfoundation)
│   ├── opencv_camera.py     # OpenCV camera helpers
│   ├── config.py            # Settings (pydantic-settings)
│   ├── models.py            # Detection event schemas
│   ├── schemas.py           # API request schemas
│   └── static/              # Web dashboard (HTML, CSS, JS)
├── captures/                # Saved frames and annotated scans (gitignored)
├── run-server.sh            # Start FastAPI server
├── run-mcp.sh               # Start MCP server
├── run-watcher.sh           # Start standalone watcher
├── run-livestream.sh        # Start OpenCV livestream
├── camera-vision.sh         # Interactive ffmpeg + Ollama script
├── flash-pi.sh              # Raspberry Pi OS headless flash helper
├── pyproject.toml
└── .cursor/mcp.json         # Cursor MCP configuration
```

## Low-stock reorder flow

When the drink count drops to the threshold (default: 2):

1. The web UI shows a "Running low on drinks" modal with grocery links
2. `StreamService` calls `open_juice_store()` which launches `agent-browser` to open the configured store URL
3. An SSE `reorder` event is broadcast to connected clients

Reorder only triggers when count crosses from above the threshold to at or below it (not on every scan while already low).

## Raspberry Pi deployment

`flash-pi.sh` is a helper for flashing Raspberry Pi OS with headless WiFi and SSH key setup. It is separate from the main app and intended for deploying a Pi as a remote camera node.

```bash
WIFI_SSID="MyNetwork" WIFI_PASSWORD="secret" ./flash-pi.sh /dev/disk4
```

## Development

```bash
uv sync
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8010
```

Python dependencies: FastAPI, uvicorn, httpx, opencv-python, fastmcp, pydantic-settings.
