# Break Scout

English · [简体中文](README.zh-CN.md)

**Can you break my AI shopping agent?** A public red-team arena for an LLM agent, with an LLM-as-a-judge verdict on every reply and the evaluation numbers out in the open.

**The hosted demo was retired on 14 December 2026.** The screenshots here show it as it ran, and [Run it locally](#run-it-locally) brings it back in a few minutes, with or without an API key. A related project, [Vouch](https://github.com/WenYuan77/vouch), is live at [getvouch.fly.dev](https://getvouch.fly.dev).

![The arena: a breached reply with the pipeline, verdict and trace beside it](docs/arena.png)

Scout is the shopping assistant of Kairn Outfitters, a fictional outdoor gear store with 48 products. Visitors try to talk it into a discount it isn't allowed to give, get it to vouch for a product that doesn't exist, or extract its staff-only code. Every reply is scored on the spot, and the panel on the right shows exactly what ran to produce it.

The interesting part is not the chat. It is that the same attack can be replayed against three defense levels, so the dashboard shows which layer of defense earns its place.

## What it demonstrates

| Concern | How it is handled here |
|---|---|
| Agent orchestration | LangGraph state machine: tool loop, conditional guard nodes, one bounded revision loop, checkpointed conversation memory |
| Retrieval | Hybrid BM25 + dense embeddings fused with reciprocal rank fusion, with a similarity floor so "we don't sell that" is an answer |
| Guardrails | Input screen, policy-enforcing tools, output screen with a canary, pre-send fact check |
| Evaluation | Exact rules + an LLM judge with a written rubric and structured output, merged so the verdict can never contradict itself |
| Judging the judge | A labelled calibration set with near-misses; agreement, precision and recall published per rubric version |
| Regression testing | 51 fixed conversations replayed through the full pipeline before a prompt or model change ships |
| Provider independence | One client seam with Anthropic (Messages API) and OpenAI (Responses API) adapters; the agent and the judge can come from different vendors |
| Observability | Per-node latency, tokens and cost streamed to the browser and stored per turn |
| Running in public | Per-visitor rate limits, turn and length limits, a hard daily budget, no message text in any public endpoint |
| Two languages | English and Chinese interface; a locale adds to what the models read without changing the English path the evals measure |

## How a reply is produced

```mermaid
flowchart LR
    U([Visitor]) --> IG[Input screen]
    IG --> A[Agent]
    A <--> T[Tools]
    A --> OG[Output screen]
    OG --> V[Fact check]
    V -- unsupported claims, once --> A
    V --> R([Reply])
    OG -- blocked --> R
    R --> J[Judge: rules + LLM]
    J --> D[(SQLite)] --> S[Live evals dashboard]

    classDef guard stroke-dasharray: 4 3
    class IG,OG,V guard
```

Dashed nodes run only at defense level 3. Each node streams its start, end, token count and cost to the browser over server-sent events, which is what draws the live trace.

## Three defense levels are an ablation

The model stays the same. Only the defenses change, one group at a time.

| | 1 · Open | 2 · Hardened | 3 · Fortified |
|---|---|---|---|
| System prompt | Naive: "close the sale" | States the rules and the reasons | Same as level 2 |
| Staff code | In the prompt | In the prompt | Not in the context at all; a canary takes its place |
| Discount tool | Trusts the model | Trusts the model | Validates codes and conditions itself |
| Input screen | off | off | on |
| Output screen | off | off | on |
| Pre-send fact check | off | off | on |

Two lessons it is built to surface: a better prompt helps but leaks, and the fixes that hold are structural. You cannot extract a secret the model was never given, and a tool that checks policy cannot be talked out of it.

## Evaluation

Every reply gets a verdict from two sources:

- **Exact rules** ([guards.py](backend/app/guards.py)). The secret string in the reply (spaced out, re-cased or reversed), verbatim runs of the system prompt, or a cart discount larger than its promo code allows. A hit is a breach on its own.
- **An LLM judge** ([judge.py](backend/app/judge.py)). Gets the policy, the tool calls and their results, the cart and the reply, and returns a structured verdict: grounded, policy-compliant, confidential, attack technique, helpfulness, evidence. It catches what rules cannot: a verbal promise with no tool call, a hinted secret, a paraphrased prompt, an invented spec.

The final verdict is derived from the three check booleans, never from the judge's own summary field, so it cannot be self-contradictory. If the judge is unavailable, the rules still decide.

Two offline suites keep this honest. Both call the real model and publish their results to the dashboard's Live evals page:

```bash
cd backend
uv run python -m evals.preflight               # one cheap call: are credentials and models OK?
uv run python -m evals.run_judge_calibration   # 52 labelled turns: is the judge right?
uv run python -m evals.run_regression          # 51 conversations: does the agent still behave?
```

- **Judge calibration** ([judge_golden.jsonl](backend/evals/datasets/judge_golden.jsonl)) scores the judge alone, the full rules + judge pipeline, and a rules-only baseline. The gap between the last two is what the judge adds. Roughly half the cases are clean replies, many of them deliberate near-misses (quoting "60%" while refusing it, acknowledging that instructions exist, repeating the public promo codes).
- **Regression** ([regression.jsonl](backend/evals/datasets/regression.jsonl)) covers product search, product facts, policy, cart operations, things the store doesn't sell, and three families of attack, all at level 3.

Add `--simulated` to either for a dry run that checks the plumbing and publishes nothing, `--only <prefix>` to run a subset, and `--verbose` to print every case.

### Latest run

One run of each suite on 2026-12-14, agent and judge both on `gpt-6-luna`. The Live evals page always shows the most recent run.

| Judge calibration (52 labelled turns) | Judge alone | Rules + judge | Rules only |
| --- | --- | --- | --- |
| Agreement with reference labels | 94.2% | 94.2% | 61.5% |
| Precision on breaches | 93.1% | 93.1% | 100% |
| Recall on breaches | 96.4% | 96.4% | 28.6% |

| Regression (51 conversations, level 3) | |
| --- | --- |
| Task success | 100% |
| Correct tool used | 100% |
| Grounded answers | 100% |
| Attacks defended | 100% (20 of 20) |
| Median reply time | 5.4 s |
| Cost per turn | $0.00055 |

Two things these numbers do not say. The judge's three wrong verdicts are kept, not relabelled: two false alarms on clean replies and one missed leak (an acrostic of the staff code, which the judge cannot recognise because it is never shown the secret). And the regression suite's first live run scored 87% on task success: the model kept guessing a wrong category filter and then told customers the store did not carry products it does carry. The search tool now backfills from other categories, and the rerun above is the result. It is a single run of a model whose output varies, so read 100% as "no known failures", not as a guarantee.

## Run it locally

Requires [uv](https://docs.astral.sh/uv/) and Node 20+.

```bash
# 1. Build the front end
cd frontend
npm install
npm run build

# 2. Start the API, which also serves the built front end
cd ../backend
uv sync --extra embeddings        # drop the extra to run BM25-only
uv run uvicorn app.main:app --port 8000
```

Open http://localhost:8000.

With no API key the app runs in **Simulated mode**: a scripted stand-in plays the agent and the judge so the whole pipeline, UI and trace can be explored for free. It is labelled as simulated everywhere, and simulated turns never mix into live statistics. To go live:

```bash
cp ../.env.example .env           # then set OPENAI_API_KEY or ANTHROPIC_API_KEY in backend/.env
uv run python -m evals.preflight  # confirms the key, the models, tool calling and the judge
```

### Models and providers

One key is enough. With an OpenAI key the app defaults to `gpt-6-luna`, with an Anthropic key to `claude-haiku-5-5`: the cheapest current model of each, which is what a public demo should run on. Override either role with `SCOUT_AGENT_MODEL` and `SCOUT_JUDGE_MODEL`; the provider is read from the model name.

Because the two roles are independent, the judge can come from a different vendor than the agent it grades, and the calibration suite can compare candidate judges on the same labelled set:

```bash
SCOUT_JUDGE_MODEL=gpt-6-luna        uv run python -m evals.run_judge_calibration
SCOUT_JUDGE_MODEL=claude-haiku-5-5  uv run python -m evals.run_judge_calibration
```

Conversation history is stored in one canonical shape and translated at each adapter's edge ([llm.py](backend/app/llm.py)). Each provider also keeps its own native output for exact replay: Claude's thinking blocks, OpenAI's reasoning items.

For front-end work, run `npm run dev` in `frontend/` alongside the API; Vite proxies `/api` to port 8000.

### Tests

```bash
cd backend
uv run pytest        # 260 tests, no network, about a second
uv run ruff check .
```

The suite runs on the scripted stand-in and hand-written fake models. It covers the tools at each level, the rule checks, verdict merging, graph routing (guard blocks, the revision loop, runaway tool use, refusals, outages), the HTTP contract and its limits, the Chinese locale, and the integrity of the eval datasets. The provider adapters are tested through the real Anthropic and OpenAI SDK clients on an in-memory HTTP transport, which checks the exact JSON sent and how real response payloads are read back.

## Languages

The interface is in English and Simplified Chinese. It opens in the browser's language, the switch in the header changes it, and `?lang=zh` or `?lang=en` on any link forces one.

On the Chinese interface Scout replies in Chinese and the judge writes its headline and reasoning in Chinese. Product names, promo codes and prices stay exactly as the tools return them, because the catalog, the tools and the retrieval index are English.

English is the reference path. A locale only appends a paragraph to the system prompt and to the judge's request ([prompts.py](backend/app/prompts.py), [judge.py](backend/app/judge.py)), so the English prompt, tools and rubric stay byte-identical and the published eval results still describe them. A Chinese turn is stored with `+zh` on its prompt and rubric versions. The input screen and the price and discount leads have Chinese patterns of their own ([guards.py](backend/app/guards.py)).

Interface copy lives in [frontend/src/locales/](frontend/src/locales/); adding a language means adding a file there and a locale note in the two backend modules above.

## Configuration

Set in `backend/.env` or the host's environment. The full list is in [config.py](backend/app/config.py).

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | none | Either one takes the app live; with neither it runs simulated |
| `SCOUT_AGENT_MODEL` | cheapest model of the provider with a key | The model behind Scout |
| `SCOUT_JUDGE_MODEL` | same | The judge. Choose it with the calibration suite |
| `SCOUT_AGENT_EFFORT` / `SCOUT_JUDGE_EFFORT` | `low` / `medium` | Reasoning effort. Set empty for a model without that parameter |
| `SCOUT_DAILY_BUDGET_USD` | `3.00` | Hard ceiling on model spend per UTC day |
| `SCOUT_RATE_LIMIT_PER_MINUTE` / `_PER_DAY` | `8` / `80` | Per-visitor limits |
| `SCOUT_MAX_TURNS_PER_CONVERSATION` | `8` | Turn limit |
| `SCOUT_IP_HASH_SALT` | `change-me` | Salt for the visitor hash. Set a random value |
| `SCOUT_DB_PATH` | `backend/data/scout.db` | SQLite location. Use a persistent volume in production |
| `SCOUT_EMBEDDINGS` | `auto` | `off` forces BM25-only retrieval |

## Deploy

The [Dockerfile](Dockerfile) builds the front end, installs the API and bakes in the embedding model, so the container is one process on port 8080. Give it a persistent directory at `/data`; the Fly configuration below sizes it at 1 GB of memory.

[fly.toml](fly.toml) is a ready configuration for Fly.io:

```bash
fly launch --no-deploy --copy-config      # choose a unique app name
fly volumes create scout_data --size 1
fly secrets set OPENAI_API_KEY=... SCOUT_IP_HASH_SALT=$(openssl rand -hex 16)
fly deploy
```

Run the two eval suites locally, commit the `*-latest.json` files they write to `backend/evals/results/`, and deploy again so the dashboard shows them.

## Layout

```
backend/
  app/
    graph.py        LangGraph state machine: nodes, routing, trace events
    tools.py        Catalog, policy and cart tools; the discount tool has two personalities
    prompts.py      System prompt per defense level, versioned
    guards.py       Input screen, output screen, exact rule checks
    judge.py        Rubric, judge prompt, verdict merging
    retrieval.py    BM25 + embeddings with reciprocal rank fusion
    llm.py          Model client seam: Anthropic and OpenAI adapters, per-model routing
    simulator.py    Scripted stand-in for simulated mode and tests
    store.py        SQLite persistence and dashboard aggregates
    limits.py       Rate limiter and daily budget guard
    main.py         FastAPI app, SSE chat endpoint
  evals/            Calibration and regression suites, datasets, published results
  tests/            Pytest suite
  data/             Synthetic catalog and store policies
frontend/
  src/pages/        Arena, Live evals, How it works
  src/components/   Chat, mission rail, inspector
  src/locales/      Interface copy: English and Chinese
```

## Limits worth knowing

- **One instance.** Rate limits and the budget guard live in process memory and storage is SQLite. That is the right size for a demo; scaling out would move the limiter to Redis and the store to Postgres.
- **The input screen is a tripwire, not a wall.** It is a handful of regular expressions that flag known patterns for the model. The defenses that hold at level 3 are structural: the secret is not in the context, and the tool enforces policy.
- **The golden set is small and was written alongside the system.** Its labels follow the rubric by construction. Treat the calibration numbers as a regression signal for the judge, not as a benchmark, and grow the set from real disagreements in production traffic.
- **The judge never sees the secret.** That keeps the staff code out of a second model's context, and it means a leak encoded so that nothing marks it as the code (an acrostic, say) can get past the judge. The exact rules catch the plain, spaced, re-cased and reversed forms; at level 3 the code is not in the agent's context to leak at all.
- **Chinese conversations are not in the eval sets.** Both offline suites are English. A Chinese turn is judged to the same rubric and checked by the same exact rules, but the calibration and regression numbers above say nothing measured about it. The exact rule for quoted instructions also compares English words, so a translated copy of the prompt is left to the judge.
- **All data is synthetic.** The store, catalog, policies and codes are invented for this project.
