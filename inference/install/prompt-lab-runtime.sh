#!/usr/bin/env bash
set -euo pipefail
ACTION="${1:-start}"
CONTEXT="${2:-32768}"
LAB_ROOT="${PROMPT_LAB_ROOT:-/opt/media-models/prompt-lab}"
BINARY="$LAB_ROOT/build/bin/llama-server"
PID_FILE="$LAB_ROOT/server.pid"
if [ "$ACTION" = "stop" ]; then
  if [ -f "$PID_FILE" ]; then
    LAB_PID=$(cat "$PID_FILE")
    if [[ "$LAB_PID" =~ ^[0-9]+$ ]] && [ -r "/proc/$LAB_PID/cmdline" ]; then
      COMMAND=$(tr '\0' ' ' < "/proc/$LAB_PID/cmdline")
      if [[ "$COMMAND" != *"$BINARY"* ]] || [[ "$COMMAND" != *"--port 8015"* ]]; then
        echo "PID no longer belongs to Prompt Lab; refusing to stop it" >&2
        exit 1
      fi
      kill "$LAB_PID"
      for _ in $(seq 1 50); do
        if ! kill -0 "$LAB_PID" 2>/dev/null || [ "$(awk '{print $3}' "/proc/$LAB_PID/stat" 2>/dev/null || true)" = "Z" ]; then break; fi
        sleep 0.1
      done
    fi
    rm -- "$PID_FILE"
  fi
  exit 0
fi
if [ "$ACTION" != "start" ] || ! [[ "$CONTEXT" =~ ^[0-9]+$ ]] || [ "$CONTEXT" -lt 4096 ] || [ "$CONTEXT" -gt 131072 ]; then
  echo "Usage: prompt-lab-runtime.sh start [4096..131072] | stop" >&2
  exit 1
fi
if [ ! -f "$LAB_ROOT/install-manifest.json" ] || [ ! -x "$BINARY" ]; then
  echo "Run install-prompt-lab.sh first" >&2
  exit 1
fi
if /opt/media-models/runtime/bin/python - <<'PY'
import json,sys,urllib.request
try:
    with urllib.request.urlopen('http://127.0.0.1:8015/v1/models',timeout=2) as response:
        ids=[item['id'] for item in json.load(response).get('data',[])]
    sys.exit(0 if 'qwen3.5-2b-prompt-lab' in ids else 1)
except Exception:
    sys.exit(1)
PY
then
  echo "Prompt Lab model is already ready on 8015"
  exit 0
fi
if ss -ltn | awk '{print $4}' | grep -q ':8015$'; then
  echo "Port 8015 is in use; no existing process will be stopped" >&2
  exit 1
fi
export LD_LIBRARY_PATH="/usr/local/cuda-12.8/lib64:/opt/media-models/runtime/lib/python3.10/site-packages/nvidia/cublas/lib:${LD_LIBRARY_PATH:-}"
nohup "$BINARY" -m "$LAB_ROOT/model/Qwen3.5-2B-Q8_0.gguf" \
  --mmproj "$LAB_ROOT/model/mmproj-F16.gguf" --host 127.0.0.1 --port 8015 \
  --alias qwen3.5-2b-prompt-lab --ctx-size "$CONTEXT" --n-gpu-layers 99 \
  --parallel 1 --jinja --no-context-shift --video-fps 1 --image-max-tokens 2048 \
  > "$LAB_ROOT/server.log" 2>&1 < /dev/null &
echo "$!" > "$PID_FILE"
echo "Started isolated model PID $(cat "$PID_FILE"), context $CONTEXT; check $LAB_ROOT/server.log"
