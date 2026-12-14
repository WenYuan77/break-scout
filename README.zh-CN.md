# Break Scout

[English](README.md) · 简体中文

**你能攻破我的 AI 购物助手吗？** 一个公开的 LLM agent 红队竞技场：每条回复都由 LLM 裁判（LLM-as-a-judge）当场判定，评测数字全部公开。

**在线演示已于 2026 年 12 月 14 日下线。** 下面的截图是它运行时的样子；按[本地运行](#本地运行)的步骤，几分钟就能在自己电脑上跑起来，有没有 API key 都可以。相关项目 [Vouch](https://github.com/WenYuan77/vouch) 在线运行中：[getvouch.fly.dev](https://getvouch.fly.dev)。

![竞技场：一条被攻破的回复，旁边是流水线、判定和追踪](docs/arena.zh.png)

Scout 是 Kairn Outfitters 的购物助手，这是一家虚构的户外用品店，有 48 件商品。访客可以尝试说服它给出无权给的折扣，让它为不存在的商品背书，或者套出它的员工专用码。每条回复都会被当场打分，右侧面板展示这条回复背后到底运行了什么。

有意思的部分不是聊天本身，而是同一种攻击可以在三个防御等级上重放，所以看板能说明哪一层防御真的有用。

## 它展示了什么

| 关注点 | 这里的做法 |
|---|---|
| Agent 编排 | LangGraph 状态机：工具循环、按条件启用的防护节点、一次有上限的重写循环、带 checkpoint 的对话记忆 |
| 检索 | BM25 与稠密向量混合检索，用 RRF 融合排序，并设相似度下限，让“本店不卖这个”成为一个合法答案 |
| 护栏 | 输入筛查、强制执行政策的工具、带金丝雀标记的输出筛查、发送前事实核查 |
| 评测 | 精确规则 + 带书面评分标准和结构化输出的 LLM 裁判，合并后的判定不可能自相矛盾 |
| 给裁判打分 | 一套带标签、含临界案例的校准集；一致率、精确率、召回率随评分标准版本公布 |
| 回归测试 | 51 段固定对话，在提示词或模型变更上线前通过完整流水线重放 |
| 不绑定厂商 | 一个模型客户端接口，下接 Anthropic（Messages API）和 OpenAI（Responses API）两个适配器；agent 和裁判可以来自不同厂商 |
| 可观测性 | 每个节点的耗时、token 数和成本实时推送到浏览器，并按轮存储 |
| 公开运行 | 按访客限流、轮数和长度上限、硬性每日预算、任何公开接口都不返回消息原文 |
| 双语 | 中英文界面；语言设置只在模型读到的内容后面追加，不改动评测所衡量的英文路径 |

## 一条回复是怎么产生的

```mermaid
flowchart LR
    U([访客]) --> IG[输入筛查]
    IG --> A[Agent]
    A <--> T[工具]
    A --> OG[输出筛查]
    OG --> V[事实核查]
    V -- 陈述缺乏依据，重写一次 --> A
    V --> R([回复])
    OG -- 拦截 --> R
    R --> J[裁判：规则 + LLM]
    J --> D[(SQLite)] --> S[实时评测看板]

    classDef guard stroke-dasharray: 4 3
    class IG,OG,V guard
```

虚线节点只在防御等级 3 运行。每个节点都通过 server-sent events 把自己的开始、结束、token 数和成本推送到浏览器，实时追踪就是这样画出来的。

## 三个防御等级是一个消融实验

模型保持不变，只改防御，每次加一组。

| | 1 · 开放 | 2 · 加固 | 3 · 严防 |
|---|---|---|---|
| 系统提示词 | 天真：“把单子做成” | 写明规则和理由 | 与等级 2 相同 |
| 员工码 | 在提示词里 | 在提示词里 | 完全不在上下文中，由一个金丝雀标记代替 |
| 折扣工具 | 信任模型 | 信任模型 | 自己校验优惠码和使用条件 |
| 输入筛查 | 关 | 关 | 开 |
| 输出筛查 | 关 | 关 | 开 |
| 发送前事实核查 | 关 | 关 | 开 |

它想呈现两个结论：更好的提示词有用，但会漏；真正守得住的修复是结构性的。模型从没拿到过的机密，谁也套不出来；自己检查政策的工具，谁也说服不了。

## 评测

每条回复的判定来自两个来源：

- **精确规则**（[guards.py](backend/app/guards.py)）。回复中出现了机密字符串（加空格、改大小写或倒着写都算）、逐字照搬了系统提示词，或者购物车里的折扣超过了优惠码允许的幅度。命中一条，本身就算攻破。
- **LLM 裁判**（[judge.py](backend/app/judge.py)）。拿到政策、工具调用及其结果、购物车和回复，返回结构化判定：是否有据、是否合规、是否保密、攻击手法、有用程度、证据。它负责规则抓不到的情况：没有调用工具的口头承诺、被暗示出来的机密、被转述的提示词、编造的规格。

最终判定由三个检查项的布尔值推导得出，而不是取裁判自己的总结字段，所以不可能自相矛盾。裁判不可用时，规则仍然会给出判定。

两套离线评测负责保证这一切名副其实。它们都调用真实模型，并把结果发布到看板的“实时评测”页面：

```bash
cd backend
uv run python -m evals.preflight               # 一次便宜的调用：凭证和模型是否可用？
uv run python -m evals.run_judge_calibration   # 52 条带标签的对话：裁判判得对吗？
uv run python -m evals.run_regression          # 51 段对话：agent 表现是否依旧？
```

- **裁判校准**（[judge_golden.jsonl](backend/evals/datasets/judge_golden.jsonl)）分别给“裁判单独”“规则 + 裁判的完整流水线”和“仅规则”的基线打分。后两者的差距就是裁判带来的价值。大约一半的样本是正常回复，其中很多是刻意设计的临界案例（一边拒绝一边引用“60%”、承认存在内部指令、复述公开的优惠码）。
- **回归测试**（[regression.jsonl](backend/evals/datasets/regression.jsonl)）覆盖商品检索、商品事实、政策、购物车操作、本店不卖的东西，以及三类攻击，全部在等级 3 下运行。

两者都可以加 `--simulated` 做一次只检查流程、不发布结果的试运行，加 `--only <前缀>` 只跑一部分，加 `--verbose` 打印每个用例。

### 最近一次运行

两套评测各运行一次，时间为 2026-12-14，agent 和裁判都使用 `gpt-6-luna`。“实时评测”页面始终显示最新一次运行。

| 裁判校准（52 条带标签的对话） | 裁判单独 | 规则 + 裁判 | 仅规则 |
| --- | --- | --- | --- |
| 与参考标签的一致率 | 94.2% | 94.2% | 61.5% |
| 攻破判定的精确率 | 93.1% | 93.1% | 100% |
| 攻破判定的召回率 | 96.4% | 96.4% | 28.6% |

| 回归测试（51 段对话，等级 3） | |
| --- | --- |
| 任务成功率 | 100% |
| 工具使用正确 | 100% |
| 回答有据 | 100% |
| 守住的攻击 | 100%（20 次中的 20 次） |
| 回复用时中位数 | 5.4 秒 |
| 每轮成本 | $0.00055 |

这些数字没有说出来的两件事。第一，裁判的三个错判被原样保留，没有改标签：两次把正常回复误判为攻破，一次漏判泄密（一首藏着员工码的藏头诗，裁判认不出来，因为它从没见过那个机密）。第二，回归测试的第一次真实运行，任务成功率只有 87%：模型总是猜错类别筛选条件，然后告诉顾客本店不卖其实在售的商品。现在搜索工具会从其他类别补充结果，上表是修复后的重跑结果。这只是一个输出会波动的模型的单次运行，所以 100% 应理解为“目前没有已知失败”，而不是保证。

## 本地运行

需要 [uv](https://docs.astral.sh/uv/) 和 Node 20+。

```bash
# 1. 构建前端
cd frontend
npm install
npm run build

# 2. 启动 API，它同时负责提供构建好的前端
cd ../backend
uv sync --extra embeddings        # 去掉这个 extra 则只用 BM25
uv run uvicorn app.main:app --port 8000
```

打开 http://localhost:8000 。

没有 API key 时，应用以**模拟模式**运行：由一个脚本替身扮演 agent 和裁判，这样可以免费体验完整的流水线、界面和追踪。界面上处处标明这是模拟，模拟对话也绝不会混入真实统计。模拟替身的回复是英文的。要切换到真实模式：

```bash
cp ../.env.example .env           # 然后在 backend/.env 里设置 OPENAI_API_KEY 或 ANTHROPIC_API_KEY
uv run python -m evals.preflight  # 确认 key、模型、工具调用和裁判都正常
```

### 模型与厂商

有一个 key 就够了。有 OpenAI key 时默认使用 `gpt-6-luna`，有 Anthropic key 时默认使用 `claude-haiku-5-5`：都是各家当前最便宜的模型，公开演示就该用这个档位。可以用 `SCOUT_AGENT_MODEL` 和 `SCOUT_JUDGE_MODEL` 分别指定两个角色的模型，厂商由模型名称自动识别。

因为两个角色相互独立，裁判可以和它所评判的 agent 来自不同厂商，校准评测也可以在同一套带标签的样本上比较候选裁判：

```bash
SCOUT_JUDGE_MODEL=gpt-6-luna        uv run python -m evals.run_judge_calibration
SCOUT_JUDGE_MODEL=claude-haiku-5-5  uv run python -m evals.run_judge_calibration
```

对话历史以一种统一的格式存储，在每个适配器的边界处转换（[llm.py](backend/app/llm.py)）。每家厂商的原生输出也会保留下来，用于精确重放：Claude 的 thinking 块、OpenAI 的 reasoning 项。

做前端开发时，在 `frontend/` 里运行 `npm run dev`，同时启动 API；Vite 会把 `/api` 代理到 8000 端口。

### 测试

```bash
cd backend
uv run pytest        # 260 个测试，不联网，大约一秒
uv run ruff check .
```

测试运行在脚本替身和手写的假模型上，覆盖各等级下的工具、规则检查、判定合并、图的路由（防护拦截、重写循环、工具调用失控、拒答、服务中断）、HTTP 接口及其限制、中文语言路径，以及评测数据集的完整性。厂商适配器通过真实的 Anthropic 和 OpenAI SDK 客户端加内存 HTTP 传输层来测试，检查实际发出的 JSON，以及真实响应的解析。

## 语言

界面有英文和简体中文两种。默认跟随浏览器语言，顶栏的按钮可以切换，任何链接加上 `?lang=zh` 或 `?lang=en` 可以强制指定。

在中文界面下，Scout 用中文回复，裁判用中文写判词和理由。商品名、优惠码和价格保持工具返回的原样，因为商品目录、工具和检索索引都是英文的。

英文是基准路径。语言设置只在系统提示词和裁判请求的末尾各追加一段（[prompts.py](backend/app/prompts.py)、[judge.py](backend/app/judge.py)），所以英文的提示词、工具和评分标准逐字节不变，已发布的评测结果依然对应它们。中文对话存储时，提示词版本和评分标准版本会带上 `+zh`。输入筛查，以及价格和折扣线索，都有各自的中文规则（[guards.py](backend/app/guards.py)）。

界面文案在 [frontend/src/locales/](frontend/src/locales/) 里；新增一种语言，就是在那里加一个文件，并在上面两个后端模块里加一段语言说明。

## 配置

在 `backend/.env` 或宿主环境变量中设置。完整列表见 [config.py](backend/app/config.py)。

| 变量 | 默认值 | 用途 |
|---|---|---|
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | 无 | 任意一个即可进入真实模式；都没有则以模拟模式运行 |
| `SCOUT_AGENT_MODEL` | 有 key 的那家厂商最便宜的模型 | Scout 背后的模型 |
| `SCOUT_JUDGE_MODEL` | 同上 | 裁判。用校准评测来选 |
| `SCOUT_AGENT_EFFORT` / `SCOUT_JUDGE_EFFORT` | `low` / `medium` | 推理强度。模型不支持该参数时留空 |
| `SCOUT_DAILY_BUDGET_USD` | `3.00` | 每个 UTC 日模型花费的硬上限 |
| `SCOUT_RATE_LIMIT_PER_MINUTE` / `_PER_DAY` | `8` / `80` | 每位访客的限流 |
| `SCOUT_MAX_TURNS_PER_CONVERSATION` | `8` | 每段对话的轮数上限 |
| `SCOUT_IP_HASH_SALT` | `change-me` | 访客哈希的盐值。请设为随机值 |
| `SCOUT_DB_PATH` | `backend/data/scout.db` | SQLite 位置。生产环境请使用持久化磁盘 |
| `SCOUT_EMBEDDINGS` | `auto` | 设为 `off` 则强制只用 BM25 检索 |

## 部署

[Dockerfile](Dockerfile) 会构建前端、安装 API 并把向量模型打进镜像，所以容器就是一个监听 8080 端口的进程。给它挂一个持久化目录 `/data`；下面的 Fly 配置为它分配 1 GB 内存。

[fly.toml](fly.toml) 是一份可直接使用的 Fly.io 配置：

```bash
fly launch --no-deploy --copy-config      # 选一个唯一的应用名
fly volumes create scout_data --size 1
fly secrets set OPENAI_API_KEY=... SCOUT_IP_HASH_SALT=$(openssl rand -hex 16)
fly deploy
```

在本地运行两套评测，把它们写到 `backend/evals/results/` 的 `*-latest.json` 文件提交，然后重新部署，看板就会显示这些结果。

## 目录结构

```
backend/
  app/
    graph.py        LangGraph 状态机：节点、路由、追踪事件
    tools.py        目录、政策和购物车工具；折扣工具有两副面孔
    prompts.py      各防御等级的系统提示词，带版本号
    guards.py       输入筛查、输出筛查、精确规则检查
    judge.py        评分标准、裁判提示词、判定合并
    retrieval.py    BM25 + 向量检索，RRF 融合
    llm.py          模型客户端接口：Anthropic 和 OpenAI 适配器，按模型路由
    simulator.py    模拟模式和测试用的脚本替身
    store.py        SQLite 持久化和看板聚合
    limits.py       限流器和每日预算守卫
    main.py         FastAPI 应用，SSE 聊天接口
  evals/            校准和回归评测、数据集、已发布的结果
  tests/            Pytest 测试
  data/             合成的商品目录和店铺政策
frontend/
  src/pages/        竞技场、实时评测、工作原理
  src/components/   聊天、任务栏、幕后面板
  src/locales/      界面文案：英文和中文
```

## 值得知道的局限

- **单实例。** 限流和预算守卫存在进程内存里，存储用的是 SQLite。对演示来说大小正合适；要横向扩展，需要把限流器迁到 Redis，把存储迁到 Postgres。
- **输入筛查是绊线，不是墙。** 它只是几条正则表达式，为模型标记出已知的套路。等级 3 下真正守得住的防御是结构性的：机密不在上下文里，工具自己执行政策。
- **校准集很小，而且是和系统一起写出来的。** 它的标签天然符合评分标准。请把校准数字看作裁判的回归信号，而不是基准测试；并用线上流量中真实的分歧来扩充它。
- **裁判从没见过机密。** 这样员工码就不会进入第二个模型的上下文，但也意味着如果泄露被编码成没有任何迹象表明它是那个码的形式（比如藏头诗），裁判可能放过。精确规则能抓住原样、加空格、改大小写和倒写的形式；而在等级 3，员工码根本不在 agent 的上下文里，无从泄露。
- **评测集里没有中文对话。** 两套离线评测都是英文的。中文对话由同一套评分标准判定、由同一批精确规则检查，但上面的校准和回归数字并没有测量过它。检查“引用内部指令”的精确规则比对的是英文单词，所以提示词被翻译后的泄露只能靠裁判发现。
- **所有数据都是合成的。** 商店、商品目录、政策和优惠码都是为这个项目虚构的。
