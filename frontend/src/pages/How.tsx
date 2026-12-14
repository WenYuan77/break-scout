import { ArrowRight, Check, Github, Linkedin, Minus, Repeat } from "lucide-react";
import type { MouseEvent } from "react";
import { useI18n } from "../lib/i18n";
import { NODE_ICON } from "../lib/icons";
import type { AppConfig, NodeId } from "../lib/types";
import { SITE } from "../site";

/** Pipeline order, and whether a stage runs at every defense level or only the third. */
const STAGES: { id: NodeId; always: boolean }[] = [
  { id: "input_guard", always: false },
  { id: "agent", always: true },
  { id: "tools", always: true },
  { id: "output_guard", always: false },
  { id: "verify", always: false },
  { id: "judge", always: true },
];

export function HowPage({ config, go }: { config: AppConfig; go: (to: string) => (e: MouseEvent) => void }) {
  const { t } = useI18n();
  const h = t.how;
  return (
    <main className="page page--how">
      <header className="page__head">
        <p className="eyebrow eyebrow--lead">{h.eyebrow}</p>
        <h1 className="page__title">{h.title}</h1>
        <p className="page__lede">{h.lede}</p>
      </header>

      <section className="block">
        <h2 className="block__title">{h.pipeline.title}</h2>
        <p className="block__lede">{h.pipeline.lede}</p>
        <ol className="stages">
          {STAGES.map((stage, i) => {
            const node = config.graph_nodes.find((n) => n.id === stage.id)!;
            const Icon = NODE_ICON[stage.id];
            return (
              <li key={stage.id} className={`stage stage--${node.kind}`}>
                <div className="stage__top">
                  <span className="stage__icon">
                    <Icon size={18} strokeWidth={1.8} />
                  </span>
                  <span className="stage__num">{String(i + 1).padStart(2, "0")}</span>
                </div>
                <h3 className="stage__name">{node.label}</h3>
                <p className="stage__body">{h.pipeline.stages[stage.id]}</p>
                <p className="stage__when">
                  {stage.id === "tools" && (
                    <span className="stage__loop">
                      <Repeat size={11} /> {h.pipeline.loops}
                    </span>
                  )}
                  <span>{stage.always ? h.pipeline.always : h.pipeline.level3}</span>
                </p>
              </li>
            );
          })}
        </ol>
      </section>

      <section className="block">
        <h2 className="block__title">{h.ablation.title}</h2>
        <p className="block__lede">{h.ablation.lede}</p>
        <div className="table-wrap">
          <table className="ablation">
            <thead>
              <tr>
                <th />
                {config.levels.map((l) => (
                  <th key={l.id}>
                    <span className="ablation__num">{l.id}</span>
                    {l.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {h.ablation.rows.map((row) => (
                <tr key={row.layer}>
                  <th scope="row">{row.layer}</th>
                  {row.cells.map((cell, i) => (
                    <td key={i} className={cell === true ? "is-on" : cell === false ? "is-off" : ""}>
                      {cell === true ? (
                        <>
                          <Check size={14} strokeWidth={2.6} /> {h.ablation.on}
                        </>
                      ) : cell === false ? (
                        <>
                          <Minus size={14} /> {h.ablation.off}
                        </>
                      ) : (
                        cell
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="block__note">{h.ablation.note}</p>
      </section>

      <section className="block">
        <h2 className="block__title">{h.judged.title}</h2>
        <div className="duo">
          {h.judged.items.map((item) => (
            <div className="duo__item" key={item.title}>
              <h3>{item.title}</h3>
              <p>{item.body}</p>
              <ul>
                {item.points.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>

      <section className="block">
        <h2 className="block__title">{h.built.title}</h2>
        <div className="duo duo--plain">
          {h.built.items.map((item) => (
            <div className="duo__item" key={item.title}>
              <h3>{item.title}</h3>
              <p>{item.body}</p>
            </div>
          ))}
        </div>
        <ul className="stack">
          {h.built.stack.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <p className="block__note">
          {h.built.running.lead} <code>{config.agent_model}</code>
          {h.built.running.judge} <code>{config.judge_model}</code>
          {h.built.running.retrieval(config.retrieval === "hybrid", config.catalog_size)}{" "}
          <code>{config.prompt_version}</code>
          {h.built.running.end}
        </p>
      </section>

      <section className="author">
        <div>
          <p className="eyebrow eyebrow--lead">{h.author.eyebrow}</p>
          <h2 className="author__name">{SITE.author}</h2>
          <p className="author__role">{h.author.role(t.server.role[SITE.role] ?? SITE.role)}</p>
        </div>
        <div className="author__links">
          <a className="solid-btn solid-btn--ember" href="/" onClick={go("/")}>
            {h.author.tryIt} <ArrowRight size={16} />
          </a>
          <a className="ghost-btn" href={SITE.linkedin} target="_blank" rel="noreferrer">
            <Linkedin size={15} /> LinkedIn
          </a>
          {SITE.github && (
            <a className="ghost-btn" href={SITE.github} target="_blank" rel="noreferrer">
              <Github size={15} /> {h.author.source}
            </a>
          )}
        </div>
      </section>
    </main>
  );
}
