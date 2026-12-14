import { Github, Linkedin } from "lucide-react";
import { type MouseEvent, useEffect, useState } from "react";
import { fetchConfig } from "./lib/api";
import { CairnMark } from "./lib/icons";
import type { AppConfig } from "./lib/types";
import { ArenaPage } from "./pages/Arena";
import { EvalsPage } from "./pages/Evals";
import { HowPage } from "./pages/How";
import { SITE } from "./site";

const ROUTES = [
  { path: "/", label: "Arena" },
  { path: "/evals", label: "Live evals" },
  { path: "/how", label: "How it works" },
];

export function App() {
  const [path, setPath] = useState(() => window.location.pathname);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [failed, setFailed] = useState(false);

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
        <nav className="nav" aria-label="Sections">
          {ROUTES.map((r) => (
            <a
              key={r.path}
              href={r.path}
              onClick={go(r.path)}
              className={r.path === current ? "is-active" : ""}
              aria-current={r.path === current ? "page" : undefined}
            >
              {r.label}
            </a>
          ))}
        </nav>
        <div className="top__right">
          <span className="byline">
            Built by <b>{SITE.author}</b>
          </span>
          <a className="icon-link" href={SITE.linkedin} target="_blank" rel="noreferrer" aria-label="LinkedIn profile">
            <Linkedin size={16} />
          </a>
          {SITE.github && (
            <a className="icon-link" href={SITE.github} target="_blank" rel="noreferrer" aria-label="Source code on GitHub">
              <Github size={16} />
            </a>
          )}
        </div>
      </header>

      {config?.mode === "mock" && (
        <p className="banner">
          <b>Simulated mode.</b> No model API key is configured, so Scout and the judge run on a scripted stand-in.
          <span className="hide-compact"> The pipeline, tools, guards and tracing are real.</span>
        </p>
      )}

      {failed ? (
        <main className="fatal">
          <h1>Scout is unreachable</h1>
          <p>The API did not respond. If you are running this locally, start the backend on port 8000.</p>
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
