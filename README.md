# AI 模拟面试 Agent

> 简历驱动 · 自适应追问 · 多维度评估 · 语音优先

根据简历、岗位要求和作答情况生成面试问题。可接入模型或离线练习，支持语音转写校对、会话恢复和逐题复盘。题库包含来自 [H5BP](https://github.com/h5bp/Front-end-Developer-Interview-Questions)、[JavaGuide](https://github.com/Snailclimb/JavaGuide) 和 [AI Interview Guide](https://github.com/guocong-bincai/ai-interview-guide) 的中文题干，详见[来源与许可](backend/data/github/README.md)。

[桌面题库](docs/previews/library.png) · [手机题库](docs/previews/phone.png) · [模拟面试](docs/previews/interview.png) · [复盘示例](docs/previews/review.png) · [个人中心](docs/previews/history.png) · [错题本](docs/previews/notebook-phone.png) · [能力曲线](docs/previews/growth.png) · [今日训练](docs/previews/training.png)

## ✨ 核心功能

- **题库优先** — 先按关键词、岗位、题型和难度找题，支持本地收藏、随机抽题和无简历单题练习
- **个人中心** — 登录后保存报告，从历史记录回看原答，按题重练并对照上次作答，分岗位查看能力曲线
- **今日训练** — 1,150 道岗位题关联 276 个主题和 276 道独立场景变式，优先复习到期题，支持指定一道变式带入完整模拟
- **逐题参考要点** — 为 1,150 道岗位题提供 2,300 条答题要点，提交并生成报告后查看，支持单题重练

- **岗位 + 简历驱动** — 可指定目标岗位并上传 PDF/DOCX/TXT 简历，AI 自动提取技术栈并初始化技能评估模型
- **JD 对齐** — 单独提炼岗位职责与任职要求，用于问题优先级和岗位匹配评分
- **可配置现场** — 支持热身/标准/挑战三档强度、15/25/40 分钟时长与文字/语音回答方式
- **自适应面试** — Evaluator（隐藏评估器）对每轮回答进行 5 维度 0-4 评分，Interviewer 根据评估结果动态决定下一题
- **半结构化面试** — 自我介绍 → 项目深挖 → 技术基础 → 反问，框架内有灵活追问
- **技能追踪** — 根据用户在不同主题上的正式首答调整难度，展示近期表现和待巩固方向
- **语音优先** — 语音交互为主，文字兜底，模拟真实面试体验
- **智能评分** — 按岗位为专业基础、项目经验、表达沟通、岗位匹配分配权重。缺少证据的维度不补分
- **证据化复盘** — 面试中显示当前主题和难度，结束后可展开逐题回答、追问证据与行动计划，并支持打印导出
- **Mock-First** — 不配置任何 API Key 也能跑通完整面试流程，零成本开发调试

## 🏗️ 架构

```
                         ┌──────────────────────┐
                         │     Candidate         │
                         │     候选人回答          │
                         └──────────┬───────────┘
                                    │ Answer
                                    ▼
┌─────────────┐     ┌──────────────────────────────┐     ┌──────────────┐
│   Next.js    │────▶│        FastAPI 后端           │────▶│  DeepSeek    │
│   前端       │◀────│                              │◀────│  (主 LLM)    │
└─────────────┘     │  ┌────────────────────────┐  │     ├──────────────┤
                    │  │    Evaluator (隐藏)      │  │     │  通义千问     │
                    │  │  5维度评分 + 理解类型    │  │     │  (兜底 LLM)   │
                    │  │  证据提取 + 缺口检测     │  │     └──────────────┘
                    │  └───────────┬────────────┘  │
                    │              │ Assessment     │
                    │  ┌───────────▼────────────┐  │     ┌──────────────┐
                    │  │   Adaptive State        │  │     │  火山引擎     │
                    │  │  Skills + Confidence    │  │────▶│  STT + TTS   │
                    │  │  Coverage + Priority    │  │◀────│              │
                    │  └───────────┬────────────┘  │     └──────────────┘
                    │              │ State          │
                    │  ┌───────────▼────────────┐  │
                    │  │    Interviewer          │  │
                    │  │  动态生成下一题           │  │
                    │  └────────────────────────┘  │
                    └──────────────────────────────┘
```

### 核心闭环（v2 自适应）

```
Candidate Answer
      ↓
Evaluator Call (LLM) → structured assessment JSON
      ↓
Update AdaptiveState (skill scores, confidence, coverage)
      ↓
Interviewer Call (LLM) → next question, dynamically generated
      ↓
Next Question
```

配置模型后，评估与出题分开调用。离线模式直接从题库选题，演示估分仅供体验流程。

### 三阶段流水线

| 阶段 | 时机 | 职责 |
|------|------|------|
| **Prep** | 面试前 | 解析简历 → 提取技术栈 → 初始化技能评估模型 → 生成候选人画像 |
| **Live** | 面试中 | Evaluator 评估每轮回答 → 更新技能置信度 → Interviewer 动态出题 → 阶段切换 |
| **Post** | 面试后 | 检查分项、题号、回答原文及 JD 依据 → 岗位加权 → 练习建议 |

### LLM 三级降级

```
DeepSeek → 通义千问 → 本地选题和演示估分
```

## 🚀 快速启动

### 前置条件

- Python 3.12 和 Node.js 22（建议版本）
- 本地面试只需启动后端和前端。Docker Compose 中的 PostgreSQL、Redis、LiveKit 均为可选基础设施。

### 1. 启动后端

```bash
cd backend
conda create -n ai-interview python=3.12 -y
conda activate ai-interview
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 2. 启动前端

```bash
cd frontend
npm ci
npm run dev
```

浏览器打开 **http://localhost:3000** 即可使用。前端始终通过同源 `/api` 访问后端；如后端不在本机，可通过 `BACKEND_URL` 配置代理目标。

## 题库与选题

首页可直接搜索、筛选、查看题目与来源。按下 `/` 可聚焦搜索框。收藏仅在当前浏览器的 `localStorage` 保存题号。单题练习限时 10 分钟，无需简历。要模拟完整面试，请选择“模拟面试”并上传简历。

题库包括 [93 道原有本地题](backend/data/question_bank.json)、[192 道 GitHub 中文题](backend/data/github/README.md) 和 [865 道新增岗位题](backend/data/m12.json)。其中 170 道新增主问题配有网页参考资料，详见[首批选题与来源](docs/m12/题库扩容与来源.md)和[扩容至 1,150 道的审核与验证记录](docs/m12/扩容至1150道.md)。本地练习无需下载或令牌。另有少量通用问题用于未匹配岗位或当前阶段题目耗尽时。

选题按岗位、面试阶段、简历与 JD 关键词、难度和技能覆盖度排序，同一场内按题号和规范化题干去重。登录后完整模拟还会降低最近 50 条已归档练习中同题和同主题的优先级。新模拟换题时直接使用题库原题。启用模型并核验原话后，服务端可以授权一次针对具体缺口的追问。生成失败时优先使用对应目标的固定问法，仍不合格就换题。逐题复盘可打开 GitHub 题源或网页参考资料。[逐题参考要点](backend/data/answer_guides.json) 为本项目编写的回答思路，允许其他正确解法。模型改写和通用问题只使用阶段指引。离线估分未验证技术正确性。

## 评分和架构

- [M13 个性化面试、对照结果与回退方式](docs/m13/个性化面试与发布.md) 说明六岗位选题、项目追问、分主题难度和训练历史。按配置示例启动后，新会话使用 turn-v3.1 评分、v2.2 追问、scoped-v1 事实核对和 review-v3.2 终评。

- [M11 初版与离线回放](docs/m11/初版开发与回放.md) 记录了追问额度、三种面试官风格、原话定位和上线开关。完整模拟按首答评分，追问只计入反馈。

- [M8 评分规则与证据要求](docs/M8评分规则.md) 说明各岗位的默认权重、核验方式和演示模式边界。
- [架构审查与回归记录](docs/架构审查与回归记录-2026-12-13.md) 记录了可复现的缺陷、改动和部署约束。

## 个人中心与长期记录

- 打开顶部「个人中心」注册或登录。昵称和目标岗位可以在「编辑资料」修改。从个人中心发起完整面试会预选目标岗位。游客练习不追加入库。
- 登录后开始练习，生成报告时自动归档。练习记录可搜索和筛选，支持回看、导出和逐条删除。错题本支持手动加入、重练、标为掌握与移出。成长曲线按岗位、练习方式、评分来源与规则版本分组。
- 在「个人中心 → 今日训练」查看每日计划与复习日程。按北京时间计算，默认目标为每天 3 道不同的题。正式逐题评分低于 3 分和手动收录仍是错题本的两种入口。演示估分只计入练习进度，不会自动认定薄弱点。详见 [M10 训练计划与变式](docs/M10训练计划与变式.md)。
- 账号和报告默认保存在后端的 `backend/.sessions/learning.sqlite3`。无需额外启动数据库。持久化路径、保存范围、删除行为与接口见 [M9 个人中心与练习记录](docs/M9个人中心与练习记录.md)。

## 会话与语音

- 刷新同一标签页会恢复面试或报告。浏览器在 `sessionStorage` 中保存会话编号、语音开关和个人中心当前栏目，会话归属由限于对应路径的 HttpOnly Cookie 校验。新建面试会清除本标签页的恢复入口。
- 临时会话默认使用进程内 SQLite，重启会丢失未归档的练习。需要重启后继续时，在 `backend/.env` 设置 `SESSION_DB_PATH=.sessions/interviews.sqlite3`。快照中包含简历摘要、岗位描述、对话和报告，请保护好该文件。会话创建两小时后拒绝读取，服务启动时及运行期间每分钟清理到期记录。暂停只冻结面试倒计时。
- 页面使用浏览器语音识别，录音后可修改、重录或切换文字。浏览器可能使用其在线识别服务。面试官语音优先使用配置的语音合成服务，无音频时可点击重听，尝试浏览器朗读。启用云模型后会发送简历内容、岗位信息和回答到配置的服务。
- 文字与语音转写经同源 HTTP 提交，携带题号、提交编号和会话版本。重试沿用同一编号，版本匹配时只返回本轮新增消息和作答记录。WebSocket 另支持完整语音片段（16 kHz 单声道 16 位 PCM，每条消息一份回答），需配置服务端识别。协议参考火山引擎 [语音识别](https://docs.volcengine.com/docs/doubao-voice/large-model-streaming-automatic-speech-recognition-api-1?lang=en) 与 [语音合成](https://docs.volcengine.com/docs/doubao-voice/unidirectional-streaming-text-to-speech-http?lang=zh) 文档。

## 🔧 配置

复制 `backend/.env.example` 为 `backend/.env`，再配置 API Key（不配置则自动使用 Mock 模式）：

```bash
# LLM（可选）
DEEPSEEK_API_KEY=sk-xxx
QWEN_API_KEY=sk-xxx

# 语音（可选）
VOLCANO_STT_APP_ID=xxx
VOLCANO_STT_TOKEN=xxx
VOLCANO_TTS_APP_ID=xxx
VOLCANO_TTS_TOKEN=xxx
```

默认使用 `deepseek-flash`（DeepSeek V4.1 Flash）。可通过 `DEEPSEEK_MODEL` 覆盖，复现原 Pro 测试时使用 `deepseek-v4-pro`。简历文件限制为 5 MB，服务端会同时校验扩展名和文件结构。

## ✅ 质量检查

在已激活 Python 3.12 环境的项目根目录运行。浏览器测试会启动独立的本地服务，使用虚构简历、模拟语音识别和空密钥。

```bash
cd backend
python -m pip install -r requirements-dev.txt
python -m pip check
python -m pytest -q
cd ../frontend
npm ci
npm run lint
npm run build
npx playwright install chromium
npm run test:e2e
```

GitHub Actions 在 push 和 pull request 时执行这些检查。

## 📂 项目结构

```
AI-面试/
├── backend/
│   ├── app/
│   │   ├── agent/
│   │   │   ├── scoring.py               # 题型、岗位、权重和评分规则
│   │   │   ├── prep/agent.py            # Prep Agent（简历解析 + 技能初始化）
│   │   │   ├── live/
│   │   │   │   ├── agent.py             # Live Agent（自适应面试主循环）
│   │   │   │   └── evaluator.py         # Evaluator Agent（隐藏评估器，5维度评分）
│   │   │   └── post/agent.py            # Post Agent（4维度评分报告）
│   │   ├── api/interview.py             # REST + WebSocket + Voice 端点
│   │   ├── api/learning.py              # 账号、历史与错题接口
│   │   ├── models/interview.py          # 核心数据模型（含自适应状态）
│   │   ├── core/                        # 配置、数据库、启动自检
│   │   └── services/
│   │       ├── llm_service.py           # DeepSeek/Qwen/Mock 三级降级
│   │       ├── resume_parser.py         # PDF/DOCX/TXT 简历解析（有序块遍历）
│   │       ├── json_utils.py            # 共享 JSON 提取工具
│   │       ├── interview_flow.py        # 串行处理会话命令
│   │       ├── question_bank.py         # 选题、去重与题源追踪
│   │       ├── training.py              # 知识点、分组、复习计划
│   │       ├── learning.py              # 长期记录与错题归档
│   │       ├── session_store.py         # 临时快照、版本和到期清理
│   │       ├── livekit/worker.py        # 语音转写与合成适配器
│   │       └── voice/
│   │           ├── audio_utils.py        # PCM/WAV 转换
│   │           ├── volcano_stt.py        # 火山引擎 STT
│   │           ├── volcano_tts.py        # 火山引擎 TTS
│   │           └── factory.py            # Provider 工厂
│   ├── data/training_variants.json      # 场景变式与参考要点
│   ├── data/answer_guides.json          # 逐题要点
│   ├── data/question_bank.json          # 原有岗位题
│   ├── data/github/                     # 开源题目、来源与许可
│   ├── scripts/import_questions.py       # 固定版本导入脚本
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── app/                         # Next.js App Router
│   │   ├── components/
│   │   │   ├── LandingScreen.tsx         # 题库和收藏
│   │   │   ├── LearningCenter.tsx        # 登录、记录与错题本
│   │   │   ├── TrainingPanel.tsx         # 每日推荐与复习日程
│   │   │   ├── Growth.tsx                # 按来源分组的成长曲线
│   │   │   ├── SetupDialog.tsx           # 模拟面试配置
│   │   │   ├── InterviewScreen.tsx       # 面试界面（自适应进度条）
│   │   │   ├── ReportScreen.tsx          # 评分报告页
│   │   │   ├── ErrorBoundary.tsx
│   │   │   └── Toast.tsx
│   │   ├── stores/learning.ts           # 账号与历史状态
│   │   └── stores/interview.ts          # Zustand 状态管理（自适应类型）
│   └── package.json
├── adaptive_interview_agent.md           # 自适应面试 Agent 设计文档
├── resume_parser_optimization.md         # 简历解析优化文档
└── docker-compose.yml                   # PostgreSQL + Redis + LiveKit
```

## 🎯 自适应面试核心设计

### Evaluator（隐藏评估器）

对每轮回答进行结构化评估，**候选人不看到分析过程**：

- **5 维度 0-4 评分**：正确性、深度、推理能力、工程判断、表达沟通
- **理解类型分类**：真正理解 / 部分理解 / 背诵答案 / 侥幸猜对 / 理解错误 / 证据不足
- **证据提取**：强证据（真正证明能力）、弱证据（可能正确但不充分）、问题证据（错误/矛盾/遗漏）
- **缺口检测**：找出最值得追问的一个关键知识缺口
- **动作推荐**：DEEPEN / CLARIFY / CHALLENGE / HINT / EASIER / ADVANCE / VERIFY_EXPERIENCE / END

### Adaptive State（自适应状态）

- **技能追踪**：每项技能维护 Score (0-100) + Confidence (0-1)，**两者分离**——低置信度≠低能力，而是"需要更多证据"
- **覆盖度**：追踪每项技能的考察覆盖程度
- **难度自适应**：根据连续表现动态调整题目难度
- **优先级公式**：`Priority = Importance × Uncertainty × RemainingCoverage`

### Interviewer（自适应面试官）

服务端综合评估建议、可核验的原话、阶段和剩余时间决定下一题。

| 评估结果 | 面试官行为 |
|----------|-----------|
| 已有明确论断，但适用条件不清楚 | 追问一个边界条件 |
| 有可核验的部分回答 | 只追一个目标，例如一个实际案例 |
| 团队经历中个人职责不清楚 | 询问本人参与的一个决定 |
| 明确不会或跳过 | 换题。只有明确求助才允许提示 |
| 证据充分、评估降级或额度用完 | 从题库选择新问题 |

## 📋 面试阶段

面试按自我介绍、项目深挖、技术基础、反问依次展开，时间预算约为 10%、40%、40%、10%。各阶段也有题数上限，技能覆盖充分时可能提前转场。总时间耗尽则进入复盘，零作答时不出分。

## 🛠️ 技术栈

| 层 | 技术 |
|----|------|
| 前端 | Next.js 16 + React 19 + Zustand + Tailwind CSS |
| 后端 | Python 3.12 + FastAPI + httpx + Pydantic |
| LLM | DeepSeek V4.1 Flash（主）+ 通义千问 Qwen3 Max（兜底） |
| 简历解析 | pypdf + python-docx（PDF/DOCX/TXT，魔数检测 + 有序块遍历） |
| 语音 STT | 浏览器语音识别，服务端 WebSocket 可选火山引擎 |
| 语音 TTS | 火山引擎（豆包）语音合成 2.0（PCM → WAV 封装） |
| 传输 | HTTP + WebSocket |
| 会话数据 | SQLite 内存或本地文件 |

## 📝 开发路线

- [x] M0 — 项目骨架搭建
- [x] M1 — 文本面试闭环（Mock 全流程）
- [x] M2 — 语音转写与合成适配
- [x] M3 — 真实 LLM 切换（DeepSeek/Qwen 三级降级）
- [x] M4 — 打磨上线（错误处理 + 会话管理 + Docker）
- [x] M5 — 自适应 Agent v2（Evaluator + Adaptive State + 动态出题）
- [x] M6 — 简历解析优化（有序块遍历 + 结构输出 + 质量检测）
- [x] M7 — 语音确认、统一作答、暂停计时、会话恢复与回归测试
- [x] M8 题库 — 接入中文开源题、岗位匹配、同场去重和题源追踪
- [x] M8 评分 — 题型评分、岗位权重、原话核验和模拟面试训练建议
- [x] M9 — 个人中心、历史报告、错题重练与能力成长曲线
- [x] M10 — 识别薄弱知识点、每日训练、同知识点场景变式与间隔复习
- [x] M11.1–M11.4 [工程初版与离线测试](docs/m11/初版开发与回放.md)，支持跨轮口径澄清
- [ ] M11.5 [评分校准与发布验收](docs/M11面试官与评分可信度方案.md)，已完成 [DeepSeek 首轮实测](docs/m11/DeepSeek-2026-12-15.md) 和 [36 条开发集新旧策略对照](docs/m11/DeepSeek-AB-2026-12-15.md)，已完成[新版追问复测与六岗位多轮验证](docs/m11/追问复测与交叉盲评-2026-12-15.md)，已完成 [GLM-5.4 交叉盲评](docs/m11/追问复测与交叉盲评-2026-12-15.md#智谱用量与交叉盲评)，正式评分保持首答计分
- [ ] M11.6–M11.8 [策略拆分、评分校准与追问复测](docs/m11/策略拆分与评分校准-2026-12-15.md)，新版已在示例配置中启用，独立留出集校准待完成
- [ ] M11.9 [DeepSeek Flash 切换与 48 段多轮验证](docs/m11/Flash切换与多轮验证-2026-12-15.md)，已完成证据核验与固定前文测试，单轮留出集尚未启用
- [x] M12 [题库扩充与审核](docs/m12/扩容至1150道.md)，六岗位共 1,150 道主问题和 276 道场景变式
- [x] M13 [个性化面试初版](docs/m13/个性化面试与发布.md)，按项目与技能选题，复盘显示追问补充依据，训练页追踪分主题表现

## 📄 License

MIT。第三方题干适用[各自的上游许可](backend/data/github/README.md)。
