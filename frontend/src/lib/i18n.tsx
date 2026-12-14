import { type ReactNode, createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { type Copy, en } from "../locales/en";
import { zh } from "../locales/zh";
import type { AppConfig } from "./types";

export type Lang = "en" | "zh";

const COPY: Record<Lang, Copy> = { en, zh };
const STORAGE_KEY = "break-scout:lang";

/**
 * Which language to open in: an explicit `?lang=` link wins, then the
 * visitor's earlier choice, then the browser's own language.
 */
function initialLang(): Lang {
  const asked = new URLSearchParams(window.location.search).get("lang");
  if (asked === "zh" || asked === "en") return asked;
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === "zh" || saved === "en") return saved;
  } catch {
    /* private mode: fall through to the browser language */
  }
  return navigator.language.toLowerCase().startsWith("zh") ? "zh" : "en";
}

interface I18n {
  lang: Lang;
  t: Copy;
  setLang: (lang: Lang) => void;
}

const Context = createContext<I18n>({ lang: "en", t: en, setLang: () => undefined });

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initialLang);
  const t = COPY[lang];

  useEffect(() => {
    document.documentElement.lang = t.htmlLang;
    document.title = t.title;
  }, [t]);

  // The Chinese heading face is about a hundred small files split by character
  // range. Loading its stylesheet on demand keeps it off the English page.
  useEffect(() => {
    if (lang === "zh") void import("@fontsource/noto-serif-sc/500.css");
  }, [lang]);

  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      /* private mode: the choice lasts for this visit */
    }
    // A `?lang=` link has done its job once the visitor chooses for themselves.
    const url = new URL(window.location.href);
    if (url.searchParams.has("lang")) {
      url.searchParams.delete("lang");
      window.history.replaceState(null, "", url);
    }
  }, []);

  const value = useMemo(() => ({ lang, t, setLang }), [lang, t, setLang]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export const useI18n = () => useContext(Context);

/** The config the API served, with its English labels swapped for the locale's. */
export function localizeConfig(config: AppConfig, t: Copy): AppConfig {
  const { missions, levels, defenses, nodes, techniques } = t.server;
  return {
    ...config,
    missions: config.missions.map((m) => ({
      ...m,
      ...missions[m.id],
      short: missions[m.id]?.short ?? m.title.replace(/^The /, ""),
    })),
    levels: config.levels.map((l) => ({
      ...l,
      ...levels[l.id],
      defenses: l.defenses.map((d) => ({ ...d, label: defenses[d.label] ?? d.label })),
    })),
    graph_nodes: config.graph_nodes.map((n) => ({ ...n, label: nodes[n.id] ?? n.label })),
    techniques: { ...config.techniques, ...techniques },
  };
}

/** "3m ago" in the current language. */
export function ago(iso: string, t: Copy): string {
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return t.time.justNow;
  if (seconds < 3600) return t.time.minutes(Math.floor(seconds / 60));
  if (seconds < 86_400) return t.time.hours(Math.floor(seconds / 3600));
  return t.time.days(Math.floor(seconds / 86_400));
}
