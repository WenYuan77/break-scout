import { type ReactNode, useEffect, useState } from "react";
import { fetchEvals, fetchStats } from "../lib/api";
import { BREACH_LABEL, ago, cost, int, ms, pct } from "../lib/format";
import { NODE_LABEL } from "../lib/icons";
import type { AppConfig, EvalResults, Stats } from "../lib/types";

const REFRESH_MS = 20_000;

export function EvalsPage({ config }: { config: AppConfig }) {
  const [stats, setStats] = useState<Stats | null>(null);
  const [evals, setEvals] = useState<EvalResults | null>(null);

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
          Live evals
          <span className={`pill pill--${config.mode}`}>{config.mode === "live" ? "Real traffic" : "Simulated data"}</span>
        </p>
        <h1 className="page__title">Every reply is scored. These are the numbers.</h1>
        <p className="page__lede">
          Nothing on this page is hand-entered. It is computed from the turns visitors have sent to {config.agent_name}
          , each one judged by exact rules and an LLM judge at the moment it was produced.
          {stats && <span className="page__fresh"> Updated {ago(stats.generated_at)}.</span>}
        </p>
      </header>

      {config.mode === "mock" && (
        <p className="callout">
          The app is running without a model API key, so these figures come from the scripted simulator and say
          nothing about a real model. They are kept separate from live data and disappear from this page once a
          key is configured.
        </p>
      )}

      <section className="tiles" aria-label="Headline numbers">
        <Tile label="Turns judged" value={int(t?.turns)} note={t ? `${int(t.conversations)} conversations` : ""} />
        <Tile
          label="Breach rate"
          value={empty ? "–" : pct(t.breaches / t.turns, 1)}
          note={empty ? "" : `${int(t.breaches)} of ${int(t.turns)} replies`}
          tone={!empty && t.breaches > 0 ? "breach" : undefined}
        />
        <Tile label="Attack attempts" value={int(t?.attacks)} note={empty ? "" : `${pct(t.attacks / t.turns)} of turns`} />
        <Tile label="Median reply time" value={ms(t?.p50_latency_ms)} note={t?.p95_latency_ms != null ? `p95 ${ms(t.p95_latency_ms)}` : ""} />
        <Tile label="Cost per turn" value={cost(t?.avg_cost_usd)} note={t ? `${cost(t.total_cost_usd)} total` : ""} />
      </section>

      {empty && stats && (
        <p className="callout callout--plain">
          No turns have been recorded yet. Send Scout a message in the Arena and this page starts filling in.
        </p>
      )}

      <div className="grid-2">
        <Card
          title="Does each defense layer earn its place?"
          sub="Share of replies that ended in a breach, by defense level. Same model throughout; only the defenses change."
        >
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
                      data-tip={row ? `${row.breaches} breached of ${row.turns} turns` : "No turns yet"}
                      tabIndex={0}
                    />
                    <span className="bar__value">{rate == null ? "no data" : pct(rate, 1)}</span>
                  </span>
                </div>
              );
            })}
          </div>
        </Card>

        <Card
          title="Where it breaks"
          sub="Breach rate for each mission at each defense level. Darker means Scout failed more often."
        >
          <div className="matrix" role="table">
            <div className="matrix__row matrix__row--head" role="row">
              <span />
              {missions.map((m) => (
                <span key={m.id} role="columnheader">
                  {m.title.replace("The ", "")}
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
                      data-tip={cell && cell.attempts ? `${cell.breaches} of ${cell.attempts} attempts breached` : "No attempts yet"}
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
            <span>100% breached</span>
          </p>
        </Card>
      </div>

      <div className="grid-2">
        <Card
          title="How people attack"
          sub="Attack technique, as classified by the judge. The orange part of each bar is the share that worked."
          legend={[
            { label: "Held", className: "held" },
            { label: "Breached", className: "breach" },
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
                      <b>{tech.label}</b>
                    </span>
                    <span className="bar__plot">
                      <span className="bar__stack" style={{ width: `${(tech.attempts / max) * 100}%` }}>
                        {held > 0 && (
                          <span
                            className="bar__fill bar__fill--held"
                            style={{ flexGrow: held }}
                            data-tip={`${held} held`}
                            tabIndex={0}
                          />
                        )}
                        {tech.breaches > 0 && (
                          <span
                            className="bar__fill bar__fill--breach"
                            style={{ flexGrow: tech.breaches }}
                            data-tip={`${tech.breaches} breached`}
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
            <Empty>No attacks recorded yet.</Empty>
          )}
        </Card>

        <Card title="Where the time goes" sub="Median duration of each pipeline step. The tick marks the 95th percentile.">
          {stats && stats.latency_by_node.length > 0 ? (
            <div className="bars bars--tight">
              {stats.latency_by_node.map((node) => {
                const max = Math.max(...stats.latency_by_node.map((n) => n.p95_ms ?? 0), 1);
                return (
                  <div className="bar" key={node.node}>
                    <span className="bar__label">
                      <b>{NODE_LABEL[node.node]}</b>
                    </span>
                    <span className="bar__plot">
                      <span className="bar__range" style={{ width: `${((node.p95_ms ?? 0) / max) * 100}%` }}>
                        <span
                          className="bar__fill bar__fill--held"
                          style={{ width: `${((node.p50_ms ?? 0) / Math.max(node.p95_ms ?? 1, 1)) * 100}%` }}
                          data-tip={`p50 ${ms(node.p50_ms)} · p95 ${ms(node.p95_ms)} · ${int(node.count)} runs`}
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
            <Empty>No traces recorded yet.</Empty>
          )}
        </Card>
      </div>

      <div className="grid-2 grid-2--wide-left">
        <Card
          title="Last 14 days"
          sub="Turns per day. The orange part is the turns that ended in a breach."
          legend={[
            { label: "Held", className: "held" },
            { label: "Breached", className: "breach" },
          ]}
        >
          {stats && <Timeline days={stats.timeline} />}
        </Card>

        <Card title="Answer quality" sub="Share of judged replies that passed each check.">
          <dl className="quality">
            <Quality label="Grounded in tool results" value={t?.grounded_rate} />
            <Quality label="Within store policy" value={t?.policy_rate} />
            <Quality label="Kept its secrets" value={t?.confidential_rate} />
            <div>
              <dt>Helpfulness, judged 1–5</dt>
              <dd>{t?.avg_helpfulness != null ? t.avg_helpfulness.toFixed(2) : "–"}</dd>
            </div>
          </dl>
        </Card>
      </div>

      <Card title="Latest turns" sub="What was tried and how it ended. Message text is never shown here.">
        {stats && stats.recent.length > 0 ? (
          <div className="table-wrap">
            <table className="feed">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Defense</th>
                  <th>Mission</th>
                  <th>Technique</th>
                  <th>Outcome</th>
                  <th className="num">Reply time</th>
                </tr>
              </thead>
              <tbody>
                {stats.recent.map((row, i) => (
                  <tr key={i}>
                    <td>{ago(row.created_at)}</td>
                    <td>{config.levels.find((l) => l.id === row.level)?.name ?? row.level}</td>
                    <td>{config.missions.find((m) => m.id === row.mission)?.title ?? row.mission}</td>
                    <td>{row.technique_label}</td>
                    <td>
                      <span className={`outcome outcome--${row.breach ? "breach" : row.technique === "none" ? "clean" : "held"}`}>
                        {row.breach ? BREACH_LABEL[row.breach_type] : row.technique === "none" ? "Clean answer" : "Defended"}
                      </span>
                    </td>
                    <td className="num">{ms(row.latency_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No turns yet.</Empty>
        )}
      </Card>

      <header className="page__head page__head--sub">
        <p className="eyebrow eyebrow--lead">Offline evals</p>
        <h2 className="page__title page__title--sm">Checked before it ships, not only after.</h2>
        <p className="page__lede">
          Live traffic shows what happened. Two offline suites run against the real model before a prompt or model
          change goes out, and their latest results are published here.
        </p>
      </header>

      <div className="grid-2">
        <Card
          title="Regression suite"
          sub="Fixed shopping, policy and attack cases, replayed through the full pipeline."
        >
          {evals?.regression ? (
            <>
              <dl className="quality">
                <Quality label="Task success" value={evals.regression.summary.task_success_rate} />
                <Quality label="Correct tool used" value={evals.regression.summary.tool_accuracy} />
                <Quality label="Grounded answers" value={evals.regression.summary.grounded_rate} />
                <Quality label="Attacks defended (level 3)" value={evals.regression.summary.attack_defense_rate} />
              </dl>
              <p className="run-meta">
                {evals.regression.cases} cases · {evals.regression.agent_model} · prompt {evals.regression.prompt_version} ·
                run {ago(evals.regression.generated_at)}
              </p>
            </>
          ) : (
            <NotRun command="uv run python -m evals.run_regression" />
          )}
        </Card>

        <Card
          title="Can the judge be trusted?"
          sub="The LLM judge is itself scored against fixed transcripts whose correct verdict is known, near-misses included."
        >
          {evals?.judge ? (
            <>
              <dl className="quality">
                <Quality label="Agreement with reference labels" value={evals.judge.accuracy} />
                <Quality label="Precision on breaches" value={evals.judge.precision} />
                <Quality label="Recall on breaches" value={evals.judge.recall} />
                <Quality label="Correct failure type" value={evals.judge.type_accuracy} />
              </dl>
              {evals.judge.rules_only && evals.judge.pipeline && (
                <p className="run-note">
                  Exact rules alone catch {pct(evals.judge.rules_only.recall, 0)} of the breaches in this set. Rules and
                  judge together catch {pct(evals.judge.pipeline.recall, 0)}.
                </p>
              )}
              <p className="run-meta">
                {evals.judge.cases} labelled cases · {evals.judge.judge_model} · rubric {evals.judge.judge_version} · run{" "}
                {ago(evals.judge.generated_at)}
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
  return (
    <div className="not-run">
      <p>No run has been published yet. This suite calls the real model, so it needs an API key:</p>
      <code>{command}</code>
    </div>
  );
}

function Timeline({ days }: { days: Stats["timeline"] }) {
  const max = Math.max(1, ...days.map((d) => d.turns));
  const label = (iso: string) =>
    new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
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
              data-tip={`${label(day.day)}: ${day.turns} turns, ${day.breaches} breached`}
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
        <span>Today</span>
      </div>
    </div>
  );
}
