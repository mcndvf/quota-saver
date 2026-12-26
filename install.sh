#!/usr/bin/env bash
# quota-saver installer. Everything after "--" is passed to `quota_saver.py setup`, for example:
#   curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh | bash -s -- --hub
set -euo pipefail
URL="${QUOTA_SAVER_URL:-https://raw.githubusercontent.com/mcndvf/quota-saver/main/quota_saver.py}"

main() {
  PY=""
  for p in /usr/bin/python3 python3; do
    if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then PY="$p"; break; fi
  done
  [ -n "$PY" ] || { echo "quota-saver needs Python 3.9 or newer." >&2; exit 1; }
  if [ ! -d "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" ] && [ ! -d "${CODEX_HOME:-$HOME/.codex}" ]; then
    echo "Run Claude Code or Codex once first, then run this again." >&2; exit 1
  fi
  tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
  curl -fsSL "$URL" -o "$tmp/quota_saver.py"
  "$PY" -c 'import ast, sys; ast.parse(open(sys.argv[1], encoding="utf-8").read())' "$tmp/quota_saver.py"
  "$PY" "$tmp/quota_saver.py" setup "$@" </dev/null
}
main "$@"
