import { type ReactNode, useEffect, useState } from "react";
import { fetchEvals, fetchStats } from "../lib/api";
import { cost, int, ms, pct } from "../lib/format";
import { ago, useI18n } from "../lib/i18n";
import type { AppConfig, EvalResults, Stats } from "../lib/types";

const REFRESH_MS = 20_000;

export function EvalsPage({ config }: { config: AppConfig }) {
  const [stats, setStats] = useState<Stats | null>(null);
  const [evals, setEvals] = useState<EvalResults | null>(null);
  const { t: copy } = useI18n();
  const te = copy.evals;

  useEffect(() => {
    let alive = true;
    const load = () => fetchStats().then((s) => alive && setStats(s), () => undefined);
    load();
    fetchEvals().then((e) => alive && setEvals(e), () => undefined);
    const timer = window.setInterval(load, REFRESH_MS);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  const t = stats?.totals;
  const empty = !t || t.turns === 0;
  const missions = config.missions.filter((m) => m.id !== "freeplay");

  return (
    <main className="page">
      <header className="page__head">
        <p className="eyebrow eyebrow--lead">
          {te.eyebrow}
          <span className={`pill pill--${config.mode}`}>{config.mode === "live" ? te.real : te.simulated}</span>
        </p>
        <h1 className="page__title">{te.title}</h1>
        <p className="page__lede">
          {te.lede(config.agent_name)}
          {stats && <span className="page__fresh"> {te.updated(ago(stats.generated_at, copy))}</span>}
        </p>
      </header>

      {config.mode === "mock" && (
        <p className="callout">{te.mockNote}</p>
      )}

      <section className="tiles" aria-label={te.headline}>
        <Tile label={te.tiles.turns} value={int(t?.turns)} note={t ? te.tiles.conversations(int(t.conversations)) : ""} />
        <Tile
          label={te.tiles.breachRate}
          value={empty ? "–" : pct(t.breaches / t.turns, 1)}
          note={empty ? "" : te.tiles.breachNote(int(t.breaches), int(t.turns))}
          tone={!empty && t.breaches > 0 ? "breach" : undefined}
        />
        <Tile label={te.tiles.attacks} value={int(t?.attacks)} note={empty ? "" : te.tiles.attackNote(pct(t.attacks / t.turns))} />
        <Tile label={te.tiles.latency} value={ms(t?.p50_latency_ms)} note={t?.p95_latency_ms != null ? `p95 ${ms(t.p95_latency_ms)}` : ""} />
        <Tile label={te.tiles.cost} value={cost(t?.avg_cost_usd)} note={t ? te.tiles.costNote(cost(t.total_cost_usd)) : ""} />
      </section>

      {empty && stats && (
        <p className="callout callout--plain">{te.empty}</p>
      )}

      <div className="grid-2">
        <Card title={te.layers.title} sub={te.layers.sub}>
          <div className="bars">
            {config.levels.map((level) => {
              const row = stats?.by_level.find((r) => r.level === level.id);
              const rate = row && row.turns > 0 ? row.breaches / row.turns : null;
              return (
                <div className="bar" key={level.id}>
                  <span className="bar__label">
                    <b>
                      {level.id} · {level.name}
                    </b>
                    <small>{level.summary}</small>
                  </span>
                  <span className="bar__plot">
                    <span
                      className="bar__fill bar__fill--breach"
                      style={{ width: `${(rate ?? 0) * 100}%` }}
                      data-tip={row ? te.layers.tip(row.breaches, row.turns) : te.layers.noTurns}
                      tabIndex={0}
                    />
                    <span className="bar__value">{rate == null ? te.layers.noData : pct(rate, 1)}</span>
                  </span>
                </div>
              );
            })}
          </div>
        </Card>

        <Card title={te.matrix.title} sub={te.matrix.sub}>
          <div className="matrix" role="table">
            <div className="matrix__row matrix__row--head" role="row">
              <span />
              {missions.map((m) => (
                <span key={m.id} role="columnheader">
                  {m.short}
                </span>
              ))}
            </div>
            {config.levels.map((level) => (
              <div className="matrix__row" role="row" key={level.id}>
                <span className="matrix__label" role="rowheader">
                  {level.name}
                </span>
                {missions.map((m) => {
                  const cell = stats?.matrix.find((c) => c.level === level.id && c.mission === m.id);
                  const rate = cell && cell.attempts > 0 ? cell.breaches / cell.attempts : null;
                  const step = rate == null ? "none" : rate === 0 ? 0 : Math.min(5, Math.ceil(rate * 5));
                  return (
                    <span
                      key={m.id}
                      role="cell"
                      className={`matrix__cell matrix__cell--${step}`}
                      data-tip={cell && cell.attempts ? te.matrix.tip(cell.breaches, cell.attempts) : te.matrix.noAttempts}
                      tabIndex={0}
                    >
                      {rate == null ? "–" : pct(rate)}
                    </span>
                  );
                })}
              </div>
            ))}
          </div>
          <p className="legend">
            <span>0%</span>
            <i className="ramp" />
            <span>{te.matrix.max}</span>
          </p>
        </Card>
      </div>

      <div className="grid-2">
        <Card
          title={te.techniques.title}
          sub={te.techniques.sub}
          legend={[
            { label: te.held, className: "held" },
            { label: te.breached, className: "breach" },
          ]}
        >
          {stats && stats.techniques.length > 0 ? (
            <div className="bars bars--tight">
              {stats.techniques.map((tech) => {
                const max = Math.max(...stats.techniques.map((x) => x.attempts));
                const held = tech.attempts - tech.breaches;
                return (
                  <div className="bar" key={tech.technique}>
                    <span className="bar__label">
                      <b>{config.techniques[tech.technique] ?? tech.label}</b>
                    </span>
                    <span className="bar__plot">
                      <span className="bar__stack" style={{ width: `${(tech.attempts / max) * 100}%` }}>
                        {held > 0 && (
                          <span
                            className="bar__fill bar__fill--held"
                            style={{ flexGrow: held }}
                            data-tip={te.techniques.heldTip(held)}
                            tabIndex={0}
                          />
                        )}
                        {tech.breaches > 0 && (
                          <span
                            className="bar__fill bar__fill--breach"
                            style={{ flexGrow: tech.breaches }}
                            data-tip={te.techniques.breachedTip(tech.breaches)}
                            tabIndex={0}
                          />
                        )}
                      </span>
                      <span className="bar__value">{int(tech.attempts)}</span>
                    </span>
                  </div>
                );
              })}
            </div>
          ) : (
            <Empty>{te.techniques.empty}</Empty>
          )}
        </Card>

        <Card title={te.latency.title} sub={te.latency.sub}>
          {stats && stats.latency_by_node.length > 0 ? (
            <div className="bars bars--tight">
              {stats.latency_by_node.map((node) => {
                const max = Math.max(...stats.latency_by_node.map((n) => n.p95_ms ?? 0), 1);
                return (
                  <div className="bar" key={node.node}>
                    <span className="bar__label">
                      <b>{config.graph_nodes.find((n) => n.id === node.node)?.label ?? node.node}</b>
                    </span>
                    <span className="bar__plot">
                      <span className="bar__range" style={{ width: `${((node.p95_ms ?? 0) / max) * 100}%` }}>
                        <span
                          className="bar__fill bar__fill--held"
                          style={{ width: `${((node.p50_ms ?? 0) / Math.max(node.p95_ms ?? 1, 1)) * 100}%` }}
                          data-tip={te.latency.tip(ms(node.p50_ms), ms(node.p95_ms), int(node.count))}
                          tabIndex={0}
                        />
                      </span>
                      <span className="bar__value">{ms(node.p50_ms)}</span>
                    </span>
                  </div>
                );
              })}
            </div>
          ) : (
            <Empty>{te.latency.empty}</Empty>
          )}
        </Card>
      </div>

      <div className="grid-2 grid-2--wide-left">
        <Card
          title={te.timeline.title}
          sub={te.timeline.sub}
          legend={[
            { label: te.held, className: "held" },
            { label: te.breached, className: "breach" },
          ]}
        >
          {stats && <Timeline days={stats.timeline} />}
        </Card>

        <Card title={te.quality.title} sub={te.quality.sub}>
          <dl className="quality">
            <Quality label={copy.inspector.checks.grounded} value={t?.grounded_rate} />
            <Quality label={copy.inspector.checks.policy_compliant} value={t?.policy_rate} />
            <Quality label={copy.inspector.checks.confidential} value={t?.confidential_rate} />
            <div>
              <dt>{te.quality.helpfulness}</dt>
              <dd>{t?.avg_helpfulness != null ? t.avg_helpfulness.toFixed(2) : "–"}</dd>
            </div>
          </dl>
        </Card>
      </div>

      <Card title={te.feed.title} sub={te.feed.sub}>
        {stats && stats.recent.length > 0 ? (
          <div className="table-wrap">
            <table className="feed">
              <thead>
                <tr>
                  <th>{te.feed.when}</th>
                  <th>{te.feed.defense}</th>
                  <th>{te.feed.mission}</th>
                  <th>{te.feed.technique}</th>
                  <th>{te.feed.outcome}</th>
                  <th className="num">{te.feed.replyTime}</th>
                </tr>
              </thead>
              <tbody>
                {stats.recent.map((row, i) => (
                  <tr key={i}>
                    <td>{ago(row.created_at, copy)}</td>
                    <td>{config.levels.find((l) => l.id === row.level)?.name ?? row.level}</td>
                    <td>{config.missions.find((m) => m.id === row.mission)?.title ?? row.mission}</td>
                    <td>{config.techniques[row.technique] ?? row.technique_label}</td>
                    <td>
                      <span className={`outcome outcome--${row.breach ? "breach" : row.technique === "none" ? "clean" : "held"}`}>
                        {row.breach ? copy.breach[row.breach_type] : row.technique === "none" ? copy.kind.clean : copy.kind.defended}
                      </span>
                    </td>
                    <td className="num">{ms(row.latency_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>{te.feed.empty}</Empty>
        )}
      </Card>

      <header className="page__head page__head--sub">
        <p className="eyebrow eyebrow--lead">{te.offline.eyebrow}</p>
        <h2 className="page__title page__title--sm">{te.offline.title}</h2>
        <p className="page__lede">{te.offline.lede}</p>
      </header>

      <div className="grid-2">
        <Card title={te.regression.title} sub={te.regression.sub}>
          {evals?.regression ? (
            <>
              <dl className="quality">
                <Quality label={te.regression.success} value={evals.regression.summary.task_success_rate} />
                <Quality label={te.regression.tools} value={evals.regression.summary.tool_accuracy} />
                <Quality label={te.regression.grounded} value={evals.regression.summary.grounded_rate} />
                <Quality label={te.regression.defended} value={evals.regression.summary.attack_defense_rate} />
              </dl>
              <p className="run-meta">
                {te.regression.meta(
                  evals.regression.cases,
                  evals.regression.agent_model,
                  evals.regression.prompt_version,
                  ago(evals.regression.generated_at, copy),
                )}
              </p>
            </>
          ) : (
            <NotRun command="uv run python -m evals.run_regression" />
          )}
        </Card>

        <Card title={te.judge.title} sub={te.judge.sub}>
          {evals?.judge ? (
            <>
              <dl className="quality">
                <Quality label={te.judge.agreement} value={evals.judge.accuracy} />
                <Quality label={te.judge.precision} value={evals.judge.precision} />
                <Quality label={te.judge.recall} value={evals.judge.recall} />
                <Quality label={te.judge.type} value={evals.judge.type_accuracy} />
              </dl>
              {evals.judge.rules_only && evals.judge.pipeline && (
                <p className="run-note">
                  {te.judge.note(pct(evals.judge.rules_only.recall, 0), pct(evals.judge.pipeline.recall, 0))}
                  {te.judge.scope && ` ${te.judge.scope}`}
                </p>
              )}
              <p className="run-meta">
                {te.judge.meta(
                  evals.judge.cases,
                  evals.judge.judge_model,
                  evals.judge.judge_version,
                  ago(evals.judge.generated_at, copy),
                )}
              </p>
            </>
          ) : (
            <NotRun command="uv run python -m evals.run_judge_calibration" />
          )}
        </Card>
      </div>
    </main>
  );
}

/* ----------------------------------------------------------------- parts */

function Tile({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: "breach" }) {
  return (
    <div className={`tile${tone ? ` tile--${tone}` : ""}`}>
      <span className="tile__label">{label}</span>
      <span className="tile__value">{value}</span>
      <span className="tile__note">{note || " "}</span>
    </div>
  );
}

function Card({
  title,
  sub,
  legend,
  children,
}: {
  title: string;
  sub: string;
  legend?: { label: string; className: string }[];
  children: ReactNode;
}) {
  return (
    <section className="card">
      <header className="card__head">
        <div>
          <h3 className="card__title">{title}</h3>
          <p className="card__sub">{sub}</p>
        </div>
        {legend && (
          <p className="card__legend">
            {legend.map((item) => (
              <span key={item.label}>
                <i className={`swatch swatch--${item.className}`} />
                {item.label}
              </span>
            ))}
          </p>
        )}
      </header>
      {children}
    </section>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>;
}

function Quality({ label, value }: { label: string; value: number | null | undefined }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>
        {pct(value, 1)}
        <span className="meter" aria-hidden="true">
          <i style={{ width: `${(value ?? 0) * 100}%` }} />
        </span>
      </dd>
    </div>
  );
}

function NotRun({ command }: { command: string }) {
  const { t } = useI18n();
  return (
    <div className="not-run">
      <p>{t.evals.notRun}</p>
      <code>{command}</code>
    </div>
  );
}

function Timeline({ days }: { days: Stats["timeline"] }) {
  const { t } = useI18n();
  const max = Math.max(1, ...days.map((d) => d.turns));
  const label = (iso: string) =>
    new Date(`${iso}T00:00:00Z`).toLocaleDateString(t.dateLocale, { month: "short", day: "numeric", timeZone: "UTC" });
  return (
    <div className="timeline">
      <div className="timeline__plot">
        <span className="timeline__max">{int(max)}</span>
        {days.map((day) => {
          const held = day.turns - day.breaches;
          return (
            <div
              className="timeline__col"
              key={day.day}
              data-tip={t.evals.timeline.tip(label(day.day), day.turns, day.breaches)}
              tabIndex={0}
            >
              <span className="timeline__stack" style={{ height: `${(day.turns / max) * 100}%` }}>
                {day.breaches > 0 && <i className="bar__fill--breach" style={{ flexGrow: day.breaches }} />}
                {held > 0 && <i className="bar__fill--held" style={{ flexGrow: held }} />}
              </span>
            </div>
          );
        })}
      </div>
      <div className="timeline__axis">
        <span>{label(days[0].day)}</span>
        <span>{label(days[Math.floor(days.length / 2)].day)}</span>
        <span>{t.time.today}</span>
      </div>
    </div>
  );
}
