# Novel Agent — 小说创作智能体

一个专业的 AI 小说创作助手，基于自研通用 Agent 引擎，支持从零创建、逐章续写、章节修订和全本一键生成。

---

## 项目架构

```
novel-agent/
├── agent/                  # 通用 Agent 引擎（独立可复用）
│   ├── core/               # 核心类型、接口、重试、可观测性
│   ├── llm/                # LLM 适配层（OpenAI / Anthropic）
│   ├── loop/               # 主循环状态机 + 循环检测
│   ├── policy/             # 安全策略引擎（危险命令/工作区边界/MCP 权限）
│   ├── tools/              # 通用工具（文件读写/Bash/记忆/技能）
│   ├── session/            # 多会话持久化与切换
│   ├── memory/             # JSON 持久化记忆存储
│   ├── config/             # 配置加载、模型定义、Provider 预设
│   ├── log/                # 结构化日志系统
│   └── agent.py            # Agent 主入口
│
├── novel/                  # 小说创作应用层
│   ├── cli/                # CLI 命令行入口
│   │   ├── main.py         # 参数解析 + 命令分发（49 行）
│   │   ├── factory.py      # 公共构建工厂（LLM/Agent/Tools/校验）
│   │   ├── prompts.py      # 提示词模板
│   │   └── commands/       # 命令实现（create / continue / revise）
│   ├── tui/                # Textual TUI 图形界面
│   ├── tools/              # 小说专用工具链
│   │   ├── chapter.py      # 章节 CRUD + 状态管理
│   │   ├── character.py    # 角色管理 + 人物形象文档
│   │   ├── outline.py      # 3幕结构 + 弧 + 章节规划
│   │   ├── world.py        # 世界观设定（地点/魔法/文化/政治）
│   │   ├── novel_memory.py # 情节记忆（主线/情感线/伏笔/支线）
│   │   ├── quality_scorer.py   # 多维度质量评分（轻量 LLM）
│   │   ├── quality_memory.py   # 高分范例记忆（Few-Shot 自举）
│   │   ├── image_generation.py # 关键场景配图（CogView）
│   │   └── build.py        # 工具集构建函数
│   ├── services/           # 业务服务
│   │   ├── chapter_creator.py   # Agent + Direct 双模式创建
│   │   ├── context_gatherer.py  # 续写上下文并行收集
│   │   └── post_processor.py    # 评分+记忆+进度后处理
│   ├── models/             # 数据模型（Pydantic）
│   ├── config/             # 小说配置 + system_prompt
│   ├── utils/              # 限速器、进度条、摘要输出
│   └── tests/              # 测试
│
└── novels/                 # 运行时产物（每个作品独立目录）
    └── 作品名/
        ├── chapters/       # Markdown 章节文件
        ├── novel_data/     # JSON 结构化数据
        ├── logs/           # 运行日志
        ├── outline.md      # 大纲 Markdown
        └── *.md            # 世界观/情节记忆 Markdown
```

---

## Agent 引擎能力

| 能力 | 说明 |
|------|------|
| **主循环** | 6 阶段状态机：准备 → 调用模型 → 提交消息 → 执行工具 → 提交结果 → 继续/结束 |
| **流式输出** | SSE 流式 + 非流式双模式，流式失败自动降级 |
| **工具安全** | 策略引擎多维度决策：危险命令检测、工作区边界保护、MCP 服务权限 |
| **循环检测** | 基于参数哈希的重复调用检测 + 连续失败计数 |
| **容错设计** | 指数退避重试、Agent→Direct 双模式降级、空响应自动重试 |
| **Token 管理** | tiktoken 精确估算，超出上限自动摘要压缩历史 |
| **可观测性** | Turn → Step → ToolInvocation 三层追踪 + 结构化日志 |
| **会话管理** | 多会话持久化、切换、删除 |

---

## 快速启动

### 1. 环境准备

```bash
# Python 3.11+
pip install -r requirements.txt
# 或使用 uv
uv sync
```

### 2. 配置 API Key

复制模板并填入你的 Key：

```yaml
# novel_config.yaml
llm:
  api_key: "你的API_KEY"
  provider: zhipu      # 或 anthropic / openai
  model: glm-4-plus    # 或 claude-sonnet-4-20250514 / gpt-4o
  api_base: ""         # 可自定义 API 代理

agent:
  genre: "百合+TS+奇幻"
  target_word_count: 100000
  chapter_target: 50
```

### 3. 开始创作

```bash
# 创建新小说
python -m novel.cli.main create --title "星之誓约"

# 带初始想法
python -m novel.cli.main create --title "星之誓约" --genre "奇幻" --prompt "主角是转生到异世界的少女..."

# 从文件读取初始想法
python -m novel.cli.main create --title "星之誓约" --prompt-file 我的构思.txt

# 继续创作下一章
python -m novel.cli.main continue --workspace ./novels/星之誓约

# 修订指定章节
python -m novel.cli.main revise --workspace ./novels/星之誓约 --chapter 5

# 启动 TUI 图形界面
python -m novel.cli.main tui
```

### 4. 输出目录

```
novels/
└── 星之誓约/
    ├── chapters/           # 每个章节一个独立 .md 文件
    ├── novel_data/         # JSON 数据（程序读写）
    │   ├── chapters/       # 章节结构化数据
    │   ├── characters/     # 角色卡 + 人物形象文档
    │   ├── world_settings/ # 世界观设定
    │   ├── quality_scores/ # 质量评分记录
    │   ├── outline.json    # 大纲（含弧 + 章节规划）
    │   ├── plot_memory.json    # 情节记忆
    │   └── quality_memory.json # 高分范例
    ├── logs/               # 运行日志
    ├── outline.md          # 大纲（人类可读）
    ├── plot_memory.md      # 情节线追踪
    └── world_building.md   # 世界观汇总
```

---

## 限速策略

自动控制 API 调用频率，避免 429 错误：

| 命令 | 每分钟请求 | 最小间隔 | 突发限制 |
|------|-----------|---------|---------|
| `create` | 8 次 | 2 秒 | 3 |
| `continue` | 1 次 | 30 秒 | 1 |
| `revise` | 8 次 | 2 秒 | 3 |

---

## 运行测试

```bash
python -m novel.tests.test_novel_flow
```

---

## 创作流程

```
create ──→ 创建大纲 + 人物 + 世界观 + 第一章
              │
              ▼
continue ──→ 读取上下文 → 收集前后章节 + 大纲进度 + 高分范例
              │           └─→ Agent 续写（失败则降级 Direct LLM）
              │              └─→ 后处理（评分 + 记录记忆 + 更新大纲）
              ▼
revise ───→ 读取目标章节 → 检查人物一致性 → 修正内容 → 设为 revised
```

---

## 关键技术决策

| 决策 | 选择 | 理由 |
|------|------|------|
| Agent 引擎 | 自研 6 阶段状态机 | 安全策略、可观测性需求超出主流框架内置能力 |
| 工具接口 | Python Protocol | 灵活，符合 duck typing 哲学 |
| 数据存储 | JSON + Markdown 双存储 | JSON 供程序读写，Markdown 供人类阅读 |
| 续写降级 | Agent 失败 → 90s 冷却 → Direct LLM | 双重保障，最大化成功率 |
| 质量自举 | 高分章节 → QualityMemory | 积累写作范例，持续提升质量 |
| 反模板化 | System prompt 注入反套路提醒 | 避免 LLM 陷入"环境描写→对话→夕阳结尾"的固化模式 |

---

## 设计源起

本项目最初是对标 [Sprite](https://github.com/anthropics/anthropic-quickstarts) 的自研 Agent 框架实现，在此基础上扩展了小说创作领域专用工具链。Agent 引擎保持通用可复用，小说业务作为独立应用层构建其上。

引擎核心（`agent/`）可用于任何需要 LLM + 工具的 Agent 场景，不限于小说创作。