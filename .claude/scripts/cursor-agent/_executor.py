"""Subprocess driver: spawn cursor-agent, consume output, shape the response.

Manages the full lifecycle of a cursor-agent subprocess:
  - Spawn with proper environment and working directory
  - Enforce wall-clock timeout
  - Capture stdout/stderr
  - Handle Windows .cmd files
  - Return structured JSON response
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from _builder import AgentInvocation, build_invocation_args

_MAX_OUTPUT_CHARS = 8 * 1024 * 1024  # 8MB safety cap

_HINTS = {
    124: "超时。增大 --timeout 或拆分任务为更小步骤",
    127: "cursor-agent 未安装，安装后重试",
}

def _hint_for(exit_code: int, status: str) -> str:
    if exit_code in _HINTS:
        return _HINTS[exit_code]
    if status == "error":
        return "执行失败。检查任务描述后重试，或使用 --mode plan 做只读分析"
    return ""


def _is_cmd_file(exe: str) -> bool:
    """Check if executable is a Windows .cmd or .bat file."""
    return exe.lower().endswith((".cmd", ".bat"))


def _try_extract_cursor_result(text: str) -> tuple[str, dict | None]:
    """Parse cursor-agent JSON output to extract the text result.

    cursor-agent --output-format json returns a JSON structure like:
      {"type":"result","subtype":"success","result":"...", ...}

    Returns (extracted_text, raw_json_dict_or_None).
    If parsing fails, returns (original_text, None).
    """
    import json as json_mod

    text = text.strip()
    try:
        parsed = json_mod.loads(text)
        if isinstance(parsed, dict) and "result" in parsed and "type" in parsed:
            # Extract the text result and add metadata
            inner = parsed.get("result", "")
            return str(inner).strip(), parsed
        return text, parsed
    except (json_mod.JSONDecodeError, ValueError):
        return text, None


def _build_response(
    cli: str,
    exit_code: int | None,
    stdout: str,
    stderr: str,
    error: str | None = None,
) -> dict:
    """Build a standardized response dict."""
    code = exit_code if exit_code is not None else 1

    # Extract text from cursor-agent JSON envelope
    extracted_text, raw_json = _try_extract_cursor_result(stdout)

    if code == 0:
        status = "success"
    elif extracted_text:
        status = "partial"
    else:
        status = "error"

    response = {
        "result": extracted_text,
        "exit_code": code,
        "status": status,
        "cli": cli,
    }

    if hint := _hint_for(code, status):
        response["hint"] = hint

    if raw_json:
        # Include cursor-agent metadata for richer processing
        if "usage" in raw_json:
            response["usage"] = raw_json["usage"]
        if "session_id" in raw_json:
            response["session_id"] = raw_json["session_id"]

    if error:
        response["error"] = error
    elif status == "error" and stderr.strip():
        response["error"] = stderr.strip()

    return response


def _error_response(cli: str, exit_code: int, message: str) -> dict:
    return {
        "result": "",
        "exit_code": exit_code,
        "status": "error",
        "cli": cli,
        "error": message,
        "hint": _hint_for(exit_code, "error"),
    }


def execute_agent(inv: AgentInvocation, timeout_ms: int = 3_600_000) -> dict:
    """Execute cursor-agent for the given invocation. Returns a response dict.

    Args:
        inv: The agent invocation parameters.
        timeout_ms: Maximum wall-clock time in milliseconds (default 60 min).

    Returns:
        dict with keys: result, exit_code, status, cli, error?
    """
    try:
        exe_path, args, env_override = build_invocation_args(inv)
    except FileNotFoundError as e:
        return _error_response("cursor-agent", 127, str(e))
    except ValueError as e:
        return _error_response("cursor-agent", 1, str(e))

    # Prepare environment
    proc_env = os.environ.copy()
    if env_override:
        proc_env.update(env_override)

    # On Windows, .cmd/.bat files need shell=True
    needs_shell = sys.platform == "win32" and _is_cmd_file(exe_path)

    # On Windows, default encoding is GBK (cp936). Force UTF-8 to handle
    # Unicode output from cursor-agent.
    encoding = "utf-8" if sys.platform == "win32" else None

    try:
        process = subprocess.Popen(
            [exe_path, *args],
            cwd=inv.cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding=encoding,
            errors="replace",
            bufsize=1,
            env=proc_env,
            shell=needs_shell,
        )
    except FileNotFoundError:
        return _error_response("cursor-agent", 127, f"Executable not found: {exe_path}")
    except OSError as e:
        return _error_response("cursor-agent", 1, f"{type(e).__name__}: {e}")

    # Single communicate() call — correct, safe with long-running tasks
    timeout_s = timeout_ms / 1000
    try:
        stdout_data, stderr_data = process.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()  # drain pipes
        return _build_response(
            "cursor-agent", 124, "", "",
            f"Timeout after {timeout_ms}ms",
        )

    code = process.returncode

    # Output cap check after completion
    out = stdout_data or ""
    if len(out) > _MAX_OUTPUT_CHARS:
        return _error_response(
            "cursor-agent", 1,
            f"Output exceeded {_MAX_OUTPUT_CHARS} characters; aborted",
        )

    return _build_response(
        "cursor-agent", code,
        out, stderr_data or "")
