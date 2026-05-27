# Claude ↔ Cursor Agent 工作流 — 代码审查与调优方案

> 基于当前仓库（与 `~/.claude` 镜像一致的 5 个文件）  
> 生成日期：2026-05-28  
> 运行时真相来源：`C:\Users\ts\.claude\`

---

## 1. 当前仓库结构

```
I:\projects\workflow\
├── .claude/
│   ├── commands/so.md              ← Claude Code 命令入口（触发名：/so）
│   └── scripts/cursor-agent/
│       ├── run.py                  ← 主入口
│       ├── _builder.py             ← CLI 构造 + 模板
│       └── _executor.py            ← 子进程 + 超时 + JSON 解析
└── hooks/
    └── agent-gatekeeper.py         ← PreToolUse 软提醒
```

全局运行时路径：`~/.claude/`（与本仓库对应路径应保持一致）。

---

## 2. 架构与数据流

```
用户
  → Claude Code（指挥官）
  → /so <template|plan|exec> <task>     （so.md 引导）
  → python ~/.claude/scripts/cursor-agent/run.py
       → _builder：加载模板 / 拼 cursor-agent 参数
       → _executor：spawn 子进程
  → cursor-agent --print --output-format json --workspace <cwd> ...
  → JSON 回传 Claude Code
  → 可选：agent-gatekeeper 在大段 Edit 时 stderr 提醒
```

### 2.1 内置模板

| 模板 | 模式 | 权限意图 |
|------|------|----------|
| `review` | `plan` | 只读审查 |
| `fix` | `trust` | 可写修复 |
| `test` | `trust` | 可写测试 |

项目级覆盖：`{project}/.agent-templates/<name>.md`（frontmatter 可声明 `mode`）。

### 2.2 CLI 构造（当前实现）

```python
args = [
    "--print",
    "--output-format", "json",
    "--workspace", inv.cwd,
] + perm_flags + [prompt]
```

`perm_flags`：

- `plan` → `["--mode", "plan", "--trust"]`
- `trust` → `["--trust"]`

---

## 3. 代码审查结论

### 3.1 已具备的能力

| 能力 | 位置 | 说明 |
|------|------|------|
| 健康检查 | `run.py --doctor` | Python、cursor-agent、模块、smoke、gatekeeper、日志目录 |
| 分发日志 | `~/.claude/agent-log/*.jsonl` | 记录 mode、template、prompt、status、usage |
| 项目模板初始化 | `run.py --init` | 从 CLAUDE.md 生成 `.agent-templates/` |
| 模板列表/详情 | `--list-templates` / `--describe` | |
| Windows 适配 | `_builder._find_cursor_agent`、`_executor` UTF-8 / shell=True | |
| 超时与 OOM 保护 | `_executor` 默认 10min、8MB 上限 | |
| 结构化返回 | `success` / `partial` / `error` + `usage` | |

### 3.2 已确认的问题

#### P0 — 一致性与正确性

| ID | 问题 | 位置 | 影响 |
|----|------|------|------|
| **#1** | 命令名不一致：`so.md` frontmatter 为 `name: so`，正文全是 `/agent` | `so.md` | 用户与 Claude 可能用错命令 |
| **#2** | Gatekeeper 仍提示 `/agent list`、`bug-fixer` 等旧角色 | `agent-gatekeeper.py` | 软提醒无效或误导 |
| **#3** | 模板不存在时静默回退为普通 prompt | `_builder.py` L395–401 `except ValueError: pass` | 以为走了 review，实际未加载模板 |
| **#4** | 日志 `mode` 记的是 `args.mode`，非模板解析后的有效 mode | `run.py` L257 `_log_dispatch(args.mode, ...)` | 分析日志时误判 plan/trust |
| **#5** | `--focus` 仅在文档出现，`run.py` 未实现 | `so.md` L274–283 | 文档虚假能力 |
| **#6** | `doctor` 未检查 `commands/so.md` 是否存在 | `run.py _cmd_doctor` | 命令缺失时 doctor 仍可能 warn 而非 error |

#### P1 — 运维与体验

| ID | 问题 | 说明 |
|----|------|------|
| **#7** | 无安装/同步脚本 | 换机或重装需手拷 5 个文件 |
| **#8** | 失败时 JSON 无 `hint` | 指挥官需自行猜 124/127/1 的处理方式 |
| **#9** | 历史派发失败率偏高 | `agent-log` 曾出现约 50% error/超时，需任务粒度与 timeout 规范 |

#### P2 — 小项

| ID | 问题 | 位置 |
|----|------|------|
| **#10** | 未使用的 `import time` | `run.py` L22 |
| **#11** | `plan` 同时传 `--mode plan` 与 `--trust` | 需对照 cursor-agent 文档确认是否为 headless 故意设计 |

---

## 4. 调优方案（仅方案，未实施）

### 4.1 P0 — 建议优先做

| 编号 | 方案 | 解决问题 | 改动范围（预估） |
|------|------|----------|------------------|
| **A** | `so.md` 全文 `/agent` → `/so`；表格中 exec 与 `trust` 用语统一 | #1 | 1 文件 |
| **B** | Gatekeeper 文案改为 `/so help`、`/so review`、`/so fix`、`/so exec` | #2 | 1 文件 |
| **C** | 删除 `_builder` 中模板 `pass` 回退；或在 `run.py` 派发前 `load_template` 校验，失败即 JSON 报错并列出可用模板 | #3 | `run.py` + `_builder.py` |
| **D** | 日志与 `_log_dispatch` 记录**有效 mode**（模板解析后） | #4 | `run.py`（可选 `_builder` 返回 effective_mode） |
| **E** | `--focus` 二选一：① 删除 `so.md` 相关段落；② `run.py` 增加 `--focus`，拼入 prompt 前缀 | #5 | 1–2 文件 |
| **F** | `doctor` 增加 `so-command` 检查：`~/.claude/commands/so.md` | #6 | `run.py` |
| **G** | 增加最小 `install.sh` + `install.ps1`：仅复制 5 个文件到 `~/.claude`，支持 `--force` | #7 | 2 文件 |

**建议落地顺序：** `A → B → C → D → F → G → E（若需要 focus）`

### 4.2 P1 — 体验与可观测性

| 编号 | 方案 | 目的 |
|------|------|------|
| **H** | 失败响应增加 `hint` 字段（按 `exit_code` / `status`） | 减少重试猜测 |
| **I** | `so.md` 补充：任务粒度、超时 `--timeout`、review 勿用过大范围 | 降低 #9 失败率 |
| **J** | jsonl 增加 `duration_ms`、简短 `error` 摘要 | 便于 `/so log` 分析 |
| **K** | `sync-from-global.ps1` / `sync-to-global.ps1`（或 bash 版） | 固化「仓库 ↔ ~/.claude」镜像流程 |

### 4.3 P2 — 可选（确认长期采用后再做）

| 编号 | 方案 | 说明 |
|------|------|------|
| **L** | Gatekeeper hard 模式（exit non-0） | 按项目目录开关 |
| **M** | `so.md` 写死审核循环：fix/exec 后必须 review diff，最多 3 轮 | 质量闭环 |
| **N** | 项目 `CLAUDE.md` 自动化表（审查→`/so review` 等） | 与 PayCenter memory 对齐 |
| **O** | 恢复 `agent-defs` 角色目录 | 与模板模型二选一，不建议两套并存 |
| **P** | 根目录 `README.md`：说明真相在 `~/.claude`、本仓库为镜像 |  onboarding |

### 4.4 不建议现在做

- 重做并行编排引擎或复杂多 Agent 平台  
- 在未修复 #3 / #4 前大量新增模板或角色  
- 与 Cursor IDE 内置 Task 全面对标后做大架构迁移  

---

## 5. 同步与发布约定（建议）

```
开发流程建议：

1. 在 ~/.claude 验证改动（Claude Code 实际运行）
2. sync-from-global → 拉回 I:\projects\workflow
3. git commit
4. 其他机器：git pull + sync-to-global 或 install.sh --force
```

**原则：** `~/.claude` = 运行时真相；`I:\projects\workflow` = 可版本化镜像。

---

## 6. 验证清单（改完后）

- [ ] `python ~/.claude/scripts/cursor-agent/run.py --doctor` → 含 `so-command: ok`
- [ ] 错误模板名 → 明确 JSON 错误，非静默 trust
- [ ] `/so review` 后 jsonl 中 `mode` 为 `plan`
- [ ] `so.md` 与 gatekeeper 文案均为 `/so`
- [ ] `bash install.sh --force` 后 Claude Code 重启可触发 `/so`

---

## 7. 附录：关键代码位置

| 主题 | 文件 | 行号（约） |
|------|------|------------|
| 模板静默回退 | `_builder.py` | 395–401 |
| 派发日志 mode | `run.py` | 257 |
| Gatekeeper 文案 | `agent-gatekeeper.py` | 79–86 |
| `--focus` 文档 | `so.md` | 274–283 |
| CLI `--print` | `_builder.py` | 405–410 |

---

## 8. 修订记录

| 日期 | 说明 |
|------|------|
| 2026-05-28 | 初版：基于镜像后 5 文件代码审查 |
