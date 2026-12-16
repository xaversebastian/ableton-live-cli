#!/usr/bin/env bash
# Install the TechnoMCP Remote Script into Ableton's User Library.
# Usage: install-remote-script.sh [symlink|--copy]   (default: symlink)
set -euo pipefail

TOOL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$TOOL_DIR/remote_script/TechnoMCP"
DEST_DIR="$HOME/Music/Ableton/User Library/Remote Scripts"
DEST="$DEST_DIR/TechnoMCP"
MODE="${1:-symlink}"

if [[ ! -d "$SRC" ]]; then
  echo "error: source not found: $SRC" >&2
  exit 1
fi
mkdir -p "$DEST_DIR"

case "$MODE" in
  symlink)
    if [[ -L "$DEST" ]]; then
      rm "$DEST"
    elif [[ -e "$DEST" ]]; then
      echo "error: $DEST exists and is not a symlink — remove it manually first." >&2
      exit 1
    fi
    ln -s "$SRC" "$DEST"
    echo "symlinked: $DEST -> $SRC"
    ;;
  --copy|copy)
    # copy install is re-runnable: replace any prior install
    rm -rf "$DEST"
    cp -R "$SRC" "$DEST"
    rm -rf "$DEST/__pycache__"
    echo "copied:   $SRC -> $DEST"
    ;;
  *)
    echo "usage: $0 [symlink|--copy]" >&2
    exit 1
    ;;
esac

echo
echo "Next steps:"
echo "  1. Ableton -> Settings -> Link/Tempo/MIDI: set a free Control Surface"
echo "     slot to 'TechnoMCP' (Input = None, Output = None)."
echo "  2. Restart Ableton Live so the Remote Script loads."
echo "  3. If Live does not list TechnoMCP, re-run with: $0 --copy"
