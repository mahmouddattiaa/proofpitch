#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [[ ! -d ".venv" ]]; then
  echo "Virtual environment not found. Run: uv venv && uv pip install -e '.[dev]'"
  exit 1
fi

if [[ ! -f "data/proof_chunks.json" ]]; then
  echo "Building initial ProofPitch index..."
  .venv/bin/python -m app.indexer
fi

REQUESTED_PORT="${PORT:-8765}"
PORT="$(.venv/bin/python - "$REQUESTED_PORT" <<'PY'
import socket
import sys

start = int(sys.argv[1])
for p in range(start, start + 50):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", p))
            print(p)
            break
        except OSError:
            continue
else:
    raise SystemExit(f"No free port found in range {start}-{start + 49}")
PY
)"

if [[ "$PORT" != "$REQUESTED_PORT" ]]; then
  echo "Port $REQUESTED_PORT is already in use; using port $PORT instead."
fi
echo "Starting ProofPitch at http://127.0.0.1:$PORT"

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --reload
