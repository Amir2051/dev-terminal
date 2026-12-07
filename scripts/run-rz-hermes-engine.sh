#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
: ": "${RZ_HERMES_ENGINE_ROOT:?Set RZ_HERMES_ENGINE_ROOT to the isolated Hermes checkout}""
: ": "${RZ_HERMES_PYTHON:?Set RZ_HERMES_PYTHON to the isolated Hermes Python interpreter}""
ENGINE_ROOT="$RZ_HERMES_ENGINE_ROOT"
PYTHON="$RZ_HERMES_PYTHON"
ENV_FILE="${RZ_HERMES_ENV_FILE:-$ROOT/.rz-hermes-engine.env}"

if [[ ! -x "$PYTHON" ]]; then
  echo "Configured RZ_HERMES_PYTHON is not executable." >&2
  exit 2
fi
if [[ ! -d "$ENGINE_ROOT" ]]; then
  echo "Configured RZ_HERMES_ENGINE_ROOT does not exist." >&2
  exit 2
fi
if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing private RZ Hermes environment file: $ENV_FILE" >&2
  exit 2
fi

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

# Fail closed: the RZ engine must never be pointed at SafeNestT production DB/port.
"$PYTHON" - <<'PY'
import os, sys
from urllib.parse import urlsplit
u=urlsplit(os.getenv("SAFENESTT_DATABASE_URL", ""))
valid=(os.getenv("MODE")=="development" and os.getenv("DB_HOST")=="127.0.0.1"
       and os.getenv("DB_PORT")=="55432" and os.getenv("DB_NAME")=="safenestt_ai_test"
       and u.scheme=="postgresql" and u.hostname=="127.0.0.1" and u.port==55432
       and u.path=="/safenestt_ai_test")
if not valid:
    print("Refusing to start RZ Hermes: only 127.0.0.1:55432/safenestt_ai_test is allowed.", file=sys.stderr)
    raise SystemExit(2)
print("RZ Hermes database safety gate: PASS (dedicated test DB).")
PY

if ss -ltn 2>/dev/null | grep -q '127.0.0.1:8007'; then
  echo "RZ Hermes isolated engine is already listening on 127.0.0.1:8007."
  exit 0
fi

cd "$ENGINE_ROOT"
exec "$PYTHON" -m uvicorn safenestt.api.app:app --host 127.0.0.1 --port 8007 --workers 1 --log-level info
