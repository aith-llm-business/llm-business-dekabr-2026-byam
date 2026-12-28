#!/bin/zsh
set -e
cd "$(dirname "$0")"
url=http://127.0.0.1:8765
if curl -fsS "$url/api/config" 2>/dev/null | grep -q '"selector"'; then
  open "$url"
  exit
fi
if [[ ! -x .venv/bin/python ]]; then
  if command -v uv >/dev/null; then
    uv venv --python 3.13
    uv pip install -r requirements.txt
  else
    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
  fi
fi
( for attempt in {1..60}; do
    if curl -fsS "$url/api/config" 2>/dev/null | grep -q '"selector"'; then
      open "$url"
      break
    fi
    sleep 1
  done ) &
exec .venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8765
