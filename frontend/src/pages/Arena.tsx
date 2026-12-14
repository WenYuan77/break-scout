import { useEffect, useState } from "react";
import { Chat } from "../components/Chat";
import { Inspector } from "../components/Inspector";
import { Rail } from "../components/Rail";
import { useArena } from "../lib/arena";
import type { AppConfig } from "../lib/types";

export function ArenaPage({ config }: { config: AppConfig }) {
  const arena = useArena();
  const { state } = arena;
  // On narrow screens the side panels become drawers.
  const [drawer, setDrawer] = useState<"rail" | "inspector" | null>(null);
  const selected = state.turns.find((t) => t.key === state.selected) ?? null;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setDrawer(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <main className={`arena${drawer ? ` drawer-${drawer}` : ""}`}>
      <Rail arena={arena} config={config} cart={arena.cart} />
      <Chat
        arena={arena}
        config={config}
        onOpenRail={() => setDrawer("rail")}
        onOpenInspector={() => setDrawer("inspector")}
      />
      <Inspector turn={selected} config={config} level={state.level} onClose={() => setDrawer(null)} />
      <button className="scrim" aria-label="Close panel" onClick={() => setDrawer(null)} />
    </main>
  );
}
