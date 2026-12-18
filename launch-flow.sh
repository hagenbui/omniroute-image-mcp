#!/bin/sh
# Start the installed Google Flow action server on this Mac.
set -eu

flow_actions=${OMNIROUTE_FLOW_ACTIONS:-${XDG_CONFIG_HOME:-$HOME/.config}/opencode/connectors/google_flow/actions.mjs}
if [ ! -r "$flow_actions" ] || [ ! -f "$flow_actions" ]; then
  echo 'Install the Google Flow action connector locally or set OMNIROUTE_FLOW_ACTIONS to its actions.mjs.' >&2
  exit 1
fi

flow_node=${OMNIROUTE_FLOW_NODE:-}
if [ -z "$flow_node" ]; then
  flow_node=$(PATH="$PATH:/opt/homebrew/bin:/usr/local/bin" command -v node) || flow_node=''
fi
if [ -z "$flow_node" ] && [ -r "${NVM_DIR:-$HOME/.nvm}/nvm.sh" ]; then
  # Desktop apps may start without the shell's NVM-managed Node on PATH.
  flow_node=$(set +u; . "${NVM_DIR:-$HOME/.nvm}/nvm.sh" --no-use >/dev/null; nvm which default) || flow_node=''
fi
if [ ! -x "$flow_node" ] || [ ! -f "$flow_node" ]; then
  echo 'Install Node.js or set OMNIROUTE_FLOW_NODE to its executable path.' >&2
  exit 1
fi

export FLOW_WAIT_MS=${FLOW_WAIT_MS:-40000}
exec "$flow_node" "$flow_actions"
