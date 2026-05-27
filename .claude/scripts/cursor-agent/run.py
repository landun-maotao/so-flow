#!/usr/bin/env python3
"""run.py — Execute cursor-agent as a sub-agent from Claude Code.

Usage:
    run.py --prompt "<task>" --cwd <path> [--mode plan|trust] [--template <name>]
    run.py --doctor
    run.py --log
    run.py --list-templates --cwd <path>

Returns JSON:
    {"result": "...", "exit_code": 0, "status": "success", "cli": "cursor-agent"}
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from _builder import (AgentInvocation, _scan_project_structure, build_invocation_args,
                      describe_template, generate_arch_doc, generate_commander_doc,
                      init_templates, list_templates)
from _executor import execute_agent
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')


_LOG_DIR = Path.home() / ".claude" / "agent-log"


def _print_error(error: str, exit_code: int = 1) -> None:
    print(json.dumps({"result": "", "exit_code": exit_code, "status": "error", "error": error}))


def _log_dispatch(mode: str, template: str, prompt: str, cwd: str, result: dict,
                  duration_ms: int | None = None) -> None:
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        today = datetime.date.today().isoformat()
        log_file = _LOG_DIR / f"{today}.jsonl"
        entry = {
            "time": datetime.datetime.now().isoformat(timespec="seconds"),
            "mode": mode,
            "template": template or "",
            "prompt": prompt[:200],
            "cwd": cwd,
            "status": result.get("status"),
            "exit_code": result.get("exit_code"),
        }
        if duration_ms is not None:
            entry["duration_ms"] = duration_ms
        if result.get("error"):
            entry["error"] = result["error"][:200]
        if "usage" in result:
            entry["usage"] = result["usage"]
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _cmd_log(tail: int = 10) -> None:
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_files = sorted(_LOG_DIR.glob("*.jsonl"), reverse=True)
    if not log_files:
        print(json.dumps({"entries": [], "total": 0, "hint": "No logs yet"}))
        return
    entries = []
    for lf in log_files:
        try:
            with open(lf, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        entries.append(json.loads(line))
        except (OSError, json.JSONDecodeError):
            pass
    entries.reverse()
    total = len(entries)
    tailed = entries[-tail:] if tail < total else entries
    print(json.dumps({"entries": tailed, "total": total, "log_dir": str(_LOG_DIR)}, ensure_ascii=False))
    sys.exit(0)


def _cmd_doctor() -> None:
    checks: list[dict] = []

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    checks.append({"name": "python", "status": "ok", "detail": f"Python {py_ver} ({sys.executable})"})

    try:
        from _builder import _find_cursor_agent
        agent_path = _find_cursor_agent()
        checks.append({"name": "cursor-agent", "status": "ok", "detail": agent_path})
    except FileNotFoundError as e:
        checks.append({"name": "cursor-agent", "status": "error", "detail": str(e)})

    for mod in ["_builder", "_executor"]:
        try:
            __import__(mod)
            checks.append({"name": f"module:{mod}", "status": "ok", "detail": ""})
        except Exception as e:
            checks.append({"name": f"module:{mod}", "status": "error", "detail": str(e)})

    try:
        from _builder import _find_cursor_agent
        agent_path = _find_cursor_agent()
        result = subprocess.run(
            [agent_path, "--version"],
            capture_output=True, text=True, timeout=15,
        )
        if result.returncode == 0:
            version = (result.stdout.strip() or result.stderr.strip() or "responded")[:200]
            checks.append({"name": "smoke-test", "status": "ok", "detail": version})
        else:
            checks.append({
                "name": "smoke-test", "status": "warn",
                "detail": f"exit {result.returncode}: {result.stderr.strip()[:200]}",
            })
    except FileNotFoundError:
        checks.append({"name": "smoke-test", "status": "skip", "detail": "cursor-agent not found"})
    except subprocess.TimeoutExpired:
        checks.append({"name": "smoke-test", "status": "warn", "detail": "timed out (15s)"})
    except Exception as e:
        checks.append({"name": "smoke-test", "status": "warn", "detail": str(e)[:200]})

    settings_path = Path.home() / ".claude" / "settings.json"
    hook_configured = False
    if settings_path.exists():
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
            pre_hook = settings.get("hooks", {}).get("PreToolUse", "")
            hook_configured = "gatekeeper" in pre_hook
        except (json.JSONDecodeError, OSError):
            pass
    checks.append({
        "name": "gatekeeper",
        "status": "ok" if hook_configured else "warn",
        "detail": "configured in settings.json" if hook_configured else "not configured (optional)",
    })

    so_cmd = Path.home() / ".claude" / "commands" / "so.md"
    checks.append({
        "name": "so-command",
        "status": "ok" if so_cmd.exists() else "error",
        "detail": str(so_cmd) if so_cmd.exists() else f"missing: {so_cmd}",
    })

    cwd_arch = Path.cwd() / ".agent-templates" / "arch.md"
    checks.append({
        "name": "arch-doc",
        "status": "ok" if cwd_arch.exists() else "warn",
        "detail": str(cwd_arch) if cwd_arch.exists() else f"not found (run /so init to generate)",
    })

    log_count = 0
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_count = sum(1 for _ in _LOG_DIR.glob("*.jsonl"))
    except OSError:
        pass
    checks.append({"name": "dispatch-log", "status": "ok", "detail": f"{log_count} log files in {_LOG_DIR}"})

    overall = "ok"
    for c in checks:
        if c["status"] == "error":
            overall = "error"
            break
        if c["status"] == "warn":
            overall = "warn"

    print(json.dumps({"status": overall, "checks": checks}, ensure_ascii=False))
    sys.exit(0)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Execute cursor-agent as a sub-agent from Claude Code"
    )
    parser.add_argument("--doctor", action="store_true", help="Run pipeline health checks")
    parser.add_argument("--init", action="store_true", help="Generate project templates from CLAUDE.md")
    parser.add_argument("--force", action="store_true", help="Overwrite existing templates (use with --init)")
    parser.add_argument("--compress", action="store_true", help="Compress template files: strip comments and redundant whitespace (use with --init)")
    parser.add_argument("--arch", action="store_true", help="Generate/regenerate architecture docs (arch.md + commander.md)")
    parser.add_argument("--log", action="store_true", help="Query dispatch logs")
    parser.add_argument("--list-templates", action="store_true", help="List available templates")
    parser.add_argument("--describe", default="", metavar="TEMPLATE",
                        help="Show full template content (e.g. --describe review)")
    parser.add_argument("--tail", type=int, default=10, help="Number of log entries (default: 10)")
    parser.add_argument("--prompt", help="Task description")
    parser.add_argument("--cwd", help="Working directory (absolute path)")
    parser.add_argument(
        "--mode", default="trust", choices=["plan", "trust"],
        help="plan = read-only analysis, trust = safe-edit execution (default: trust)"
    )
    parser.add_argument(
        "--template", dest="template_flag", default="",
        help="Task template name (review, fix, test, or custom from .agent-templates/)"
    )
    parser.add_argument(
        "template_pos", nargs="?", default="",
        help="Template name (positional shorthand for --template)"
    )
    parser.add_argument(
        "--timeout", type=int, default=3_600_000,
        help="Timeout in ms (default: 3600000, 60 minutes)"
    )

    args = parser.parse_args()

    if args.doctor:
        _cmd_doctor()
        return

    if args.log:
        _cmd_log(args.tail)
        return


    if args.init:
        if not args.cwd:
            _print_error("--cwd is required for --init")
            sys.exit(1)
        result = init_templates(args.cwd, force=args.force, compress=args.compress)
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0)

    if args.arch:
        if not args.cwd:
            _print_error("--cwd is required for --arch")
            sys.exit(1)
        from _builder import _detect_project, ARCH_DOC_NAME, COMMANDER_DOC_NAME
        tpl_dir = Path(args.cwd) / ".agent-templates"
        proj = _detect_project(args.cwd)
        arch_target = tpl_dir / ARCH_DOC_NAME
        cmd_target = tpl_dir / COMMANDER_DOC_NAME

        if arch_target.exists() and not args.force:
            arch_result = {"status": "skipped", "path": str(arch_target)}
        else:
            struct = _scan_project_structure(args.cwd)
            arch_result = generate_arch_doc(args.cwd, proj, struct)

        if cmd_target.exists() and not args.force:
            cmd_result = {"status": "skipped", "path": str(cmd_target)}
        else:
            cmd_result = generate_commander_doc(args.cwd, proj)

        result = {"project": proj, "arch": arch_result, "commander": cmd_result}
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0)

    if args.list_templates:
        if not args.cwd:
            _print_error("--cwd is required for --list-templates")
            sys.exit(1)
        templates = list_templates(args.cwd)
        print(json.dumps({"templates": templates, "hint": "Use --template <name> to use a template"}, ensure_ascii=False))
        sys.exit(0)

    if args.describe:
        if not args.cwd:
            _print_error("--cwd is required for --describe")
            sys.exit(1)
        try:
            info = describe_template(args.describe, args.cwd)
            print(json.dumps(info, ensure_ascii=False))
        except ValueError as e:
            _print_error(str(e))
        sys.exit(0)

    # Positional template overrides --template flag
    template_name = args.template_pos or args.template_flag

    if not args.prompt:
        _print_error("--prompt is required")
        sys.exit(1)
    if not args.cwd:
        _print_error("--cwd is required")
        sys.exit(1)
    if not os.path.isabs(args.cwd):
        _print_error("cwd must be an absolute path")
        sys.exit(1)
    if not os.path.isdir(args.cwd):
        _print_error(f"cwd does not exist: {args.cwd}")
        sys.exit(1)

    inv = AgentInvocation(
        prompt=args.prompt,
        cwd=args.cwd,
        mode=args.mode,
        template=template_name,
    )

    t0 = time.monotonic()
    result = execute_agent(inv, timeout_ms=args.timeout)
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    _log_dispatch(args.mode, template_name, args.prompt, args.cwd, result, duration_ms=elapsed_ms)


    print(json.dumps(result, ensure_ascii=False))
    sys.exit(0 if result["status"] == "success" else 1)


if __name__ == "__main__":
    main()
