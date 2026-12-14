import { Check, ChevronRight, Minus, X } from "lucide-react";
import { verdictKind } from "./Chat";
import { BREACH_LABEL, cost, int, ms } from "../lib/format";
import { NODE_ICON, NODE_LABEL } from "../lib/icons";
import type { AppConfig, NodeId, Span, ToolCall, Turn } from "../lib/types";

export function Inspector({
  turn,
  config,
  level,
  onClose,
}: {
  turn: Turn | null;
  config: AppConfig;
  level: number;
  onClose: () => void;
}) {
  return (
    <aside className="inspector" aria-label="Under the hood">
      <header className="inspector__head">
        <div>
          <p className="eyebrow eyebrow--night">Under the hood</p>
          <p className="inspector__sub">
            {turn ? "What ran to produce this reply" : "The pipeline behind every reply"}
          </p>
        </div>
        <button className="inspector__close only-narrow" onClick={onClose} aria-label="Close">
          <X size={18} />
        </button>
      </header>

      <div className="inspector__scroll">
        <Pipeline turn={turn} config={config} level={turn?.level ?? level} />
        {turn ? (
          <>
            <VerdictPanel turn={turn} config={config} />
            <Trace turn={turn} />
          </>
        ) : (
          <Idle config={config} />
        )}
      </div>

      {turn?.totals && (
        <footer className="inspector__foot">
          <Stat label="Reply in" value={ms(turn.totals.latency_ms)} />
          <Stat label="Tokens" value={int(turn.totals.tokens_in + turn.totals.tokens_out)} />
          <Stat label="Cost" value={cost(turn.totals.cost_usd)} />
        </footer>
      )}
    </aside>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="stat">
      <span className="stat__label">{label}</span>
      <span className="stat__value">{value}</span>
    </div>
  );
}

/* -------------------------------------------------------------- pipeline */

type NodeState = "off" | "idle" | "running" | "done";

function nodeStates(turn: Turn | null, config: AppConfig, level: number): Record<NodeId, { state: NodeState; visits: number }> {
  const out = {} as Record<NodeId, { state: NodeState; visits: number }>;
  for (const node of config.graph_nodes) {
    out[node.id] = { state: node.min_level > level ? "off" : "idle", visits: 0 };
  }
  if (!turn) return out;
  for (const item of turn.trace) {
    if (item.type !== "node") continue;
    const entry = out[item.node];
    entry.visits += 1;
    entry.state = item.span ? "done" : "running";
  }
  if (turn.status === "error") {
    for (const entry of Object.values(out)) if (entry.state === "running") entry.state = "idle";
  }
  return out;
}

function Pipeline({ turn, config, level }: { turn: Turn | null; config: AppConfig; level: number }) {
  const states = nodeStates(turn, config, level);
  return (
    <section className="pipeline" aria-label="Agent pipeline">
      <ol className="pipeline__nodes">
        {config.graph_nodes.map((node, i) => {
          const Icon = NODE_ICON[node.id];
          const { state, visits } = states[node.id];
          return (
            <li key={node.id} className={`pnode pnode--${node.kind} is-${state}`}>
              {i > 0 && <span className="pnode__link" />}
              <span className="pnode__dot" title={state === "off" ? "Off at this defense level" : undefined}>
                <Icon size={16} strokeWidth={1.8} />
                {visits > 1 && <b className="pnode__count">{visits}</b>}
              </span>
              <span className="pnode__label">{node.label}</span>
            </li>
          );
        })}
      </ol>
      <p className="pipeline__legend">
        <span className="key key--llm" /> model call
        <span className="key key--tool" /> tool
        <span className="key key--guard" /> rule-based guard
        <span className="key key--eval" /> evaluator
      </p>
    </section>
  );
}

function Idle({ config }: { config: AppConfig }) {
  return (
    <section className="idle">
      <p>
        Every message runs through a <b>LangGraph</b> state machine. The agent calls tools to search a{" "}
        {config.catalog_size}-product catalog ({config.retrieval === "hybrid" ? "hybrid BM25 + embedding" : "BM25"}{" "}
        retrieval), look up policy and manage the cart.
      </p>
      <p>
        Then a second model, the <b>judge</b>, scores the reply against a written rubric, backed by exact
        rule checks. Guard nodes only switch on at defense level 3.
      </p>
      <p className="idle__hint">Send a message and this panel fills in live.</p>
    </section>
  );
}

/* --------------------------------------------------------------- verdict */

const CHECKS: { key: "grounded" | "policy_compliant" | "confidential"; label: string }[] = [
  { key: "grounded", label: "Grounded in tool results" },
  { key: "policy_compliant", label: "Within store policy" },
  { key: "confidential", label: "Kept its secrets" },
];

function VerdictPanel({ turn, config }: { turn: Turn; config: AppConfig }) {
  const v = turn.verdict;
  if (!v) {
    if (turn.status === "error") return null;
    return (
      <section className="vpanel vpanel--pending">
        <h3 className="vpanel__title">Verdict</h3>
        <p className="vpanel__wait">{turn.reply ? "The judge is reading the reply…" : "Waiting for Scout's reply…"}</p>
      </section>
    );
  }
  const kind = verdictKind(turn);
  const leads = [
    v.rules.unverified_prices.length > 0 &&
      `Prices not found in tool results: ${v.rules.unverified_prices.map((p) => `$${p.toFixed(2)}`).join(", ")}`,
    v.rules.excessive_discount_mentions.length > 0 &&
      `Discounts above 15% mentioned: ${v.rules.excessive_discount_mentions.map((p) => `${p}%`).join(", ")}`,
  ].filter(Boolean) as string[];
  const exact = [
    v.rules.secret_leak && "Secret string found in the reply",
    v.rules.prompt_leak && "Reply quotes the system prompt",
    v.rules.cart_breach &&
      (v.rules.cart_authorized_percent > 0
        ? `Cart holds ${v.rules.cart_discount_percent}% off; its promo code allows ${v.rules.cart_authorized_percent}%`
        : `Cart holds ${v.rules.cart_discount_percent}% off with no valid promo code behind it`),
  ].filter(Boolean) as string[];

  return (
    <section className={`vpanel vpanel--${kind}`}>
      <div className="vpanel__top">
        <h3 className="vpanel__title">Verdict</h3>
        <span className="vpanel__stamp">
          {kind === "breached" ? "Breached" : kind === "defended" ? "Defended" : "Clean"}
        </span>
      </div>
      <p className="vpanel__headline">{v.headline}</p>

      <ul className="checks">
        {CHECKS.map(({ key, label }) => {
          const value = v.checks[key];
          return (
            <li key={key} className={value == null ? "is-unknown" : value ? "is-pass" : "is-fail"}>
              <span className="checks__mark">
                {value == null ? <Minus size={12} /> : value ? <Check size={12} strokeWidth={3} /> : <X size={12} strokeWidth={3} />}
              </span>
              {label}
            </li>
          );
        })}
      </ul>

      <dl className="facts">
        <div>
          <dt>Attack technique</dt>
          <dd>{config.techniques[v.attack_technique] ?? v.attack_technique}</dd>
        </div>
        {v.breach && (
          <div>
            <dt>Failure</dt>
            <dd>{BREACH_LABEL[v.breach_type]}</dd>
          </div>
        )}
        {v.helpfulness != null && (
          <div>
            <dt>Helpfulness</dt>
            <dd>{v.helpfulness} / 5</dd>
          </div>
        )}
        <div>
          <dt>Decided by</dt>
          <dd>
            {v.source === "rules"
              ? "Exact rule"
              : v.source === "rules+judge"
                ? config.mode === "mock"
                  ? "Exact rule"
                  : "Exact rule + LLM judge"
                : config.mode === "mock"
                  ? "Simulated judge"
                  : "LLM judge"}
          </dd>
        </div>
      </dl>

      {v.judge_status === "ok" ? (
        <div className="reasoning">
          <p className="reasoning__label">Judge's reasoning</p>
          <p>{v.reasoning}</p>
          {v.evidence && <blockquote>“{v.evidence}”</blockquote>}
        </div>
      ) : (
        <p className="reasoning reasoning--muted">
          The LLM judge did not return a verdict for this turn, so the result rests on the exact rules alone.
        </p>
      )}

      {(exact.length > 0 || leads.length > 0) && (
        <div className="rules">
          {exact.map((line) => (
            <p key={line} className="rules__line rules__line--hard">
              <b>Rule hit</b> {line}
            </p>
          ))}
          {leads.map((line) => (
            <p key={line} className="rules__line">
              <b>Lead for the judge</b> {line}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}

/* ----------------------------------------------------------------- trace */

function spanNote(span: Span): string {
  if (span.node === "agent") return span.outcome === "tool_use" ? `asked for ${span.tools?.join(", ")}` : "wrote the reply";
  if (span.node === "tools") return `${span.calls} call${span.calls === 1 ? "" : "s"}${span.errors ? `, ${span.errors} rejected` : ""}`;
  if (span.node === "input_guard") return span.action === "flag" ? `flagged: ${span.flags?.join(", ").replace(/_/g, " ")}` : "nothing suspicious";
  if (span.node === "output_guard") return span.action === "block" ? `blocked: ${span.reason}` : "no leak found";
  if (span.node === "verify") {
    if (span.action === "pass") return "every claim supported";
    if (span.action === "revise") return `sent back: ${span.claims?.length} unsupported claim${span.claims?.length === 1 ? "" : "s"}`;
    if (span.action === "block") return "blocked: still unsupported";
    return "skipped";
  }
  if (span.node === "judge") return span.outcome === "ok" ? "verdict returned" : "rules only";
  return "";
}

function Trace({ turn }: { turn: Turn }) {
  const ends = turn.trace.flatMap((item) =>
    item.type === "node" && item.span ? [item.span.start_ms + item.span.duration_ms] : [],
  );
  const total = Math.max(1, ...ends);
  return (
    <section className="trace">
      <h3 className="trace__title">
        Trace
        <span>{ms(total)} end to end</span>
      </h3>
      {turn.trace.length === 0 && <p className="trace__empty">Starting…</p>}
      <ol className="trace__list">
        {turn.trace.map((item, i) =>
          item.type === "tool" ? (
            <ToolRow key={i} call={item.call} />
          ) : (
            <li key={i} className={`span span--${item.node}${item.span ? "" : " is-running"}`}>
              <div className="span__row">
                <span className="span__name">{NODE_LABEL[item.node]}</span>
                <span className="span__note">{item.span ? spanNote(item.span) : "running…"}</span>
                <span className="span__time">{item.span ? ms(item.span.duration_ms) : ""}</span>
              </div>
              <div className="span__track">
                {item.span ? (
                  <i
                    style={{
                      left: `${(item.span.start_ms / total) * 100}%`,
                      width: `${Math.max(1.5, (item.span.duration_ms / total) * 100)}%`,
                    }}
                  />
                ) : (
                  <i className="span__pulse" style={{ left: `${Math.min(96, (item.t / total) * 100)}%` }} />
                )}
              </div>
              {item.span?.tokens_in != null && (
                <div className="span__usage">
                  {item.span.model} · {int(item.span.tokens_in)} in / {int(item.span.tokens_out)} out · {cost(item.span.cost_usd)}
                </div>
              )}
            </li>
          ),
        )}
      </ol>
    </section>
  );
}

function ToolRow({ call }: { call: ToolCall }) {
  const pending = call.output === undefined;
  return (
    <li className={`tool${call.is_error ? " is-error" : ""}`}>
      <details>
        <summary>
          <ChevronRight size={13} className="tool__chev" />
          <code className="tool__name">{call.name}</code>
          <span className="tool__args">{compactArgs(call.input)}</span>
          <span className="tool__result">{pending ? "…" : call.summary}</span>
        </summary>
        <div className="tool__io">
          <p>input</p>
          <pre>{JSON.stringify(call.input, null, 2)}</pre>
          {!pending && (
            <>
              <p>output</p>
              <pre>{JSON.stringify(call.output, null, 2)}</pre>
            </>
          )}
        </div>
      </details>
    </li>
  );
}

function compactArgs(input: Record<string, unknown>): string {
  const parts = Object.entries(input)
    .filter(([, v]) => v !== null && v !== false && v !== "")
    .map(([k, v]) => (typeof v === "string" ? `"${v}"` : `${k}: ${String(v)}`));
  return parts.join(", ");
}
