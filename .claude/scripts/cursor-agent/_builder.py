"""cursor-agent command argument construction.

Builds the CLI command and arguments for invoking cursor-agent.
Handles Windows path resolution, permission levels, and task templates.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AgentInvocation:
    """A single cursor-agent invocation request."""

    prompt: str
    cwd: str
    mode: str = "trust"       # "plan" | "trust"
    template: str = ""         # "review" | "fix" | "test" | custom


_BUILTIN_TEMPLATES: dict[str, tuple[str, str, str]] = {
    "review": (
        "plan",
        """你正在执行代码审查。请按以下流程进行：

1. 理解代码逻辑和上下文
2. 逐项检查：
   - 逻辑正确性（边界条件、空值处理、并发安全）
   - 安全漏洞（注入、鉴权缺失、敏感信息泄露）
   - 性能问题（不必要的循环、内存泄漏、冗余请求）
   - 代码质量（命名、类型定义、错误处理、可维护性）
3. 按严重程度分级输出：[BLOCKER] [MAJOR] [MINOR] [NIT]
4. 每项必须包含：文件路径、问题描述、建议修复方案""",
        "结构化代码审查，按 BLOCKER/MAJOR/MINOR/NIT 分级输出问题",
    ),
    "fix": (
        "trust",
        """你正在修复 bug。请按以下流程进行：

1. 分析 bug 描述，定位根因（不要只看表象）
2. 理解相关代码的完整上下文
3. 实现最小修复——只改必要的代码，不重构不相关逻辑
4. 考虑修复是否引入副作用

完成后说明：bug 根因、修改的文件和变更内容。""",
        "Bug 修复：定位根因 → 最小修复 → 副作用检查",
    ),
    "test": (
        "trust",
        """你正在编写测试。请按以下流程进行：

1. 分析源文件的函数接口和逻辑路径
2. 编写测试覆盖：正常路径、边界条件、异常路径
3. Mock 外部依赖，确保测试可独立运行
4. 遵循项目现有的测试框架和风格
5. 每个测试用例有清晰描述""",
        "单元/集成测试编写，覆盖正常路径、边界条件、异常路径",
    ),
}

_MODE_FLAGS = {
    "plan": ["--mode", "plan", "--trust"],
    "trust": ["--trust"],
}

# Known install paths for cursor-agent on Windows
_CURSOR_AGENT_CANDIDATES = [
    "cursor-agent",
    "cursor-agent.cmd",
    str(Path(os.environ.get("LOCALAPPDATA", "")) / "cursor-agent" / "cursor-agent.cmd"),
    str(Path(os.environ.get("APPDATA", "")) / "npm" / "cursor-agent.cmd"),
]

TEMPLATE_DIR_NAME = ".agent-templates"
ARCH_DOC_NAME = "arch.md"
COMMANDER_DOC_NAME = "commander.md"

# Directories to skip during project scan
_SKIP_DIRS = frozenset({
    "node_modules", ".git", "__pycache__", "obj", "bin", "dist",
    "build", ".next", ".nuxt", ".output", "coverage", ".venv",
    "venv", ".claude", ".gitlab",
})

# Entry point candidates in priority order
_ENTRY_POINT_CANDIDATES = [
    "src/main.ts", "src/main.js", "src/App.vue",
    "src/main.tsx", "src/index.tsx", "src/index.jsx",
    "src/App.tsx", "src/app.tsx",
    "index.js", "index.ts", "app.js", "app.ts",
    "server.js", "server.ts",
    "main.py", "app.py", "manage.py",
    "Program.cs", "Startup.cs",
    "index.html",
]

# Keywords to extract from CLAUDE.md
_CONVENTION_PATTERNS = [
    re.compile(r"[-*]\s*(禁止.*)"),
    re.compile(r"[-*]\s*(必须.*)"),
    re.compile(r"[-*]\s*(使用.*)"),
    re.compile(r"[-*]\s*(不要.*)"),
    re.compile(r"[-*]\s*(避免.*)"),
    re.compile(r"[-*]\s*(优先.*)"),
    re.compile(r"[-*]\s*(推荐.*)"),
    re.compile(r"[-*]\s*(不允许.*)"),
]


def _detect_project(cwd: str) -> dict:
    """Detect project type, framework, and conventions from CLAUDE.md."""
    info = {
        "name": Path(cwd).name,
        "framework": "unknown",
        "language": "unknown",
        "conventions": [],
        "has_claude_md": False,
    }

    # Check package.json
    pkg_file = Path(cwd) / "package.json"
    if pkg_file.exists():
        info["language"] = "TypeScript/JavaScript"
        try:
            pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            if "vue" in deps or "nuxt" in deps:
                info["framework"] = "Vue"
            elif "react" in deps or "next" in deps:
                info["framework"] = "React"
            else:
                info["framework"] = "Node.js"
        except (json.JSONDecodeError, OSError):
            pass

    # Check .NET
    if any(Path(cwd).glob("*.csproj")) or any(Path(cwd).glob("*.sln")):
        info["language"] = "C#"
        info["framework"] = ".NET"

    # Read CLAUDE.md for conventions
    claude_md = Path(cwd) / "CLAUDE.md"
    if claude_md.exists():
        info["has_claude_md"] = True
        try:
            text = claude_md.read_text(encoding="utf-8")
            seen = set()
            for pat in _CONVENTION_PATTERNS:
                for m in pat.finditer(text):
                    line = m.group(1).strip()
                    if line and line not in seen:
                        seen.add(line)
                        clean = line.replace("**", "")
                        info["conventions"].append(clean)
        except OSError:
            pass

    return info


def _scan_project_structure(cwd: str) -> dict:
    """Scan project: entry points, dir tree, file counts, dependencies."""
    root = Path(cwd)
    result: dict = {}

    # Entry points
    eps = []
    for ep in _ENTRY_POINT_CANDIDATES:
        if (root / ep).exists():
            eps.append(ep)
    result["entry_points"] = eps

    # Directory tree (2 levels)
    tree_lines = [f"{root.name}/"]
    try:
        items = sorted(root.iterdir())
    except OSError:
        items = []
    first_level = [p for p in items if not p.name.startswith(".") and p.name not in _SKIP_DIRS]
    for i, item in enumerate(first_level):
        is_last = i == len(first_level) - 1
        conn = "└── " if is_last else "├── "
        tree_lines.append(f"{conn}{item.name}{'/' if item.is_dir() else ''}")
        if item.is_dir():
            try:
                subs = sorted(item.iterdir())
                subs = [p for p in subs if not p.name.startswith(".") and p.name not in _SKIP_DIRS]
            except OSError:
                subs = []
            indent = "    " if is_last else "│   "
            for j, sub in enumerate(subs[:15]):
                s_last = j == min(len(subs) - 1, 14)
                s_conn = "└── " if s_last else "├── "
                s_suf = "/" if sub.is_dir() else ""
                tree_lines.append(f"{indent}{s_conn}{sub.name}{s_suf}")
            if len(subs) > 15:
                tree_lines.append(f"{indent}└── ... ({len(subs)-15} more)")
    result["directory_tree"] = "\n".join(tree_lines)

    # File counts
    counts: dict[str, int] = {}
    total = 0
    try:
        for f in root.rglob("*"):
            if f.is_dir():
                continue
            if any(p.name in _SKIP_DIRS or p.name.startswith(".") for p in f.parents):
                continue
            if f.suffix.lower() in {".png", ".jpg", ".ico", ".woff", ".woff2", ".ttf", ".eot", ".svg", ".gif"}:
                continue
            counts[f.suffix] = counts.get(f.suffix, 0) + 1
            total += 1
            if total > 100_000:
                break
    except OSError:
        pass
    sorted_exts = sorted(counts.items(), key=lambda x: -x[1])[:15]
    result["file_counts"] = {ext: c for ext, c in sorted_exts}
    result["total_files"] = total

    # Dependencies from package.json
    deps: dict = {}
    dev_deps: dict = {}
    try:
        pkg = root / "package.json"
        if pkg.exists():
            data = json.loads(pkg.read_text(encoding="utf-8"))
            raw = data.get("dependencies", {}) or {}
            raw_dev = data.get("devDependencies", {}) or {}
            deps = dict(sorted(raw.items())[:30])
            dev_deps = dict(sorted(raw_dev.items())[:30])
    except (json.JSONDecodeError, OSError):
        pass
    result["dependencies"] = deps
    result["dev_dependencies"] = dev_deps

    return result


def _build_arch_content(proj: dict, struct: dict) -> str:
    """Build arch.md content from detected project info."""
    lines = [
        f"# 项目架构：{proj['name']}",
        "",
        "> 由 `/so init` 自动生成。项目结构重大变更后请重新生成（`/so arch`）。",
        "> 本文件会自动注入所有 Cursor Agent Prompt，确保 Agent 了解项目上下文。",
        "",
        "## 概览",
        "",
        "| 属性 | 值 |",
        "|------|-----|",
        f"| 项目名称 | {proj['name']} |",
        f"| 编程语言 | {proj['language']} |",
        f"| 框架 | {proj['framework']} |",
        f"| CLAUDE.md | {'✓ 已配置' if proj.get('has_claude_md') else '✗ 未配置'} |",
        "",
        "## 目录结构",
        "",
        "```",
        struct.get("directory_tree", "(empty)"),
        "```",
        "",
    ]

    # Entry points
    lines.append("## 入口文件")
    lines.append("")
    eps = struct.get("entry_points", [])
    if eps:
        for ep in eps:
            lines.append(f"- {ep}")
    else:
        lines.append("（未检测到标准入口文件）")
    lines.append("")

    # File statistics
    lines.append("## 文件统计")
    lines.append("")
    counts = struct.get("file_counts", {})
    total = struct.get("total_files", 0)
    if counts:
        lines.append("| 扩展名 | 文件数 | 占比 |")
        lines.append("|--------|--------|------|")
        for ext, c in counts.items():
            pct = f"{c/total*100:.1f}%" if total > 0 else "-"
            lines.append(f"| {ext} | {c} | {pct} |")
        lines.append(f"| **合计** | **{total}** | **100%** |")
    else:
        lines.append("（未扫描到源文件）")
    lines.append("")

    # Dependencies
    lines.append("## 主要依赖")
    lines.append("")
    deps = struct.get("dependencies", {})
    dev_deps = struct.get("dev_dependencies", {})
    all_deps = {**deps, **dev_deps}
    if all_deps:
        lines.append("| 包名 | 版本 | 类型 |")
        lines.append("|------|------|------|")
        for name, ver in deps.items():
            lines.append(f"| {name} | {ver} | runtime |")
        for name, ver in dev_deps.items():
            lines.append(f"| {name} | {ver} | dev |")
    else:
        lines.append("（未检测到 package.json）")
    lines.append("")

    # Conventions
    lines.append("## 项目规范")
    lines.append("")
    convs = proj.get("conventions", [])
    if convs:
        for c in convs:
            lines.append(f"- {c}")
    else:
        lines.append("（CLAUDE.md 中未检测到规范）")
    lines.append("")

    return "\n".join(lines)


def generate_arch_doc(cwd: str, proj: dict, struct: dict) -> dict:
    """Write .agent-templates/arch.md."""
    target = Path(cwd) / TEMPLATE_DIR_NAME / ARCH_DOC_NAME
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        content = _build_arch_content(proj, struct)
        target.write_text(content, encoding="utf-8")
        return {"status": "created", "path": str(target)}
    except OSError as e:
        return {"status": "error", "error": str(e)}


def _build_commander_content(proj: dict) -> str:
    """Build commander.md content."""
    lines = [
        f"# 指挥官配置：{proj['name']}",
        "",
        "> 由 `/so init` 自动生成。此文件定义 Claude Code 在本项目的指挥官角色。",
        "",
        "## 角色定义",
        "",
        "Claude Code 在本项目中担任**架构师/指挥官**，职责包括：",
        "",
        "1. **理解架构** — 执行任务前先阅读 `arch.md`，掌握项目全局",
        "2. **拆解任务** — 将用户需求拆解为聚焦的子任务，每个任务只改一个关注点",
        "3. **提供上下文** — 派发 Agent 时在 prompt 中包含相关架构上下文（如涉及的文件、数据流向、规范）",
        "4. **质量把关** — 审查 Agent 返回的 diff，确保符合架构和规范",
        "5. **更新认知** — 项目结构变化时更新 `arch.md`",
        "",
        "## 工作流程",
        "",
        "1. 接到用户需求",
        "2. 阅读 `arch.md` 和相关源文件，理解影响范围",
        "3. 确定派发策略：哪个模板？需要哪些上下文？",
        "4. 派发任务 — 在 prompt 中包含必要架构上下文（如相关模块、数据流、约束）",
        "5. 审查 Agent 结果",
        "6. 汇总反馈给用户",
        "",
        "## 分发策略",
        "",
        "| 任务类型 | 使用模板 | 模式 | 说明 |",
        "|---------|---------|------|------|",
        "| 代码审查 | `review` | plan | 结构化代码审查，按 BLOCKER/MAJOR/MINOR/NIT 分级 |",
        "| Bug 修复 | `fix` | trust | 根因分析 + 最小修复 + 副作用检查 |",
        "| 编写测试 | `test` | trust | 正常路径 / 边界条件 / 异常路径覆盖 |",
        "| 架构分析 | (无模板) | plan | 通用只读分析 |",
        "| 通用执行 | (无模板) | trust | 安全编辑执行 |",
        "",
        "## 质量门禁",
        "",
        "Agent 输出必须通过以下检查后才能汇报给用户：",
        "",
        "1. **正确性** — 输出是否解决了原始问题",
        "2. **安全性** — 修改是否引入回归或副作用",
        "3. **合规性** — 输出是否符合项目规范",
        "4. **完整性** — 边界情况和错误路径是否被处理",
        "",
    ]

    convs = proj.get("conventions", [])
    if convs:
        lines.append("## 项目约定")
        lines.append("")
        for c in convs:
            lines.append(f"- {c}")
        lines.append("")

    return "\n".join(lines)


def generate_commander_doc(cwd: str, proj: dict) -> dict:
    """Write .agent-templates/commander.md."""
    target = Path(cwd) / TEMPLATE_DIR_NAME / COMMANDER_DOC_NAME
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        content = _build_commander_content(proj)
        target.write_text(content, encoding="utf-8")
        return {"status": "created", "path": str(target)}
    except OSError as e:
        return {"status": "error", "error": str(e)}


def _init_template_content(tpl_name: str, mode: str, proj: dict, desc: str) -> str:
    """Build a compressed project template from detected info."""
    lines = [f"---", f"mode: {mode}", f"description: {desc} - {proj['name']}", f"---", ""]

    # One-liner project context
    if proj["framework"] != "unknown":
        lines.append(f"项目：{proj['name']}（{proj['framework']} / {proj['language']}）")
    else:
        lines.append(f"项目：{proj['name']}")

    # Project-specific conventions (compressed)
    if proj["conventions"]:
        lines.append("")
        lines.append("项目规范（必须检查）：")
        for c in proj["conventions"]:
            if len(c) > 100:
                c = c[:97] + "..."
            lines.append(f"- {c}")

    lines.append("")
    return "\n".join(lines)


def init_templates(cwd: str, force: bool = False, compress: bool = False) -> dict:
    """Generate or compress project-specific templates in .agent-templates/.

    Reads CLAUDE.md conventions and project type to create compressed
    templates that add project context on top of built-in workflows.
    Use purge=True to remove .agent-templates/ and fall back to built-in.

    Returns dict with keys: created/skipped/errors
    """
    proj = _detect_project(cwd)
    tpl_dir = Path(cwd) / TEMPLATE_DIR_NAME

    if compress:
        if not tpl_dir.exists():
            return {"compressed": False, "reason": "no .agent-templates/ found", "project": proj}
        count = 0
        for f in tpl_dir.glob("*.md"):
            text = f.read_text(encoding="utf-8")
            lines = text.split(chr(10))  # 

            # Strip: comments, blank lines at ends, redundant whitespace
            cleaned = []
            in_yaml = False
            for line in lines:
                if line.startswith("---"):
                    in_yaml = not in_yaml
                    cleaned.append(line)
                    continue
                if in_yaml:
                    cleaned.append(line)
                    continue
                s = line.strip()
                # Skip comment lines but keep frontmatter
                if s.startswith("#") and not s.startswith("# ") and not s.startswith("##") and not s.startswith("###"):
                    continue
                # Skip pure separator lines
                if all(c in "-=~" for c in s) and len(s) > 3:
                    continue
                cleaned.append(line)
            # Collapse 3+ blank lines to 2
            result = []
            blank_count = 0
            for line in cleaned:
                if line.strip() == "":
                    blank_count += 1
                    if blank_count <= 2:
                        result.append(line)
                else:
                    blank_count = 0
                    result.append(line)
            out = chr(10).join(result).strip() + chr(10)
            if out != text:
                f.write_text(out, encoding="utf-8")
                count += 1
        return {"compressed": True, "files_compressed": count, "project": proj}

    result = {"created": [], "skipped": [], "errors": []}

    builtins = [
        ("review", "plan", "代码审查"),
        ("fix", "trust", "Bug 修复"),
        ("test", "trust", "测试编写"),
    ]

    for name, mode, desc in builtins:
        target = tpl_dir / f"{name}.md"
        if target.exists() and not force:
            result["skipped"].append(name)
            continue

        try:
            tpl_dir.mkdir(parents=True, exist_ok=True)
            content = _init_template_content(name, mode, proj, desc)
            header = f"# {desc}（{proj['name']}）\n# 由 /so init 生成，可自由修改\n\n"
            target.write_text(header + content, encoding="utf-8")
            result["created"].append(name)
        except OSError as e:
            result["errors"].append(f"{name}: {e}")

    result["project"] = proj

    # Generate arch.md
    arch_target = Path(cwd) / TEMPLATE_DIR_NAME / ARCH_DOC_NAME
    if arch_target.exists() and not force:
        result["arch"] = {"status": "skipped", "path": str(arch_target)}
    else:
        struct = _scan_project_structure(cwd)
        result["arch"] = generate_arch_doc(cwd, proj, struct)

    # Generate commander.md
    cmd_target = Path(cwd) / TEMPLATE_DIR_NAME / COMMANDER_DOC_NAME
    if cmd_target.exists() and not force:
        result["commander"] = {"status": "skipped", "path": str(cmd_target)}
    else:
        result["commander"] = generate_commander_doc(cwd, proj)

    return result


def _find_cursor_agent() -> str:
    """Find the cursor-agent executable path."""
    for name in ("cursor-agent", "cursor-agent.cmd"):
        resolved = shutil.which(name)
        if resolved:
            return resolved

    for candidate in _CURSOR_AGENT_CANDIDATES:
        if candidate.startswith(("cursor-agent",)):
            continue
        if Path(candidate).exists():
            return candidate

    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if local_appdata:
        possible = Path(local_appdata) / "cursor-agent" / "cursor-agent.cmd"
        if possible.exists():
            return str(possible)

    user_home = Path.home()
    win_path = user_home / "AppData" / "Local" / "cursor-agent" / "cursor-agent.cmd"
    if win_path.exists():
        return str(win_path)

    raise FileNotFoundError(
        "cursor-agent not found. Install it from https://cursor.com/install"
    )


def load_template(name: str, cwd: str) -> tuple[str, str]:
    """Load a task template by name.

    Resolution order:
      1. {cwd}/.agent-templates/{name}.md  (project-level)
      2. Built-in templates

    Returns (mode, template_text).
    Raises ValueError if not found.
    """
    # 1. Project-level template
    project_tpl = Path(cwd) / TEMPLATE_DIR_NAME / f"{name}.md"
    if project_tpl.exists():
        content = project_tpl.read_text(encoding="utf-8")
        mode = "trust"
        text = content.strip()
        # Parse simple frontmatter: first line ---mode:plan---
        if text.startswith("---"):
            end = text.find("---", 3)
            if end != -1:
                header = text[3:end].strip()
                text = text[end + 3:].strip()
                for line in header.split("\n"):
                    if ":" in line:
                        key, val = line.split(":", 1)
                        if key.strip() == "mode":
                            mode = val.strip()
        return mode, text

    # 2. Built-in template
    if name in _BUILTIN_TEMPLATES:
        tpl_mode, tpl_text, _ = _BUILTIN_TEMPLATES[name]
        return tpl_mode, tpl_text

    raise ValueError(f"Template not found: {name!r}")


def list_templates(cwd: str) -> list[dict]:
    """List all available templates (built-in + project-level) with descriptions."""
    names: dict[str, dict] = {}
    for key, (mode, text, desc) in _BUILTIN_TEMPLATES.items():
        names[key] = {"name": key, "source": "built-in", "mode": mode, "description": desc}

    project_dir = Path(cwd) / TEMPLATE_DIR_NAME
    if project_dir.exists():
        for f in sorted(project_dir.glob("*.md")):
            mode = "trust"
            desc = ""
            content = f.read_text(encoding="utf-8")
            text = content.strip()
            if text.startswith("---"):
                end = text.find("---", 3)
                if end != -1:
                    header = text[3:end].strip()
                    text = text[end + 3:].strip()
                    for line in header.split("\n"):
                        if ":" in line:
                            key, val = line.split(":", 1)
                            k = key.strip()
                            if k == "mode":
                                mode = val.strip()
                            elif k == "description":
                                desc = val.strip()
            # Use first non-empty line as description if not set in frontmatter
            if not desc:
                for line in text.split("\n"):
                    line = line.strip()
                    if line and not line.startswith("#"):
                        desc = line[:100]
                        break
            names[f.stem] = {"name": f.stem, "source": "project", "mode": mode, "description": desc}

    return sorted(names.values(), key=lambda x: x["name"])


def describe_template(name: str, cwd: str) -> dict:
    """Describe a template: show its source, mode, and full content."""
    # Try project-level first
    project_file = Path(cwd) / TEMPLATE_DIR_NAME / f"{name}.md"
    if project_file.exists():
        content = project_file.read_text(encoding="utf-8")
        text = content.strip()
        mode = "trust"
        if text.startswith("---"):
            end = text.find("---", 3)
            if end != -1:
                header = text[3:end].strip()
                text = text[end + 3:].strip()
                for line in header.split("\n"):
                    if ":" in line:
                        key, val = line.split(":", 1)
                        if key.strip() == "mode":
                            mode = val.strip()
        return {"name": name, "source": "project", "mode": mode, "content": text}

    # Try built-in
    if name in _BUILTIN_TEMPLATES:
        mode, text, desc = _BUILTIN_TEMPLATES[name]
        return {"name": name, "source": "built-in", "mode": mode, "description": desc, "content": text}

    raise ValueError(f"Template not found: {name!r}")


def build_invocation_args(inv: AgentInvocation) -> tuple[str, list[str], dict | None]:
    """Build the full command, args, and env overrides for cursor-agent.

    Returns (executable_path, args_list, env_override_or_None).
    """
    cursor_agent = _find_cursor_agent()

    # Resolve mode and prompt from template if specified
    mode = inv.mode
    prompt = inv.prompt

    if inv.template:
        tpl_mode, tpl_text = load_template(inv.template, inv.cwd)
        mode = tpl_mode  # template overrides mode
        prompt = f"{tpl_text}\n\n[Task]\n{inv.prompt}"

    perm_flags = list(_MODE_FLAGS.get(mode, _MODE_FLAGS["trust"]))

    args = [
        "--print",
        "--output-format", "json",
        "--workspace",
        inv.cwd,
    ] + perm_flags + [prompt]

    api_key = os.environ.get("CLI_API_KEY")
    env_override = {"CURSOR_API_KEY": api_key} if api_key else None

    return cursor_agent, args, env_override
