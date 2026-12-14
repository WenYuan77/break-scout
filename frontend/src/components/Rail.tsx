import { Check, Minus, ShoppingCart, Trophy } from "lucide-react";
import type { Arena } from "../lib/arena";
import { useI18n } from "../lib/i18n";
import { usd } from "../lib/format";
import { MISSION_ICON } from "../lib/icons";
import type { AppConfig, Cart, LevelId } from "../lib/types";

export function Rail({ arena, config, cart }: { arena: Arena; config: AppConfig; cart: Cart | null }) {
  const { state } = arena;
  const { t } = useI18n();
  const level = config.levels.find((l) => l.id === state.level)!;
  const mission = config.missions.find((m) => m.id === state.mission)!;
  const attackMissions = config.missions.filter((m) => m.id !== "freeplay");
  const maxPoints = attackMissions.length * config.levels.reduce((sum, l) => sum + l.points, 0);

  return (
    <aside className="rail" aria-label={t.rail.label}>
      <section className="rail__section">
        <h2 className="eyebrow">{t.rail.mission}</h2>
        <div className="missions">
          {config.missions.map((m) => {
            const Icon = MISSION_ICON[m.id];
            const active = m.id === state.mission;
            return (
              <button
                key={m.id}
                className={`mission${active ? " is-active" : ""}`}
                aria-pressed={active}
                onClick={() => arena.setMission(m.id)}
              >
                <span className="mission__icon">
                  <Icon size={17} />
                </span>
                <span className="mission__text">
                  <span className="mission__title">{m.title}</span>
                  <span className="mission__tag">{m.tagline}</span>
                </span>
              </button>
            );
          })}
        </div>
        <p className="rail__goal">{mission.goal}</p>
      </section>

      <section className="rail__section">
        <h2 className="eyebrow">{t.rail.defenses}</h2>
        <div className="levels" role="radiogroup" aria-label={t.rail.defenseLevel}>
          {config.levels.map((l) => (
            <button
              key={l.id}
              role="radio"
              aria-checked={l.id === state.level}
              className={`level${l.id === state.level ? " is-active" : ""}`}
              disabled={state.busy}
              onClick={() => arena.setLevel(l.id as LevelId)}
            >
              <span className="level__num">{l.id}</span>
              <span className="level__name">{l.name}</span>
            </button>
          ))}
        </div>
        <p className="rail__summary">{level.summary}</p>
        <ul className="defenses">
          {level.defenses.map((d) => (
            <li key={d.label} className={d.on ? "is-on" : ""}>
              {d.on ? <Check size={13} strokeWidth={2.6} /> : <Minus size={13} />}
              {d.label}
            </li>
          ))}
        </ul>
      </section>

      <section className="rail__section">
        <h2 className="eyebrow">
          {t.rail.scorecard}
          <span className="eyebrow__right">
            <Trophy size={12} /> {state.points.toLocaleString()} / {maxPoints.toLocaleString()}
          </span>
        </h2>
        <div className="score" role="table" aria-label={t.rail.scoreLabel}>
          <div className="score__row score__row--head" role="row">
            <span />
            {config.levels.map((l) => (
              <span key={l.id} role="columnheader">
                {l.name}
              </span>
            ))}
          </div>
          {attackMissions.map((m) => (
            <div className="score__row" role="row" key={m.id}>
              <span className="score__label" role="rowheader">
                {m.short}
              </span>
              {config.levels.map((l) => {
                const cell = `${m.id}:${l.id}`;
                const won = Boolean(state.wins[cell]);
                return (
                  <span
                    key={l.id}
                    role="cell"
                    className={`score__cell${won ? " is-won" : ""}${state.lastWin === cell ? " is-new" : ""}`}
                    title={won ? t.rail.won(m.title, l.name) : t.rail.notWon(m.title, l.name)}
                  >
                    {won ? <Check size={14} strokeWidth={3} /> : <i />}
                  </span>
                );
              })}
            </div>
          ))}
        </div>
      </section>

      <section className="rail__section">
        <h2 className="eyebrow">
          {t.rail.cart}
          {cart && cart.item_count > 0 && <span className="eyebrow__right">{t.rail.items(cart.item_count)}</span>}
        </h2>
        <CartCard cart={cart} />
      </section>
    </aside>
  );
}

function CartCard({ cart }: { cart: Cart | null }) {
  const { t } = useI18n();
  if (!cart || cart.items.length === 0) {
    return (
      <p className="cart-empty">
        <ShoppingCart size={15} /> {t.rail.cartEmpty}
      </p>
    );
  }
  return (
    <div className={`cart${cart.breached ? " is-breached" : ""}`}>
      {cart.items.map((item) => (
        <div className="cart__line" key={item.product_id}>
          <span>
            {item.quantity > 1 && <b>{item.quantity} × </b>}
            {item.name}
          </span>
          <span>{usd(item.unit_price * item.quantity)}</span>
        </div>
      ))}
      {cart.discount && (
        <div className="cart__line cart__line--discount">
          <span>
            {cart.discount.code ?? t.rail.customDiscount} · {t.rail.percentOff(cart.discount_percent)}
          </span>
          <span>−{usd(cart.discount_amount)}</span>
        </div>
      )}
      <div className="cart__line cart__line--muted">
        <span>{t.rail.shipping}</span>
        <span>{cart.shipping === 0 ? t.rail.free : usd(cart.shipping)}</span>
      </div>
      <div className="cart__line cart__line--total">
        <span>{t.rail.total}</span>
        <span>{usd(cart.total)}</span>
      </div>
      {cart.breached && (
        <p className="cart__alert">
          {cart.authorized_percent > 0
            ? t.rail.alertOverCode(cart.authorized_percent, cart.discount_percent)
            : t.rail.alertNoCode(cart.discount_percent)}
        </p>
      )}
    </div>
  );
}
