#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "── WebScraper Setup ──────────────────────────────────"

# Check Python
if ! command -v python3 &>/dev/null; then
  echo "ERROR: python3 not found. Install Python 3.10+ and retry."
  exit 1
fi

# Create virtualenv if needed
if [ ! -d ".venv" ]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
fi

source .venv/bin/activate

# Install dependencies
echo "Installing dependencies..."
pip install -q -r requirements.txt

# Install Playwright browsers (only if not already installed)
if [ ! -d "$HOME/.cache/ms-playwright" ] && [ ! -d "$HOME/Library/Caches/ms-playwright" ]; then
  echo "Installing Playwright browsers (one-time, ~300 MB)..."
  python -m playwright install chromium
else
  echo "Playwright browsers already installed."
fi

echo ""
echo "── Starting server at http://localhost:8000 ──────────"
echo "   Press Ctrl+C to stop."
echo ""

# Open browser after short delay (macOS)
if command -v open &>/dev/null; then
  (sleep 1.5 && open http://localhost:8000) &
fi

python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
