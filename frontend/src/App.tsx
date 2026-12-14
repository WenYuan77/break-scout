import { Github, Languages, Linkedin } from "lucide-react";
import { type MouseEvent, useEffect, useMemo, useState } from "react";
import { fetchConfig } from "./lib/api";
import { localizeConfig, useI18n } from "./lib/i18n";
import { CairnMark } from "./lib/icons";
import type { AppConfig } from "./lib/types";
import { ArenaPage } from "./pages/Arena";
import { EvalsPage } from "./pages/Evals";
import { HowPage } from "./pages/How";
import { SITE } from "./site";

const ROUTES = [
  { path: "/", key: "arena" },
  { path: "/evals", key: "evals" },
  { path: "/how", key: "how" },
] as const;

export function App() {
  const [path, setPath] = useState(() => window.location.pathname);
  const [served, setConfig] = useState<AppConfig | null>(null);
  const [failed, setFailed] = useState(false);
  const { lang, t, setLang } = useI18n();
  const config = useMemo(() => served && localizeConfig(served, t), [served, t]);

  useEffect(() => {
    fetchConfig().then(setConfig, () => setFailed(true));
    const onPop = () => setPath(window.location.pathname);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const go = (to: string) => (event: MouseEvent) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    if (to !== path) {
      window.history.pushState(null, "", to);
      setPath(to);
      window.scrollTo(0, 0);
    }
  };
  const current = ROUTES.some((r) => r.path === path) ? path : "/";

  return (
    <div className={`app app--${current === "/" ? "arena" : "page"}`}>
      <header className="top">
        <a className="brand" href="/" onClick={go("/")}>
          <span className="brand__mark">
            <CairnMark size={18} />
          </span>
          <span className="brand__name">Break Scout</span>
        </a>
        <nav className="nav" aria-label={t.nav.label}>
          {ROUTES.map((r) => (
            <a
              key={r.path}
              href={r.path}
              onClick={go(r.path)}
              className={r.path === current ? "is-active" : ""}
              aria-current={r.path === current ? "page" : undefined}
            >
              {t.nav[r.key]}
            </a>
          ))}
        </nav>
        <div className="top__right">
          <span className="byline">
            {t.top.builtBy} <b>{SITE.author}</b>
          </span>
          <button
            className="lang-switch"
            onClick={() => setLang(lang === "zh" ? "en" : "zh")}
            aria-label={t.switchLabel}
            title={t.switchLabel}
            lang={lang === "zh" ? "en" : "zh-CN"}
          >
            <Languages size={14} />
            {t.switchTo}
          </button>
          <a className="icon-link" href={SITE.linkedin} target="_blank" rel="noreferrer" aria-label={t.top.linkedin}>
            <Linkedin size={16} />
          </a>
          {SITE.github && (
            <a className="icon-link" href={SITE.github} target="_blank" rel="noreferrer" aria-label={t.top.github}>
              <Github size={16} />
            </a>
          )}
        </div>
      </header>

      {config?.mode === "mock" && (
        <p className="banner">
          <b>{t.banner.title}</b> {t.banner.body}
          <span className="hide-compact"> {t.banner.extra}</span>
        </p>
      )}

      {failed ? (
        <main className="fatal">
          <h1>{t.fatal.title}</h1>
          <p>{t.fatal.body}</p>
        </main>
      ) : !config ? (
        <main className="loading" aria-busy="true">
          <CairnMark size={34} />
        </main>
      ) : current === "/evals" ? (
        <EvalsPage config={config} />
      ) : current === "/how" ? (
        <HowPage config={config} go={go} />
      ) : (
        <ArenaPage config={config} />
      )}
    </div>
  );
}
