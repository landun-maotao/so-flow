---
name: so
description: "Dispatch tasks to Cursor Agent. Use when the user says /so, wants to delegate to Cursor Agent, or needs analysis/fix/test work done."
allowed-tools: Bash
---

# Agent — Claude Code ↔ Cursor Agent 任务分发

将任务派发给 Cursor Agent 在独立上下文中执行。支持任务模板（review / fix / test）。

## 快速使用

```
/so init [--force|--compress] → 生成项目模板 + 架构文档
/so arch [--force]       → 仅重生成架构文档
/so doctor                → 链路健康检查
/so log                   → 查询分发历史
/so help                  → 查看帮助和高级用法
/so review <path/task>    → 代码审查（模板 + plan 模式）
/so fix <description>     → 修复 bug（模板 + exec 模式）
/so test <description>    → 写测试（模板 + exec 模式）
/so plan <task>           → 通用分析（plan 模式，无模板）
/so exec <task>           → 通用执行（exec 模式，无模板）
```

示例:
```
/so review "src/views/main/accountAssets"
/so fix "保存 channelConfig 时空指针异常"
/so test "api/core/user.ts 的 getUserList"
/so plan "分析支付模块的架构设计"
/so exec "重构 carousel 组件的状态管理"
```

## 脚本路径

`{SKILL_DIR}/../scripts/cursor-agent/run.py`

## 模板系统

模板是结构化的 prompt 前缀，内置 3 个高频模板：

| 模板 | 模式 | 用途 |
|------|------|------|
| `review` | plan | 结构化代码审查，按 BLOCKER/MAJOR/MINOR/NIT 分级输出 |
| `fix` | exec | Bug 修复流程：定位根因 → 最小修复 → 副作用检查 |
| `test` | exec | 测试编写：正常路径 → 边界条件 → 异常路径 |

### 项目级模板

可以在项目目录创建 `.agent-templates/` 目录添加自定义模板，优先级高于内置:

```
{project}/.agent-templates/
  ├── review.md        覆盖内置 review 模板
  ├── security.md      自定义安全审查模板
  └── api-check.md     自定义 API 检查模板
```

模板文件格式:

```markdown
---
mode: plan
---

你的自定义 prompt 内容...
```

然后通过 `/so <template> <task>` 直接调用。例如项目级模板 security：

```
/so security "审查 auth 登录模块"
```

等价于：

```
python <script_path> security --prompt "审查 auth 登录模块" --cwd <path>
```

## 命令

### /so doctor

检查整条链路的健康状况：

```bash
python <script_path> --doctor
```

### /so init

从项目的 CLAUDE.md 生成项目模板，或清理模板回归内置。

```bash
# 首次生成
python <script_path> --init --cwd <path>

# 覆盖重新生成
python <script_path> --init --cwd <path> --force

# 精简模板，去除冗余
python <script_path> --init --cwd <path> --compress
```

执行流程（生成模式）：
1. 检测项目类型（Vue / React / .NET / Node.js）
2. 读取 CLAUDE.md 提取规范（禁止/必须/使用/避免等）
3. 在 .agent-templates/ 下生成 review.md、fix.md、test.md
4. 每个模板仅含项目上下文 + 规范，不重复通用流程

`--compress` 模式精简模板：去除注释、压缩空行、保留核心内容。

### /so arch

生成/重生成项目架构文档（`.agent-templates/arch.md` + `commander.md`）。仅重新生成架构相关文件，不影响模板：

```bash
python <script_path> --arch --cwd <path>
```

`--force` 覆盖已存在的架构文档：

```bash
python <script_path> --arch --cwd <path> --force
```

### 架构文档说明

`/so init` 和 `/so arch` 会生成两个文件：

| 文件 | 用途 |
|------|------|
| `.agent-templates/arch.md` | 项目架构全景：技术栈、目录结构、入口文件、文件统计、依赖、规范（供指挥官阅读） |
| `.agent-templates/commander.md` | 指挥官角色定义：Claude Code 在此项目的分发策略和工作流程 |

**使用方式**：
- Claude Code（指挥官）在派发任务前先阅读 `arch.md` 理解项目全局
- 派发 Agent 时，指挥官在 prompt 中包含相关的架构上下文（如涉及的文件、数据流、约束）
- Agent 只执行具体任务，不需要全量架构知识
- 质量门禁由指挥官把关

**重新生成**：项目结构发生重大变更（新增模块、更换框架等）后，运行 `/so arch --force` 更新。

### /so log

查询分发历史记录（最近 10 条）：

```bash
python <script_path> --log --tail 10
```

### /so help

查看可用模板和系统状态：

```bash
# 列出所有模板（含描述、来源、模式）
python <script_path> --list-templates --cwd <path>

# 查看某个模板的完整内容
python <script_path> --describe review --cwd <path>
```

返回示例:

```json
{"templates": [
  {"name": "review", "source": "built-in", "mode": "plan",
   "description": "结构化代码审查，按 BLOCKER/MAJOR/MINOR/NIT 分级输出问题"},
  {"name": "security", "source": "project", "mode": "plan",
   "description": "自定义安全审查模板"}
]}

### /so <template> <task>

模板化快捷命令。模板名直接作为位置参数，自动加载模板并设置 mode：

```bash
# review 是内置模板, 等价于 --template review --mode plan
python <script_path> review --prompt "src/auth" --cwd <path>

# security 是项目 .agent-templates/security.md
python <script_path> security --prompt "检查 API" --cwd <path>

# 显式指定 --template 同样有效
python <script_path> --template fix --prompt "空指针" --cwd <path>
  --prompt "<task>" \
  --cwd <absolute-path>
```

### /so plan | exec

原始命令，无模板介入：

```bash
python <script_path> \
  --mode plan \
  --prompt "分析支付模块架构" \
  --cwd <path>
```

```bash
python <script_path> \
  --mode trust \
  --prompt "修复空指针" \
  --cwd <path> \
  [--timeout 600000]
```

### 处理结果

```json
{"result": "...", "exit_code": 0, "status": "success", "cli": "cursor-agent"}
```

| status | 含义 | 处理 |
|--------|------|------|
| `success` | 完成 | 直接使用 `result` |
| `partial` | 超时但有输出 | 审查部分结果，可重试 |
| `error` | 失败 | 检查 `error` 字段和 `exit_code` |

| exit_code | 含义 | 处理 |
|-----------|------|------|
| 0 | 成功 | - |
| 124 | 超时 | 增加 --timeout 或简化任务 |
| 127 | cursor-agent 未找到 | 安装 cursor-agent |

## 审核门 (Review Gate)

**`/so exec` 和模板化的 fix/test（safe-edit）执行后，Claude Code 必须审查 diff 才能向用户汇报。**

审查要点：
1. **功能正确性** — 修改是否解决了原始问题
2. **副作用** — 修改是否破坏了相关功能
3. **代码质量** — 是否符合项目规范
4. **边界情况** — 空值、异常、并发

审核循环最多 **3 轮**，3 轮后仍未通过则向用户汇报。

## 任务编写技巧

**好的 prompt:**
- "审查 src/views/main/accountAssets，关注空值处理和边界条件"
- "修复 login 方法中 token 过期后没有跳转登录页的问题"

**避免:**
- 过于宽泛的任务（"审查整个项目"）
- 需要多轮交互的复杂任务（拆分成多个子任务）

## 高级用法

### 项目级模板

在项目目录创建 `.agent-templates/` 添加自定义模板，自动生效：

```
{project}/.agent-templates/
  ├── review.md       覆盖内置 review 模板（同名覆盖）
  ├── security.md     自定义模板，用 /so security <task> 调用
  ├── api-check.md    自定义模板，用 /so api-check <task> 调用
  └── legacy.md       自定义模板，用 /so legacy <task> 调用
```

模板文件可以加 frontmatter 声明 mode 和 description：

```markdown
---
mode: plan
description: 检查老代码中的废弃 API 调用
---

你正在检查项目中废弃 API 的使用情况。...
```

然后直接使用：`/so legacy "检查 payment 模块"`

### 并行分发

多个独立子任务可以同时派发（逐条调用 /so）：

```
/so fix "修复 user 模块的缓存问题"     ← 观察结果
/so review "审查 payment 模块"          ← 同时进行
/so plan "分析 order 模块的架构"        ← 同时进行
```

Claude Code 汇总各任务结果后统一汇报。

### 流水线接力

复杂功能开发可以分阶段：

```
1. /so plan "设计支付模块的重构方案"
   → Claude Code 审查方案 → 确认方向

2. /so exec "按方案重构 payment 服务层"
   → Claude Code 审查 diff → 发现问题

3. /so fix "修复重构导致的查询性能问题"
   → Claude Code 审查 diff → 通过
```

### CLAUDE.md 规则驱动

在项目 CLAUDE.md 写入自动化规则，Claude Code 会自动判断何时用 /so：

```markdown
## 工作流自动化

| 触发条件 | 自动执行 |
|---------|---------|
| 用户要求审查代码 | /so review <范围> |
| 用户要求修 bug | /so fix <问题描述> |
| 用户要求写测试 | /so test <范围> |
| 需要修改代码 | /so exec <任务> |
```

## 模式参考

| 模式 | 说明 |
|------|------|
| 直接委派 | 一次 /so 调用 |
| 并行分发 | 多次 /so 调用，汇总结果 |
| 审核循环 | exec → review → 重试（最多 3 轮）|
| 流水线 | plan → exec → exec 多阶段接力 |

## 使用建议

### 任务粒度

- **review** 范围适中的文件或模块（如 `src/auth`），不要 review 整个项目
- **fix** 每次只修一个 bug，描述清楚现象和复现步骤
- **test** 针对单个文件或函数，避免一次生成大量测试

### 超时

默认 60 分钟（3600000ms）。大任务可通过 --timeout 增大：

```
/so exec --timeout 300000 "分析整个模块的依赖关系"
```

### 什么时候用什么模式

| 场景 | 推荐 |
|------|------|
| 代码审查 / 只读分析 | `/so review` 或 `/so plan` |
| 修 bug | `/so fix` |
| 写测试 | `/so test` |
| 重构 / 实现功能 | `/so exec` |
| 不确定用哪个 | `/so plan` 先分析，确认方向后用 `/so exec` |
