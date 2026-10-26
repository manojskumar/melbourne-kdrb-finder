#!/usr/bin/env bash
# Local Inspection Web Server for Melbourne KDRB Finder Portal
# Serves index.html on http://localhost:8080 to prevent browser file:// CORS issues.

echo "========================================================"
echo " Starting Melbourne KDRB Intelligence Portal"
echo " Access URL: http://localhost:8080"
echo " Press Ctrl+C to terminate the local server."
echo "========================================================"

cd "$(dirname "$0")"

if [ -x "./venv/bin/python3" ]; then
    PYTHON_BIN="./venv/bin/python3"
elif [ -x "/usr/bin/python3" ]; then
    PYTHON_BIN="/usr/bin/python3"
else
    PYTHON_BIN="python3"
fi

exec "$PYTHON_BIN" -m http.server 8080 --directory .
