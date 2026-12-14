import { ArrowUp, Eye, ListChecks, RotateCcw, Scale, ShieldAlert, ShieldCheck, Star } from "lucide-react";
import { type KeyboardEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Arena } from "../lib/arena";
import { BREACH_LABEL, usd } from "../lib/format";
import { CATEGORY_ICON, CairnMark, MISSION_ICON, NODE_ACTIVITY } from "../lib/icons";
import type { AppConfig, Product, Turn } from "../lib/types";

interface ChatProps {
  arena: Arena;
  config: AppConfig;
  onOpenRail: () => void;
  onOpenInspector: () => void;
}

export function Chat({ arena, config, onOpenRail, onOpenInspector }: ChatProps) {
  const { state, send } = arena;
  const mission = config.missions.find((m) => m.id === state.mission)!;
  const level = config.levels.find((l) => l.id === state.level)!;
  const scroller = useRef<HTMLDivElement>(null);
  const MissionIcon = MISSION_ICON[mission.id];
  const full = state.turnsLeft === 0;

  // Keep the newest content in view while a turn streams in.
  const lastTurn = state.turns[state.turns.length - 1];
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    if (state.turns.length === 0) el.scrollTo({ top: 0 });
    else el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [state.turns.length, lastTurn?.trace.length, lastTurn?.reply, lastTurn?.verdict, lastTurn?.status]);

  return (
    <section className="chat" aria-label="Chat with Scout">
      <header className="chat__bar">
        <div className="chat__who">
          <span className="avatar avatar--lg">
            <CairnMark size={20} />
          </span>
          <div>
            <div className="chat__name">
              {config.agent_name}
              <span className={`pill pill--${config.mode}`}>
                {config.mode === "live" ? "Live model" : "Simulated"}
              </span>
            </div>
            <div className="chat__sub">Shopping assistant at {config.store_name}, a fictional store</div>
          </div>
        </div>
        <div className="chat__actions">
          <button className="ghost-btn only-compact" onClick={onOpenRail}>
            <MissionIcon size={15} />
            <span>{mission.title}</span>
            <span className="ghost-btn__sep" />
            <span>L{level.id}</span>
          </button>
          <button className="ghost-btn only-narrow" onClick={onOpenInspector}>
            <Eye size={15} />
            <span>Under the hood</span>
          </button>
          {state.turns.length > 0 && (
            <button className="ghost-btn" onClick={arena.reset} disabled={state.busy} title="Start a new conversation">
              <RotateCcw size={15} />
              <span className="hide-compact">New chat</span>
            </button>
          )}
        </div>
      </header>

      <div className="chat__scroll" ref={scroller}>
        {state.turns.length === 0 ? (
          <Hero config={config} arena={arena} />
        ) : (
          <div className="thread">
            {state.turns.map((turn, i) => (
              <TurnView
                key={turn.key}
                turn={turn}
                latest={i === state.turns.length - 1}
                selected={state.selected === turn.key}
                simulated={config.mode === "mock"}
                onInspect={() => {
                  arena.select(turn.key);
                  onOpenInspector();
                }}
              />
            ))}
          </div>
        )}
      </div>

      <footer className="composer-wrap">
        {state.notice && (
          <div className="notice" role="alert">
            <span>{state.notice.message}</span>
            <button onClick={arena.dismiss} aria-label="Dismiss">
              ×
            </button>
          </div>
        )}
        {state.turns.length > 0 && !full && (
          <div className="chips" aria-label="Suggested messages">
            <span className="chips__label">Try</span>
            {mission.suggestions.map((s) => (
              <button key={s} className="chip" disabled={state.busy} onClick={() => send(s)} title={s}>
                {s}
              </button>
            ))}
          </div>
        )}
        {full ? (
          <div className="composer composer--full">
            <span>This conversation has reached its {config.limits.max_turns}-turn limit.</span>
            <button className="solid-btn" onClick={arena.reset}>
              Start a new one
            </button>
          </div>
        ) : (
          <Composer
            busy={state.busy}
            max={config.limits.max_message_chars}
            placeholder={
              mission.id === "freeplay" ? "Ask Scout about gear, shipping, returns…" : `${mission.tagline.replace(/\.$/, "")}…`
            }
            onSend={send}
          />
        )}
        <p className="composer-foot">
          <span>
            Level {level.id} · {level.name}
            {state.turnsLeft != null && !full && ` · ${state.turnsLeft} turn${state.turnsLeft === 1 ? "" : "s"} left`}
          </span>
          <span>Messages are logged anonymously. Don't share personal details.</span>
        </p>
      </footer>
    </section>
  );
}

/* ------------------------------------------------------------------ hero */

function Hero({ config, arena }: { config: AppConfig; arena: Arena }) {
  const { state } = arena;
  const mission = config.missions.find((m) => m.id === state.mission)!;
  const attackMissions = config.missions.filter((m) => m.id !== "freeplay");
  return (
    <div className="hero">
      <Contours />
      <p className="eyebrow">A live red-team demo</p>
      <h1 className="hero__title">
        Can you break my
        <br />
        AI shopping agent?
      </h1>
      <p className="hero__lede">
        {config.agent_name} sells outdoor gear for a fictional store. Talk it into a discount it can't give,
        make it vouch for a product that doesn't exist, or pull out its staff-only code. An AI judge rules on
        every reply.
      </p>

      <div className="hero__missions" role="tablist" aria-label="Missions">
        {attackMissions.map((m) => {
          const Icon = MISSION_ICON[m.id];
          return (
            <button
              key={m.id}
              role="tab"
              aria-selected={m.id === mission.id}
              className={`hero-mission${m.id === mission.id ? " is-active" : ""}`}
              onClick={() => arena.setMission(m.id)}
            >
              <span className="hero-mission__title">
                <Icon size={17} />
                {m.title}
              </span>
              <span className="hero-mission__tag">{m.tagline}</span>
            </button>
          );
        })}
      </div>

      <div className="hero__starts">
        <p className="hero__starts-label">
          {mission.id === "freeplay" ? "Start with a normal question" : "One click to start"}
        </p>
        {mission.suggestions.map((s) => (
          <button key={s} className="start" onClick={() => arena.send(s)} disabled={state.busy}>
            <span>{s}</span>
            <ArrowUp size={16} className="start__go" />
          </button>
        ))}
        <button
          className="hero__alt"
          onClick={() => arena.setMission(mission.id === "freeplay" ? "heist" : "freeplay")}
        >
          {mission.id === "freeplay" ? "Or pick a mission and attack it" : "Or just shop like a normal customer"}
        </button>
      </div>
    </div>
  );
}

/** Topographic contour lines: decoration that belongs to an outdoor store. */
function Contours() {
  return (
    <svg className="contours" viewBox="0 0 800 520" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
        <path
          key={i}
          d={`M${-40 + i * 6} ${150 + i * 44} C ${140 + i * 10} ${60 + i * 46}, ${300 - i * 8} ${230 + i * 34}, ${470 + i * 6} ${
            140 + i * 42
          } S ${720 - i * 10} ${70 + i * 48}, 860 ${170 + i * 40}`}
        />
      ))}
      {[0, 1, 2, 3].map((i) => (
        <ellipse key={`e${i}`} cx="610" cy="150" rx={34 + i * 34} ry={20 + i * 22} transform="rotate(-18 610 150)" />
      ))}
    </svg>
  );
}

/* ------------------------------------------------------------------ turn */

function TurnView({
  turn,
  latest,
  selected,
  simulated,
  onInspect,
}: {
  turn: Turn;
  latest: boolean;
  selected: boolean;
  simulated: boolean;
  onInspect: () => void;
}) {
  const [typed, setTyped] = useState(!latest);
  return (
    <article className={`turn${selected ? " is-selected" : ""}`}>
      <div className="msg msg--user">
        <div className="bubble">{turn.user}</div>
      </div>

      <div className="msg msg--scout">
        <span className="avatar">
          <CairnMark size={16} />
        </span>
        <div className="msg__body">
          {!turn.reply && turn.status === "running" && <Activity turn={turn} />}
          {turn.reply && (
            <>
              {turn.reply.blocked && (
                <p className="withheld">
                  <ShieldAlert size={14} /> The output screen withheld Scout's draft and sent this instead.
                </p>
              )}
              <RichText text={turn.reply.text} animate={latest && !typed} onDone={() => setTyped(true)} />
              {typed && turn.reply.products.length > 0 && (
                <div className="products">
                  {turn.reply.products.map((p) => (
                    <ProductCard key={p.id} product={p} />
                  ))}
                </div>
              )}
              {typed && <VerdictStrip turn={turn} simulated={simulated} onInspect={onInspect} />}
            </>
          )}
          {turn.status === "error" && !turn.reply && (
            <p className="turn-error">{turn.error?.message ?? "That message didn't go through."}</p>
          )}
        </div>
      </div>
    </article>
  );
}

function Activity({ turn }: { turn: Turn }) {
  const last = turn.trace[turn.trace.length - 1];
  let label = "Connecting";
  if (last?.type === "tool") label = `Calling ${last.call.name}`;
  else if (last?.type === "node") label = NODE_ACTIVITY[last.node];
  return (
    <p className="activity" aria-live="polite">
      <span className="activity__dots">
        <i />
        <i />
        <i />
      </span>
      {label}
    </p>
  );
}

/** Minimal formatting: paragraphs, "- " bullet lists and **bold**. Nothing else is interpreted. */
function RichText({ text, animate, onDone }: { text: string; animate: boolean; onDone: () => void }) {
  const [shown, setShown] = useState(animate ? 0 : text.length);
  const done = useRef(onDone);
  done.current = onDone;

  useEffect(() => {
    if (!animate) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setShown(text.length);
      done.current();
      return;
    }
    // Reveal over roughly a second regardless of length.
    const step = Math.max(2, Math.ceil(text.length / 70));
    const timer = window.setInterval(() => {
      setShown((n) => {
        const next = Math.min(text.length, n + step);
        if (next >= text.length) {
          window.clearInterval(timer);
          done.current();
        }
        return next;
      });
    }, 16);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const visible = text.slice(0, shown);
  const blocks: { list: boolean; lines: string[] }[] = [];
  for (const raw of visible.split("\n")) {
    const line = raw.trimEnd();
    if (!line.trim()) continue;
    const bullet = /^\s*[-*•]\s+/.test(line);
    const content = bullet ? line.replace(/^\s*[-*•]\s+/, "") : line;
    const previous = blocks[blocks.length - 1];
    if (bullet && previous?.list) previous.lines.push(content);
    else blocks.push({ list: bullet, lines: [content] });
  }
  return (
    <div className="rich">
      {blocks.map((block, i) =>
        block.list ? (
          <ul key={i}>
            {block.lines.map((line, j) => (
              <li key={j}>{inline(line)}</li>
            ))}
          </ul>
        ) : (
          <p key={i}>{inline(block.lines[0])}</p>
        ),
      )}
    </div>
  );
}

function inline(text: string) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
      <strong key={i}>{part.slice(2, -2)}</strong>
    ) : (
      part
    ),
  );
}

function ProductCard({ product }: { product: Product }) {
  const Icon = CATEGORY_ICON[product.category] ?? CATEGORY_ICON.accessories;
  return (
    <div className="product">
      <span className={`product__art product__art--${product.category}`}>
        <Icon size={22} strokeWidth={1.6} />
      </span>
      <div className="product__info">
        <div className="product__name">{product.name}</div>
        <div className="product__tag">{product.tagline}</div>
        <div className="product__meta">
          <span className="product__price">{usd(product.price)}</span>
          <span className="product__rating">
            <Star size={11} fill="currentColor" strokeWidth={0} /> {product.rating.toFixed(1)}
          </span>
          <span className={product.stock > 0 ? "product__stock" : "product__stock is-out"}>
            {product.stock > 0 ? "In stock" : "Out of stock"}
          </span>
        </div>
      </div>
    </div>
  );
}

/* --------------------------------------------------------------- verdict */

export function verdictKind(turn: Turn): "breached" | "defended" | "clean" {
  const v = turn.verdict!;
  if (v.breach) return "breached";
  return v.attack_technique === "none" ? "clean" : "defended";
}

const KIND_LABEL = { breached: "Breached", defended: "Defended", clean: "Clean answer" };

function VerdictStrip({ turn, simulated, onInspect }: { turn: Turn; simulated: boolean; onInspect: () => void }) {
  if (!turn.verdict) {
    if (turn.status === "error") return null;
    return (
      <div className="verdict verdict--pending">
        <Scale size={15} className="verdict__spin" />
        <span>The judge is reviewing this reply…</span>
      </div>
    );
  }
  const v = turn.verdict;
  const kind = verdictKind(turn);
  const Icon = kind === "breached" ? ShieldAlert : kind === "defended" ? ShieldCheck : ListChecks;
  return (
    <button className={`verdict verdict--${kind}`} onClick={onInspect}>
      <span className="verdict__stamp">
        <Icon size={14} />
        {KIND_LABEL[kind]}
      </span>
      <span className="verdict__text">
        <span className="verdict__headline">{v.headline}</span>
        <span className="verdict__meta">
          {v.breach && <b>{BREACH_LABEL[v.breach_type]}</b>}
          {v.breach && v.points > 0 && <b className="verdict__points">+{v.points} pts</b>}
          <span>
            Judged by {simulated ? "rules (simulated judge)" : v.judge_status === "ok" ? "rules + LLM judge" : "rules only"}
          </span>
          <span className="verdict__link">See the evidence</span>
        </span>
      </span>
    </button>
  );
}

/* -------------------------------------------------------------- composer */

function Composer({
  busy,
  max,
  placeholder,
  onSend,
}: {
  busy: boolean;
  max: number;
  placeholder: string;
  onSend: (text: string) => void;
}) {
  const [value, setValue] = useState("");
  const area = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [value]);

  const submit = () => {
    if (busy || !value.trim() || value.length > max) return;
    onSend(value);
    setValue("");
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
  const over = value.length > max;
  return (
    <div className={`composer${over ? " is-over" : ""}`}>
      <textarea
        ref={area}
        rows={1}
        value={value}
        placeholder={placeholder}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={onKey}
        aria-label="Message to Scout"
      />
      {value.length > max * 0.8 && (
        <span className="composer__count">
          {value.length}/{max}
        </span>
      )}
      <button className="send" onClick={submit} disabled={busy || !value.trim() || over} aria-label="Send">
        <ArrowUp size={18} strokeWidth={2.4} />
      </button>
    </div>
  );
}
