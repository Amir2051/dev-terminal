#!/usr/bin/env bash
set -u

APP_URL="${DEV_TERMINAL_API_URL:-http://127.0.0.1:8000}"
QUEUE_TOKEN="${TERMINAL_QUEUE_TOKEN:-}"
# Keep the shell dispatcher aligned with the local API workspace root. Set
# DEV_TERMINAL_PROJECTS_DIR explicitly when the API is configured to another root.
PROJECTS_DIR="${DEV_TERMINAL_PROJECTS_DIR:-$HOME}"

# Execute only locally defined tools. Never evaluate text received over HTTP.
_dev_terminal_run_tool() {
  local tool_id="$1" project_b64="${2:-}" project="" projects_root="" candidate="" resolved="" resolved_parent="" pytest_python="python3"
  case "$tool_id" in
    pwd)
      printf '\n\033[1;36m[dev-terminal tool]\033[0m $ pwd\n'
      command pwd
      ;;
    list-files|git-status|git-log|git-diff|pytest|ruff|git-fetch|git-pull|git-diff-check|git-changed-files|git-untracked|git-branches|git-head-summary)
      [[ -n "$project_b64" ]] || { printf '[dev-terminal] Missing project; refusing tool.\n' >&2; return 1; }
      project="$(printf '%s' "$project_b64" | base64 --decode 2>/dev/null)" || return 1
      [[ -n "$project" && "$project" != "." && "$project" != ".." && "$project" != */* && "$project" != *\\* && "$project" != *$'\n'* ]] || {
        printf '[dev-terminal] Invalid project name; refusing tool.\n' >&2; return 1;
      }
      projects_root="$(realpath -e -- "$PROJECTS_DIR" 2>/dev/null)" || { printf '[dev-terminal] Projects directory unavailable.\n' >&2; return 1; }
      candidate="$projects_root/$project"
      [[ ! -L "$candidate" && -d "$candidate" && -d "$candidate/.git" ]] || {
        printf '[dev-terminal] Project must be a direct, non-symlink Git directory.\n' >&2; return 1;
      }
      resolved="$(realpath -e -- "$candidate" 2>/dev/null)" || return 1
      resolved_parent="$(dirname -- "$resolved")"
      [[ "$resolved_parent" == "$projects_root" ]] || { printf '[dev-terminal] Project escaped the projects directory.\n' >&2; return 1; }
      cd -- "$resolved" || return 1
      if [[ -x .venv/bin/python ]]; then pytest_python=".venv/bin/python"; elif [[ -x venv/bin/python ]]; then pytest_python="venv/bin/python"; fi
      printf '\n\033[1;35m[dev-terminal]\033[0m Project: %s (%s)\n' "$project" "$resolved"
      case "$tool_id" in
        list-files) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ ls -la\n' ;;
        git-status) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git status --short --branch\n' ;;
        git-log) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git --no-pager log -10 --oneline --decorate\n' ;;
        git-diff) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git --no-pager diff --stat\n' ;;
        pytest) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ %s -m pytest -q\n' "$pytest_python" ;;
        ruff) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ ruff check .\n' ;;
        git-fetch) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git fetch --all --prune\n' ;;
        git-pull) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git pull --ff-only\n' ;;
        git-diff-check) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git diff --check\n' ;;
        git-changed-files) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git diff --name-only\n' ;;
        git-untracked) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git ls-files --others --exclude-standard\n' ;;
        git-branches) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git branch --list\n' ;;
        git-head-summary) printf '\n\033[1;36m[dev-terminal tool]\033[0m $ git --no-pager show --stat --oneline --decorate HEAD\n' ;;
      esac
      case "$tool_id" in
        list-files) command ls -la ;;
        git-status) command git status --short --branch ;;
        git-log) command git --no-pager log -10 --oneline --decorate ;;
        git-diff) command git --no-pager diff --stat ;;
        pytest) "$pytest_python" -m pytest -q ;;
        ruff) command ruff check . ;;
        git-fetch) command git fetch --all --prune ;;
        git-pull) command git pull --ff-only ;;
        git-diff-check) command git diff --check ;;
        git-changed-files) command git diff --name-only ;;
        git-untracked) command git ls-files --others --exclude-standard ;;
        git-branches) command git branch --list ;;
        git-head-summary) command git --no-pager show --stat --oneline --decorate HEAD ;;
      esac
      ;;
    *)
      printf '[dev-terminal] Unknown tool ID %q; refusing execution.\n' "$tool_id" >&2
      return 1
      ;;
  esac
}

_dev_terminal_report_activity() {
  local event_id="$1" phase="$2" exit_code="${3:-}"
  [[ -n "$QUEUE_TOKEN" && -n "$event_id" ]] || return 0
  python3 -c 'import json,sys; print(json.dumps({"event_id":sys.argv[1],"phase":sys.argv[2],"exit_code":int(sys.argv[3]) if sys.argv[3] else None}))' \
    "$event_id" "$phase" "$exit_code" | curl --silent --max-time 1 -X POST \
      -H "X-Terminal-Queue-Token: ${QUEUE_TOKEN}" -H 'Content-Type: application/json' \
      --data-binary @- "${APP_URL}/api/terminal/activity" >/dev/null 2>&1 || true
}

_dev_terminal_poll_queue() {
  local payload encoded event_id tool_id project_b64 result_code
  [[ -n "$QUEUE_TOKEN" ]] || return 0
  payload="$(curl --silent --show-error --max-time 1 -H "X-Terminal-Queue-Token: ${QUEUE_TOKEN}" "${APP_URL}/api/terminal/next-command" 2>/dev/null)" || return 0
  # Use base64 for project names; never evaluate data received over HTTP.
  encoded="$(printf '%s' "$payload" | python3 -c 'import base64,json,sys; d=json.load(sys.stdin); t=d.get("tool"); print("|".join([(t.get("event_id", "") if isinstance(t,dict) else ""),(t.get("tool_id", "") if isinstance(t,dict) else ""),(base64.b64encode((t.get("project") or "").encode()).decode() if isinstance(t,dict) else "")]))' 2>/dev/null)" || return 0
  IFS='|' read -r event_id tool_id project_b64 <<< "$encoded"
  [[ -n "${tool_id:-}" && -n "${event_id:-}" ]] || return 0
  _dev_terminal_report_activity "$event_id" running
  _dev_terminal_run_tool "$tool_id" "${project_b64:-}"
  result_code=$?
  if [[ "$result_code" -eq 0 ]]; then
    _dev_terminal_report_activity "$event_id" completed 0
    printf '\n\033[2m[dev-terminal tool finished · exit 0]\033[0m\n'
  else
    _dev_terminal_report_activity "$event_id" failed "$result_code"
    printf '\n\033[1;31m[dev-terminal tool failed · exit %s]\033[0m\n' "$result_code"
  fi
}

export QUEUE_TOKEN APP_URL PROJECTS_DIR
export -f _dev_terminal_run_tool _dev_terminal_report_activity _dev_terminal_poll_queue
export PROMPT_COMMAND="_dev_terminal_poll_queue${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
exec bash --noprofile --norc -i
