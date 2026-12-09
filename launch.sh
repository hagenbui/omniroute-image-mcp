#!/bin/sh
# Usage: launch.sh <claude-desktop|claude-code|opencode> [path/to/image.env]
# Runs the worker on this Mac, or forwards over SSH when OMNIROUTE_IMAGE_SSH_HOST is set.
set -eu
MCP_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "${2:-$MCP_DIR/image.env}"
case "${1:-}" in
  claude-desktop|claude-code|opencode) export OMNIROUTE_IMAGE_CLIENT="$1" ;;
  *) echo 'Pass client: claude-desktop, claude-code, or opencode' >&2; exit 2 ;;
esac
if [ -n "${OMNIROUTE_IMAGE_SSH_HOST:-}" ]; then
  exec /usr/bin/python3 "$MCP_DIR/bridge.py"
fi
exec /usr/bin/python3 "$MCP_DIR/server.py"
