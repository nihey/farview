#!/usr/bin/env bash
# Give the agents of this computer farview: its skills and its MCP server. Safe to run again.
#
#   skills/install.sh [claude] [codex]     without a name, each of them that is installed
#
# It allows no computer yet: farview <computer> --agents allow
set -euo pipefail

project="$(cd "$(dirname "$0")/.." && pwd)"

if [ $# -eq 0 ]; then
  for agent in claude codex; do
    command -v "$agent" > /dev/null && set -- "$@" "$agent"
  done
  [ $# -gt 0 ] || { echo "error: neither Claude Code nor Codex is installed" >&2; exit 1; }
fi

for agent in "$@"; do
  case "$agent" in
    claude) folder="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills" scope=(--scope user) ;;
    codex) folder="${CODEX_HOME:-$HOME/.codex}/skills" scope=() ;;
    *) echo "usage: install.sh [claude] [codex]" >&2; exit 1 ;;
  esac

  mkdir -p "$folder"
  for skill in "$project"/skills/*/; do
    link="$folder/$(basename "$skill")"
    if [ -e "$link" ] && [ ! -L "$link" ]; then
      echo "error: $link is there already and is not from farview" >&2
      exit 1
    fi
    ln -sfn "${skill%/}" "$link"
  done

  "$agent" mcp get farview > /dev/null 2>&1 ||
    "$agent" mcp add "${scope[@]}" farview -- "$project/bin/farview" --mcp > /dev/null
  echo "$agent has the skills and the MCP server; start it again to use them"
done
