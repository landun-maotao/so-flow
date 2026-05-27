#!/usr/bin/env bash
# Sync repo files to ~/.claude — run from repo root
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
CLAUDE_DIR="$HOME/.claude"
FORCE=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --force|-f) FORCE=true; shift ;;
        *) echo "Unknown: $1"; exit 1 ;;
    esac
done

FILES=(
    ".claude/commands/so.md:commands/so.md"
    ".claude/scripts/cursor-agent/run.py:scripts/cursor-agent/run.py"
    ".claude/scripts/cursor-agent/_builder.py:scripts/cursor-agent/_builder.py"
    ".claude/scripts/cursor-agent/_executor.py:scripts/cursor-agent/_executor.py"
    "hooks/agent-gatekeeper.py:hooks/agent-gatekeeper.py"
)

COPIED=0
SKIPPED=0
for entry in "${FILES[@]}"; do
    src="${entry%%:*}"
    dst_rel="${entry##*:}"
    src_abs="$REPO/$src"
    dst_abs="$CLAUDE_DIR/$dst_rel"

    if [ -f "$dst_abs" ] && [ "$FORCE" = false ]; then
        echo "  skip $dst_rel (exists, use --force to overwrite)"
        SKIPPED=$((SKIPPED + 1))
        continue
    fi

    mkdir -p "$(dirname "$dst_abs")"
    cp "$src_abs" "$dst_abs"
    echo "  copy $dst_rel"
    COPIED=$((COPIED + 1))
done

echo "Done: $COPIED copied, $SKIPPED skipped"
