import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { guest } from "./snapshot";
import { guestMessages, type GuestMessageKey } from "./messages/guest.en-AU";
import "./public.css";

const replay = {
  at: "2026-12-01T00:00:00Z",
  projects: 5,
  completed: 28,
  active: 4,
  days: [2, 4, 3, 5, 2, 6, 4, 3, 5, 4, 7, 3, 5, 6],
};

const lifecycle = [
  {
    title: "requestTitle",
    evidence: "requestSource",
    description: "requestDescription",
  },
  {
    title: "reviewTitle",
    evidence: "reviewEvidence",
    description: "reviewDescription",
  },
  {
    title: "deliveryTitle",
    evidence: "deliveryEvidence",
    description: "deliveryDescription",
  },
] as const;

const productNames: Readonly<Record<string, string>> = { uif: "UIF", linear: "Linear" };
const projects = [productNames.uif, "ANQR", "OffMenu", "CircularQuay", "CIX"];
const number = new Intl.NumberFormat("en-AU");
const date = new Intl.DateTimeFormat("en-AU", {
  dateStyle: "medium",
  timeZone: "Australia/Melbourne",
});

type Locale = "en-AU" | "en-XA" | "ar-XB";
type Theme = "system" | "light" | "dark";
type Snapshot = Awaited<ReturnType<typeof guest>>;

function initialLocale(): Locale {
  const value = new URLSearchParams(location.search).get("locale");
  return value === "en-XA" || value === "ar-XB" ? value : "en-AU";
}

function initialTheme(): Theme {
  try {
    const value = localStorage.getItem("uif-guest-theme");
    if (value === "light" || value === "dark") return value;
  } catch {
    // The theme can still be changed for this visit when storage is unavailable.
  }
  return "system";
}

function guestText(locale: Locale, key: GuestMessageKey, values?: Readonly<Record<string, string>>) {
  const pseudo = locale !== "en-AU";
  const message = guestMessages[key].replace(/\{([a-z]+)\}|[aeiou]/gi, (part, placeholder?: string) => {
    if (placeholder) return values?.[placeholder] ?? productNames[placeholder] ?? part;
    return pseudo ? part + part : part;
  });
  if (!pseudo) return message;
  return "［" + (locale === "ar-XB" ? "اختبار " : "") + message + "］";
}

function Public() {
  const [snapshot, setSnapshot] = useState<Snapshot>(null);
  const [theme, setTheme] = useState(initialTheme);
  const [locale, setLocale] = useState(initialLocale);
  const text = (key: GuestMessageKey, values?: Readonly<Record<string, string>>) =>
    guestText(locale, key, values);

  useEffect(() => {
    document.documentElement.dataset.publicTheme = theme;
    try {
      localStorage.setItem("uif-guest-theme", theme);
    } catch {
      // The selected theme still applies without storage.
    }
  }, [theme]);

  useEffect(() => {
    document.title = guestText(locale, "pageTitle");
    document.documentElement.lang = locale;
    document.documentElement.dir = locale === "ar-XB" ? "rtl" : "ltr";
  }, [locale]);

  function changeLocale(value: Locale) {
    const url = new URL(location.href);
    if (value === "en-AU") url.searchParams.delete("locale");
    else url.searchParams.set("locale", value);
    history.replaceState(history.state, "", url);
    setLocale(value);
  }

  useEffect(() => {
    let alive = true;
    let generation = 0;
    let expiryTimer: ReturnType<typeof setTimeout> | undefined;
    const fallback = () => setSnapshot(null);
    const refresh = async () => {
      const current = ++generation;
      const value = await guest().catch(() => null);
      if (!alive || current !== generation) return;
      if (expiryTimer) clearTimeout(expiryTimer);
      const now = Date.now();
      const expiry = value
        ? Math.min(value.expires * 1000, Date.parse(value.at) + 300000)
        : 0;
      if (!value || Date.parse(value.at) > now || expiry <= now) {
        fallback();
        return;
      }
      setSnapshot(value);
      expiryTimer = setTimeout(fallback, Math.max(0, expiry - Date.now()));
    };
    void refresh();
    const timer = setInterval(refresh, 30000);
    const visible = () => {
      if (document.visibilityState === "visible") {
        ++generation;
        if (expiryTimer) clearTimeout(expiryTimer);
        fallback();
        void refresh();
      }
    };
    document.addEventListener("visibilitychange", visible);
    return () => {
      alive = false;
      ++generation;
      clearInterval(timer);
      if (expiryTimer) clearTimeout(expiryTimer);
      document.removeEventListener("visibilitychange", visible);
    };
  }, []);

  const data = snapshot ?? replay;
  const replayed = snapshot === null;
  const max = Math.max(1, ...data.days);
  const stats = [
    [data.projects, "projects"],
    [data.completed, "completed"],
    [data.active, "active"],
  ] as const;

  return (
    <div className="public-page" id="top">
      <a href="#main" className="guest-skip">{text("skipToContent")}</a>
      <header className="public-nav guest-container">
        <a className="guest-brand" href="#top">
          <span className="guest-mark" dir="ltr">
            U<span>I</span>F
          </span>
          <span className="guest-wordmark">{text("operations")}</span>
        </a>
        <nav aria-label={text("pageNavigation")}>
          <a href="#story">{text("deliveryLifecycle")}</a>
          <a href="#portfolio">{text("portfolioActivity")}</a>
        </nav>
        <div className="guest-preferences">
          <label>
            {text("theme")}
            <select value={theme} onChange={(event) => setTheme(event.target.value as Theme)}>
              <option value="system">{text("systemTheme")}</option>
              <option value="light">{text("lightTheme")}</option>
              <option value="dark">{text("darkTheme")}</option>
            </select>
          </label>
          <label>
            {text("language")}
            <select value={locale} onChange={(event) => changeLocale(event.target.value as Locale)}>
              <option value="en-AU" lang="en-AU">{guestMessages.englishAU}</option>
              <option value="en-XA">{guestMessages.pseudoLTR}</option>
              <option value="ar-XB">{guestMessages.pseudoRTL}</option>
            </select>
          </label>
        </div>
      </header>

      <main id="main" tabIndex={-1}>
        <section className="guest-hero guest-container" aria-labelledby="guest-title">
          <div className="guest-intro">
            <h1 id="guest-title">{text("heroTitle")}</h1>
            <p>
              {text("heroDescription")}
            </p>
            <details className="guest-assist">
              <summary>{text("askUif")}</summary>
              <p>{text("assistantAccess")}</p>
            </details>
          </div>
          <section className="guest-lifecycle" id="story" aria-labelledby="lifecycle-title">
            <h2 id="lifecycle-title">{text("deliveryLifecycle")}</h2>
            <ol role="list">
              {lifecycle.map((stage, index) => (
                <li key={stage.title}>
                  <details name="guest-lifecycle" open={index === 0}>
                    <summary>
                      <span className="guest-step" aria-hidden="true">{index + 1}</span>
                      <span>
                        <strong>{text(stage.title)}</strong>
                        <small>{text(stage.evidence)}</small>
                      </span>
                    </summary>
                    <p>{text(stage.description)}</p>
                  </details>
                </li>
              ))}
            </ol>
          </section>
        </section>

        <section className="public-pulse" id="portfolio" aria-labelledby="pulse-title">
          <div className="guest-container">
            <div className="pulse-head">
              <div>
                <h2 id="pulse-title">{text("portfolioActivity")}</h2>
                <p role="status">
                  {text(replayed ? "replayStatus" : "snapshotStatus")}
                </p>
              </div>
              <span className="pulse-tag" data-replay={replayed} dir="ltr">
                {replayed ? "REPLAY" : "SNAPSHOT"}
              </span>
            </div>
            <div className="pulse-stats">
              {stats.map(([value, label]) => (
                <div key={label}>
                  <strong><bdi>{number.format(value)}</bdi></strong>
                  <span>{text(label)}</span>
                </div>
              ))}
            </div>
            <figure className="guest-activity">
              <figcaption>
                <h3>{text("dailyActivity")}</h3>
                <span>
                  <time dateTime={data.at}><bdi>{date.format(new Date(data.at))}</bdi></time>
                  {" · "}{text("melbourne")}
                </span>
              </figcaption>
              <div
                className="bar-chart"
                role="img"
                aria-label={text(replayed ? "replayChart" : "snapshotChart", {
                  values: data.days.map((value) => number.format(value)).join(", "),
                })}
              >
                {data.days.map((value, i) => (
                  <div key={i} style={{ height: `${(value / max) * 100}%` }} />
                ))}
              </div>
            </figure>
            <details className="guest-values">
              <summary>{text("dailyActivityValues")}</summary>
              <table>
                <caption>{text(replayed ? "replayTable" : "snapshotTable")}</caption>
                <thead>
                  <tr><th scope="col">{text("day")}</th><th scope="col">{text("events")}</th></tr>
                </thead>
                <tbody>
                  {data.days.map((value, index) => (
                    <tr key={index}>
                      <th scope="row"><bdi>{number.format(index + 1)}</bdi></th>
                      <td><bdi>{number.format(value)}</bdi></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </div>
        </section>

        <section className="guest-evidence guest-container" aria-labelledby="guest-evidence-title">
          <div>
            <h2 id="guest-evidence-title">{text("evidenceTitle")}</h2>
            <p>
              {text("evidenceDescription")}
            </p>
            <h3>{text("illustrativeConversation")}</h3>
            <dl className="guest-dialogue">
              <div>
                <dt>{text("operator")}</dt>
                <dd>{text("exampleQuestion")}</dd>
              </div>
              <div>
                <dt>{productNames.uif}</dt>
                <dd>{text("exampleAnswer")}</dd>
              </div>
            </dl>
          </div>
          <div>
            <h3>{text("projectsInScope")}</h3>
            <ul className="guest-projects" role="list">
              {projects.map((project) => <li key={project}><bdi>{project}</bdi></li>)}
            </ul>
            <p>{text("projectBoundaries")}</p>
          </div>
        </section>
      </main>
      <footer className="public-footer">
        <div className="guest-container">
          <span>{text("siteName")}</span>
          <a href="#top">{text("backToTop")}</a>
        </div>
      </footer>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<Public />);
