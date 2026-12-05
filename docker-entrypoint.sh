#!/bin/sh
set -e

# Start the bundled Ollama server for the local model fallback.
# Set START_OLLAMA=0 if you point OLLAMA_API_BASE at an external Ollama.
if [ "${START_OLLAMA:-1}" = "1" ]; then
  echo "Starting Ollama..."
  ollama serve > /tmp/ollama.log 2>&1 &
  until ollama list > /dev/null 2>&1; do
    sleep 1
  done
  echo "Ollama is ready."
fi

exec uvicorn app:app --host 0.0.0.0 --port "${PORT:-9500}"
