#!/usr/bin/env python3
"""agent-gatekeeper.py — PreToolUse hook for Claude Code.

Soft gatekeeper: when Claude tries to write significant code directly
(Edit/Write/MultiEdit/NotebookEdit > N lines), prints a reminder to
consider using `/so` instead, but does NOT block the operation.

Enforces the discipline: "Claude thinks, Cursor Agent writes code."

Install in ~/.claude/settings.json:
    "hooks": {
        "PreToolUse": "python ~/.claude/hooks/agent-gatekeeper.py"
    }

Environment (set by Claude Code hook system):
    CLAUDE_HOOK_TYPE       = "PreToolUse"
    CLAUDE_HOOK_TOOL_NAME  = tool being used (Edit, Write, etc.)
    CLAUDE_HOOK_TOOL_INPUT = JSON of tool input
"""

import json
import os
import sys

# Tools that write code (not read-only tools)
_WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

# Minimum lines of added/modified code before warning
_MIN_SIGNIFICANT_LINES = 10


def _estimate_significant_lines(tool_input: dict) -> int:
    """Estimate how many lines of 'real code' this operation touches."""
    total = 0

    # Edit tool: old_string + new_string
    if "old_string" in tool_input:
        lines = tool_input.get("old_string", "").count("\n") + 1
        total += lines
    if "new_string" in tool_input:
        lines = tool_input.get("new_string", "").count("\n") + 1
        total += max(lines, 0)

    # Write tool: content
    if "content" in tool_input:
        lines = tool_input.get("content", "").count("\n") + 1
        total += lines

    return total


def _get_env(key: str, default: str = "") -> str:
    """Read env var, handling both CLAUDE_HOOK_* and CLAUDE_* naming."""
    return os.environ.get(key) or os.environ.get(
        key.replace("CLAUDE_HOOK_", "CLAUDE_"), default
    )


def main() -> None:
    hook_type = _get_env("CLAUDE_HOOK_TYPE")
    if hook_type != "PreToolUse":
        sys.exit(0)

    tool_name = _get_env("CLAUDE_HOOK_TOOL_NAME", "")
    if tool_name not in _WRITE_TOOLS:
        sys.exit(0)

    tool_input_raw = _get_env("CLAUDE_HOOK_TOOL_INPUT", "{}")
    try:
        tool_input = json.loads(tool_input_raw) if tool_input_raw else {}
    except json.JSONDecodeError:
        sys.exit(0)

    significant_lines = _estimate_significant_lines(tool_input)
    if significant_lines < _MIN_SIGNIFICANT_LINES:
        sys.exit(0)

    # Soft warning: print to stderr, exit 0 (allow)
    print(
        f"[gatekeeper] 这次改动了约 {significant_lines} 行代码，"
        f"是否考虑用 /so 替代？\n"
        f"  /so review    — 代码审查\n"
        f"  /so fix       — 修复 bug\n"
        f"  /so test      — 编写测试\n"
        f"  /so exec      — 执行其他任务\n"
        f"[gatekeeper] 继续执行 (exit 0)",
        file=sys.stderr,
        flush=True,
    )
    sys.exit(0)


if __name__ == "__main__":
    main()
