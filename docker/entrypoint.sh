#!/bin/sh
set -e
if [ ! -f "$EVOLVEX_DB" ]; then
  echo "No database at $EVOLVEX_DB — generating synthetic data..."
  python -m data_generator.generate --out "$(dirname "$EVOLVEX_DB")"
fi
cd /app/backend
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
