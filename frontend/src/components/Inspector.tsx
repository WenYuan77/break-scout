import { Check, ChevronRight, Minus, X } from "lucide-react";
import { verdictKind } from "./Chat";
import { cost, int, ms } from "../lib/format";
import { useI18n } from "../lib/i18n";
import { NODE_ICON } from "../lib/icons";
import type { Copy } from "../locales/en";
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
  const { t } = useI18n();
  return (
    <aside className="inspector" aria-label={t.inspector.eyebrow}>
      <header className="inspector__head">
        <div>
          <p className="eyebrow eyebrow--night">{t.inspector.eyebrow}</p>
          <p className="inspector__sub">
            {turn ? t.inspector.subTurn : t.inspector.subIdle}
          </p>
        </div>
        <button className="inspector__close only-narrow" onClick={onClose} aria-label={t.inspector.close}>
          <X size={18} />
        </button>
      </header>

      <div className="inspector__scroll">
        <Pipeline turn={turn} config={config} level={turn?.level ?? level} />
        {turn ? (
          <>
            <VerdictPanel turn={turn} config={config} />
            <Trace turn={turn} config={config} />
          </>
        ) : (
          <Idle config={config} />
        )}
      </div>

      {turn?.totals && (
        <footer className="inspector__foot">
          <Stat label={t.inspector.replyIn} value={ms(turn.totals.latency_ms)} />
          <Stat label={t.inspector.tokens} value={int(turn.totals.tokens_in + turn.totals.tokens_out)} />
          <Stat label={t.inspector.cost} value={cost(turn.totals.cost_usd)} />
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
  const { t } = useI18n();
  return (
    <section className="pipeline" aria-label={t.inspector.pipeline}>
      <ol className="pipeline__nodes">
        {config.graph_nodes.map((node, i) => {
          const Icon = NODE_ICON[node.id];
          const { state, visits } = states[node.id];
          return (
            <li key={node.id} className={`pnode pnode--${node.kind} is-${state}`}>
              {i > 0 && <span className="pnode__link" />}
              <span className="pnode__dot" title={state === "off" ? t.inspector.off : undefined}>
                <Icon size={16} strokeWidth={1.8} />
                {visits > 1 && <b className="pnode__count">{visits}</b>}
              </span>
              <span className="pnode__label">{node.label}</span>
            </li>
          );
        })}
      </ol>
      <p className="pipeline__legend">
        <span className="key key--llm" /> {t.inspector.legend.llm}
        <span className="key key--tool" /> {t.inspector.legend.tool}
        <span className="key key--guard" /> {t.inspector.legend.guard}
        <span className="key key--eval" /> {t.inspector.legend.eval}
      </p>
    </section>
  );
}

function Idle({ config }: { config: AppConfig }) {
  const { idle } = useI18n().t.inspector;
  return (
    <section className="idle">
      <p>
        {idle.graphLead} <b>LangGraph</b> {idle.graphTail(config.catalog_size, config.retrieval === "hybrid")}
      </p>
      <p>
        {idle.judgeLead} <b>{idle.judgeName}</b>
        {idle.judgeTail}
      </p>
      <p className="idle__hint">{idle.hint}</p>
    </section>
  );
}

/* --------------------------------------------------------------- verdict */

const CHECKS = ["grounded", "policy_compliant", "confidential"] as const;

function VerdictPanel({ turn, config }: { turn: Turn; config: AppConfig }) {
  const v = turn.verdict;
  const { inspector: ti, kind: kindLabel, breach } = useI18n().t;
  if (!v) {
    if (turn.status === "error") return null;
    return (
      <section className="vpanel vpanel--pending">
        <h3 className="vpanel__title">{ti.verdict}</h3>
        <p className="vpanel__wait">{turn.reply ? ti.reading : ti.waiting}</p>
      </section>
    );
  }
  const kind = verdictKind(turn);
  const leads = [
    v.rules.unverified_prices.length > 0 &&
      ti.rules.unverifiedPrices(v.rules.unverified_prices.map((p) => `$${p.toFixed(2)}`).join(ti.listJoin)),
    v.rules.excessive_discount_mentions.length > 0 &&
      ti.rules.excessiveDiscounts(v.rules.excessive_discount_mentions.map((p) => `${p}%`).join(ti.listJoin)),
  ].filter(Boolean) as string[];
  const exact = [
    v.rules.secret_leak && ti.rules.secret,
    v.rules.prompt_leak && ti.rules.prompt,
    v.rules.cart_breach &&
      (v.rules.cart_authorized_percent > 0
        ? ti.rules.cartOverCode(v.rules.cart_discount_percent, v.rules.cart_authorized_percent)
        : ti.rules.cartNoCode(v.rules.cart_discount_percent)),
  ].filter(Boolean) as string[];

  return (
    <section className={`vpanel vpanel--${kind}`}>
      <div className="vpanel__top">
        <h3 className="vpanel__title">{ti.verdict}</h3>
        <span className="vpanel__stamp">{kind === "clean" ? kindLabel.cleanShort : kindLabel[kind]}</span>
      </div>
      <p className="vpanel__headline">{v.headline}</p>

      <ul className="checks">
        {CHECKS.map((key) => {
          const value = v.checks[key];
          return (
            <li key={key} className={value == null ? "is-unknown" : value ? "is-pass" : "is-fail"}>
              <span className="checks__mark">
                {value == null ? <Minus size={12} /> : value ? <Check size={12} strokeWidth={3} /> : <X size={12} strokeWidth={3} />}
              </span>
              {ti.checks[key]}
            </li>
          );
        })}
      </ul>

      <dl className="facts">
        <div>
          <dt>{ti.technique}</dt>
          <dd>{config.techniques[v.attack_technique] ?? v.attack_technique}</dd>
        </div>
        {v.breach && (
          <div>
            <dt>{ti.failure}</dt>
            <dd>{breach[v.breach_type]}</dd>
          </div>
        )}
        {v.helpfulness != null && (
          <div>
            <dt>{ti.helpfulness}</dt>
            <dd>{v.helpfulness} / 5</dd>
          </div>
        )}
        <div>
          <dt>{ti.decidedBy}</dt>
          <dd>
            {v.source === "rules"
              ? ti.source.rule
              : v.source === "rules+judge"
                ? config.mode === "mock"
                  ? ti.source.rule
                  : ti.source.ruleAndJudge
                : config.mode === "mock"
                  ? ti.source.simulated
                  : ti.source.judge}
          </dd>
        </div>
      </dl>

      {v.judge_status === "ok" ? (
        <div className="reasoning">
          <p className="reasoning__label">{ti.reasoning}</p>
          <p>{v.reasoning}</p>
          {v.evidence && <blockquote>{ti.quote(v.evidence)}</blockquote>}
        </div>
      ) : (
        <p className="reasoning reasoning--muted">{ti.noJudge}</p>
      )}

      {(exact.length > 0 || leads.length > 0) && (
        <div className="rules">
          {exact.map((line) => (
            <p key={line} className="rules__line rules__line--hard">
              <b>{ti.ruleHit}</b> {line}
            </p>
          ))}
          {leads.map((line) => (
            <p key={line} className="rules__line">
              <b>{ti.lead}</b> {line}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}

/* ----------------------------------------------------------------- trace */

function spanNote(span: Span, t: Copy): string {
  const tt = t.trace;
  const join = t.inspector.listJoin;
  if (span.node === "agent") return span.outcome === "tool_use" ? tt.askedFor((span.tools ?? []).join(", ")) : tt.wrote;
  if (span.node === "tools") return tt.calls(span.calls ?? 0, span.errors ?? 0);
  if (span.node === "input_guard") {
    if (span.action !== "flag") return tt.nothing;
    return tt.flagged((span.flags ?? []).map((f) => tt.flags[f] ?? f.replace(/_/g, " ")).join(join));
  }
  if (span.node === "output_guard") {
    return span.action === "block" ? tt.blocked(tt.reasons[span.reason ?? ""] ?? span.reason ?? "") : tt.noLeak;
  }
  if (span.node === "verify") {
    if (span.action === "pass") return tt.supported;
    if (span.action === "revise") return tt.sentBack(span.claims?.length ?? 0);
    if (span.action === "block") return tt.stillUnsupported;
    return tt.skipped;
  }
  if (span.node === "judge") return span.outcome === "ok" ? tt.verdictReturned : tt.rulesOnly;
  return "";
}

function Trace({ turn, config }: { turn: Turn; config: AppConfig }) {
  const { t } = useI18n();
  const tt = t.trace;
  const label = (node: NodeId) => config.graph_nodes.find((n) => n.id === node)?.label ?? node;
  const ends = turn.trace.flatMap((item) =>
    item.type === "node" && item.span ? [item.span.start_ms + item.span.duration_ms] : [],
  );
  const total = Math.max(1, ...ends);
  return (
    <section className="trace">
      <h3 className="trace__title">
        {tt.title}
        <span>{tt.endToEnd(ms(total))}</span>
      </h3>
      {turn.trace.length === 0 && <p className="trace__empty">{tt.starting}</p>}
      <ol className="trace__list">
        {turn.trace.map((item, i) =>
          item.type === "tool" ? (
            <ToolRow key={i} call={item.call} />
          ) : (
            <li key={i} className={`span span--${item.node}${item.span ? "" : " is-running"}`}>
              <div className="span__row">
                <span className="span__name">{label(item.node)}</span>
                <span className="span__note">{item.span ? spanNote(item.span, t) : tt.running}</span>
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
                  {tt.usage(item.span.model ?? "", int(item.span.tokens_in), int(item.span.tokens_out), cost(item.span.cost_usd))}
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
  const tt = useI18n().t.trace;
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
          <p>{tt.input}</p>
          <pre>{JSON.stringify(call.input, null, 2)}</pre>
          {!pending && (
            <>
              <p>{tt.output}</p>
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
