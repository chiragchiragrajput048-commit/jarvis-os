#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"

echo ""
echo "  =========================================="
echo "    Zypher Code AI Voice Assistant"
echo "  =========================================="
echo ""

if command -v python3 >/dev/null 2>&1; then
  PY_CMD="python3"
elif command -v python >/dev/null 2>&1; then
  PY_CMD="python"
else
  echo "[ERROR] Python 3.11+ not found."
  exit 1
fi

if ! command -v npm >/dev/null 2>&1; then
  echo "[ERROR] Node.js / npm not found."
  exit 1
fi

cd "$BACKEND"
if [ ! -d ".venv" ]; then
  echo "[1/4] Creating Python virtual environment..."
  "$PY_CMD" -m venv .venv
fi

echo "[2/4] Checking backend dependencies (including Floating Dot and offline voice)..."
.venv/bin/python -m pip install -r requirements.txt -q

if [ ! -f ".env" ]; then
  cp .env.example .env
  chmod 600 .env || true
  echo "[INFO] Created backend/.env (defaults to 100% Offline Mode)."
fi

cd "$FRONTEND"
if [ ! -d "node_modules" ]; then
  echo "[3/4] Installing frontend dependencies..."
  npm install
else
  echo "[3/4] Frontend dependencies ready."
fi

cleanup() {
  echo ""
  echo "Stopping JarvisOS..."
  kill "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
}
trap cleanup INT TERM EXIT

echo "[4/4] Launching Zypher Code AI Voice Assistant..."
(cd "$BACKEND" && .venv/bin/python main.py) &
BACKEND_PID=$!

(cd "$FRONTEND" && npm run dev) &
FRONTEND_PID=$!

sleep 2
if command -v open >/dev/null 2>&1; then
  open "http://localhost:5173" || true
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open "http://localhost:5173" || true
fi

echo ""
echo "  Zypher Code AI Voice Assistant is running at http://localhost:5173"
echo "  - Floating Companion Dot appears in the corner (click to talk, double-click for chat)."
echo "  - Hotkeys: Ctrl/Cmd+Shift+Space (toggle voice) | Esc x 2 (emergency stop)."
echo ""

wait
