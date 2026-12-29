import {date, navigation, translate, rtl, pseudo, formatNumber} from "./locale";
import React, { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import Views from "./Views";
import "./style.css";

type Session = { actor: string; role: string; csrf: string };
type Datum = Record<string, any>;
const demo = new URLSearchParams(location.search).get("demo") === "1";
const demoData: Record<string, Datum> = {
  get_health_report: {state:"unknown", items:[{id:"example",component:"Intake",state:"unknown",reason:"Replay has no live checks",reference:"get_system_status"}]},
  get_system_status: {
    state: "Observing",
    release: "Demo release",
    active: 3,
    scans: 128,
    last_sync: "2026-12-29T02:45:00Z",
    observed_at: "2026-12-29T02:45:00Z",
    history: [],
  },
  list_projects: {
    items: [
      {
        name: "UIF",
        state: "Active",
        enrolled: true,
        repository: "maldous/uif",
      },
      { name: "ANQR", state: "Observing", enrolled: false },
      { name: "OffMenu", state: "Held", enrolled: false },
      { name: "CircularQuay", state: "Observing", enrolled: false },
      { name: "CIX", state: "Observing", enrolled: false },
    ],
  },
  list_operations: {
    items: [
      {
        operation: "Demonstration operation",
        issue: "Example request",
        stage: "Review",
        attempt: 1,
      },
      {
        operation: "Demonstration operation",
        issue: "Example request",
        stage: "Validation",
        attempt: 1,
      },
      {
        operation: "Demonstration operation",
        issue: "Example request",
        stage: "Held",
        attempt: 2,
      },
      {
        operation: "Demonstration completed operation",
        issue: "Example completed request",
        stage: "done",
        attempt: 1,
      },
    ],
  },
  get_history: {
    state: "observing",
    trends: [
      { day: "2026-12-27", level: "info", total: 12 },
      { day: "2026-12-28", level: "info", total: 18 },
      { day: "2026-12-28", level: "error", total: 2 },
      { day: "2026-12-29", level: "info", total: 15 },
    ],
    incidents: [{ stage: "validation", outcome: "error", total: 2 }],
  },
  get_provider_capacity: {
    items: [
      { name: "Example provider", state: "Available", model: "Demonstration" },
    ],
  },
};
const show = (v: unknown) =>
  v === null || v === undefined || v === "" ? "—" : typeof v === "number" ? formatNumber.format(v) : String(v);
function Brand() {
  return (
    <a className="brand" href="#overview">
      <span className="brand-mark" aria-hidden="true">
        U<span>I</span>F
      </span>
      <span className="brand-word">
        OPERATIONS
        <br />
        <small>Autonomous delivery</small>
      </span>
    </a>
  );
}
function Theme() {
  const [theme, setTheme] = useState(
    () => localStorage.getItem("uif-theme") || "system",
  );
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("uif-theme", theme);
  }, [theme]);
  return (
    <label className="theme-control">
      Theme{" "}
      <select
        value={theme}
        onChange={(e) => setTheme(e.target.value)}
        aria-label="Colour theme"
      >
        <option value="system">System</option>
        <option value="light">Light</option>
        <option value="dark">Dark</option>
      </select>
    </label>
  );
}
function Login({ onSession }: { onSession: (s: Session) => void }) {
  const [secret, setSecret] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const res = await fetch("/api/v1/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ secret }),
      });
      if (!res.ok)
        throw new Error(
          "Sign in failed. Check your credentials and try again.",
        );
      onSession(await res.json());
      setSecret("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to sign in.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-layout">
      <div className="login-intro">
        <Brand />
        <div>
          <p className="login-caption">A clear view of work in motion.</p>
          <h1>
            Good work
            <br />
            <em>needs a clear</em>
            <br />
            line of sight.
          </h1>
          <p>
            UIF Operations brings the evidence, activity and decisions behind
            delivery into one place.
          </p>
        </div>
        <p className="fine">UIF / OPERATIONS CONSOLE</p>
      </div>
      <main className="login-form">
        <Theme />
        <form onSubmit={submit}>
          <span className="overline">PRIVATE WORKSPACE</span>
          <h2>Welcome back.</h2>
          <p>Sign in to see the operations workbench.</p>
          <label htmlFor="secret">Access secret</label>
          <input
            id="secret"
            type="password"
            autoComplete="current-password"
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
            required
            autoFocus
          />
          <button className="primary" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"} <span aria-hidden="true">→</span>
          </button>
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
        </form>
        <p className="fine">Access is limited to authorised operators.</p>
      </main>
    </div>
  );
}
function Direction() {
  const [direction, setDirection] = useState(
    () => rtl ? "rtl" : (localStorage.getItem("uif-direction") || "ltr"),
  );
  useEffect(() => {
    document.documentElement.dir = direction;
    if (!pseudo) localStorage.setItem("uif-direction", direction);
  }, [direction]);
  return (
    <label className="theme-control">
      Direction{" "}
      <select value={direction} onChange={(e) => setDirection(e.target.value)}>
        <option value="ltr">Left to right</option>
        <option value="rtl">Right to left</option>
      </select>
    </label>
  );
}
function Zone() {
  const [zone, setZone] = useState(
    () => localStorage.getItem("uif-zone") || "Australia/Melbourne",
  );
  return (
    <label className="theme-control">
      Time zone{" "}
      <select
        value={zone}
        onChange={(e) => {
          localStorage.setItem("uif-zone", e.target.value);
          setZone(e.target.value);
          window.dispatchEvent(new Event("uif-zone"));
        }}
      >
        <option value="local">Local</option>
        <option value="Australia/Melbourne">Melbourne</option>
        <option value="UTC">UTC</option>
      </select>
    </label>
  );
}
function Status({ value }: { value: unknown }) {
  return (
    <span className="status">
      <i aria-hidden="true" />
      {show(value)}
    </span>
  );
}
function Overview({
  call,
  portfolio = false,
  wallboard = false,
}: {
  call: (name: string, args?: Record<string, unknown>) => Promise<any>;
  portfolio?: boolean;
  wallboard?: boolean;
}) {
  const [status, setStatus] = useState<Datum | null>(null),
    [projects, setProjects] = useState<Datum[]>([]),
    [operations, setOperations] = useState<Datum[]>([]),
    [providers, setProviders] = useState<Datum[]>([]),
    [history, setHistory] = useState<Datum | null>(null),
    [projectState, setProjectState] = useState("unknown"),
    [error, setError] = useState("");
  const [rotation, setRotation] = useState(true),
    [density, setDensity] = useState("comfortable"),
    [slide, setSlide] = useState(0),
    [, setZoneRevision] = useState(0);
  useEffect(() => {
    const update = () => setZoneRevision((x) => x + 1);
    window.addEventListener("uif-zone", update);
    return () => window.removeEventListener("uif-zone", update);
  }, []);
  useEffect(() => {
    if (!wallboard || !rotation) return;
    const timer = setInterval(() => setSlide((x) => (x + 1) % 2), 15000);
    return () => clearInterval(timer);
  }, [wallboard, rotation]);
  const [loading, setLoading] = useState(true);
  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    const results = await Promise.allSettled([
      call("get_system_status"),
      call("list_projects"),
      call("list_operations"),
      call("get_provider_capacity"),
      call("get_history"),
    ]);
    if (results[0].status === "fulfilled") setStatus(results[0].value);
    else setStatus(null);
    if (results[1].status === "fulfilled") {
      setProjects(results[1].value.items || []);
      setProjectState(results[1].value.state || "available");
    } else {
      setProjects([]);
      setProjectState("unavailable");
    }
    if (results[2].status === "fulfilled")
      setOperations(results[2].value.items || []);
    else setOperations([]);
    if (results[3].status === "fulfilled")
      setProviders(results[3].value.items || []);
    else setProviders([]);
    if (results[4].status === "fulfilled") setHistory(results[4].value);
    else setHistory(null);
    if (results.some((x) => x.status === "rejected"))
      setError(
        "Some observations are unavailable. Try refreshing or check the source connection.",
      );
    setLoading(false);
  }, [call]);
  useEffect(() => {
    void refresh();
    if (!wallboard) return;
    const timer = setInterval(() => void refresh(), 30000);
    return () => clearInterval(timer);
  }, [refresh, wallboard]);
  const activeOperations = operations.filter(
    (o) =>
      !["done", "excluded", "canceled"].includes(
        String(o.stage || "").toLowerCase(),
      ),
  );
  const completedOperations = operations.filter(
    (o) => String(o.stage || "").toLowerCase() === "done",
  );
  const trends: Datum[] = Array.isArray(history?.trends) ? history.trends : [];
  const incidents: Datum[] = Array.isArray(history?.incidents)
    ? history.incidents
    : [];
  return (
    <>
      <header className="page-title">
        <div>
          <p className="context">
            {wallboard
              ? "SHARED VIEW"
              : "OPERATIONS / " + (portfolio ? "PORTFOLIO" : "OVERVIEW")}
          </p>
          <h1>
            {wallboard
              ? "Work in motion."
              : portfolio
                ? "The portfolio."
                : "Operations overview."}
          </h1>
          <p>
            {wallboard
              ? "A read-only view of the latest observed activity."
              : portfolio
                ? "A common view across the projects in scope."
                : "Current coordinator, project and operation observations."}
          </p>
        </div>
        <button className="quiet-button" onClick={refresh} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh observations"}{" "}
          <span aria-hidden="true">↻</span>
        </button>
      </header>
      {error && (
        <p className="notice" role="alert">
          {error}
        </p>
      )}
      {wallboard && (
        <details className="wall-settings">
          <summary>Wallboard controls</summary>
          <div className="wall-controls">
            <button
              className="quiet-button"
              onClick={() => setRotation(!rotation)}
            >
              {rotation ? "Pause rotation" : "Resume rotation"}
            </button>
            <button
              className="quiet-button"
              onClick={() => setSlide((slide + 1) % 2)}
            >
              Next panel
            </button>
            <label>
              Density{" "}
              <select
                value={density}
                onChange={(e) => setDensity(e.target.value)}
              >
                <option value="comfortable">Comfortable</option>
                <option value="compact">Compact</option>
              </select>
            </label>
            <button
              className="quiet-button"
              onClick={() => {
                if (document.fullscreenElement) void document.exitFullscreen();
                else void document.documentElement.requestFullscreen();
              }}
            >
              Toggle fullscreen
            </button>
            <span aria-live="polite">
              {slide === 0
                ? "Portfolio and operations"
                : "Providers and interventions"}
            </span>
          </div>
        </details>
      )}
      <div className="observation">
        <span>
          <i />{" "}
          {loading
            ? "Updating observations"
            : status
              ? "Latest observation"
              : "Observation unavailable"}
        </span>
        <span>
          <bdi dir="ltr">{date(status?.observed_at)}</bdi>
        </span>
        <span>
          Times: {localStorage.getItem("uif-zone") || "Australia/Melbourne"}
        </span>
      </div>
      <div className="stat-strip">
        <div>
          <a href="#activity">Coordinator</a>
          <strong>{show(status?.state)}</strong>
          <small>Observed state</small>
        </div>
        <div>
          <a href="#activity">Active operations</a>
          <strong>{show(status?.active)}</strong>
          <small>At last observation</small>
        </div>
        <div>
          <a href="#portfolio">Projects</a>
          <strong>
            {loading || projectState === "unavailable" ? "—" : projects.length}
          </strong>
          <small>
            {projectState === "unavailable"
              ? "Source unavailable"
              : "Returned by source"}
          </small>
        </div>
        <div>
          <a href="#history">Last sync</a>
          <strong className="stat-time">
            <bdi dir="ltr">{date(status?.last_sync)}</bdi>
          </strong>
          <small>Source time</small>
        </div>
      </div>
      {wallboard && slide === 1 ? (
        <div className="overview-grid">
          <section className="section-block">
            <div className="section-head">
              <div>
                <h2>Provider capacity</h2>
                <p>Latest returned observations</p>
              </div>
              <a href="#providers">Inspect providers ↗</a>
            </div>
            {providers.length ? (
              providers.map((p, i) => (
                <div className="activity-row" key={i}>
                  <span className="activity-index">{i + 1}</span>
                  <strong>{show(p.name)}</strong>
                  <Status value={p.state} />
                </div>
              ))
            ) : (
              <p className="empty">No provider observations available.</p>
            )}
          </section>
          <section className="section-block">
            <div className="section-head">
              <div>
                <h2>Interventions</h2>
                <p>Operations requiring attention, as returned by the source</p>
              </div>
              <a href="#activity">Inspect activity ↗</a>
            </div>
            {operations
              .filter((o) =>
                /hold|error|fail|block/i.test(
                  String(o.stage || "") + " " + String(o.error || ""),
                ),
              )
              .map((o, i) => (
                <div className="activity-row" key={i}>
                  <span className="activity-index">{i + 1}</span>
                  <strong>{show(o.issue)}</strong>
                  <Status value={o.stage} />
                </div>
              ))}
            <p className="empty">
              Review activity for full details and unobserved states.
            </p>
          </section>
        </div>
      ) : (
        <div
          className={
            "overview-grid " + (density === "compact" ? "compact" : "")
          }
        >
          <section className="section-block">
            <div className="section-head">
              <div>
                <h2>
                  {portfolio ? "Project inventory" : "Across the portfolio"}
                </h2>
                <p>
                  {portfolio
                    ? "Enrollment is shown separately from portfolio membership."
                    : "Project observations and enrollment"}
                </p>
              </div>
              {!portfolio && (
                <a href="#portfolio">
                  View portfolio <span aria-hidden="true">↗</span>
                </a>
              )}
            </div>
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Scrollable operational evidence">
              <table className="project-table">
                <thead>
                  <tr>
                    <th>Project</th>
                    <th>Source</th>
                    <th>Enrollment</th>
                    <th>State</th>
                  </tr>
                </thead>
                <tbody>
                  {projects.map((p, i) => (
                    <tr key={String(p.id || p.name || i)}>
                      <th scope="row">
                        <span className="project-dot" />
                        <span>{show(p.name)}</span>
                        <span className="narrow-source">{show(p.repository)}</span>
                      </th>
                      <td>{show(p.repository)}</td>
                      <td>
                        {p.enrolled === true
                          ? "Enrolled"
                          : p.enrolled === false
                            ? "Portfolio only"
                            : "Unknown"}
                      </td>
                      <td>
                        <Status value={p.state} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {projectState === "unavailable" && (
                <p className="notice">
                  Project inventory is unavailable; displayed projects may be
                  incomplete.
                </p>
              )}
              {!projects.length && (
                <p className="empty">
                  {loading
                    ? "Loading projects…"
                    : "No project observations available."}
                </p>
              )}
            </div>
          </section>
          {portfolio ? (
            <section className="section-block">
              <div className="section-head">
                <div>
                  <h2>Understanding enrollment</h2>
                  <p>
                    Project inventory and coordinator enrollment are separate
                    observations.
                  </p>
                </div>
              </div>
              <p>
                Enrolled identifies the coordinator's configured project.
                Portfolio only identifies a listed project without confirmed
                enrollment in this coordinator. Unknown means the source did not
                provide an enrollment state.
              </p>
              <a href="#integrations">Inspect source availability ↗</a>
            </section>
          ) : (
            <section className="section-block activity-block">
              <div className="section-head">
                <div>
                  <h2>In progress</h2>
                  <p>Operations returned by the coordinator</p>
                </div>
                <a href="#activity">
                  All activity <span aria-hidden="true">↗</span>
                </a>
              </div>
              {activeOperations.length ? (
                activeOperations.map((o, i) => (
                  <div className="activity-row" key={String(o.operation) + i}>
                    <span className="activity-index">
                      {String(i + 1).padStart(2, "0")}
                    </span>
                    <div>
                      <strong>{show(o.issue)}</strong>
                      <p>{show(o.operation)}</p>
                    </div>
                    <Status value={o.stage} />
                  </div>
                ))
              ) : (
                <p className="empty">
                  {loading
                    ? "Loading operations…"
                    : "No non-terminal operations returned."}
                </p>
              )}
            </section>
          )}
        </div>
      )}
      {!portfolio && (
        <section className="history-section" aria-labelledby="history-heading">
          <div className="section-head">
            <div>
              <h2 id="history-heading">Recent outcomes and event trends</h2>
              <p>
                Bounded observations; event counts are not a count of completed
                deliveries.
              </p>
            </div>
            <a href="#history">Inspect history ↗</a>
          </div>
          <div className="history-grid">
            <div>
              <h3>Last returned as done</h3>
              <p className="history-caption">
                Operation state only; inspect activity for destination evidence.
              </p>
              {completedOperations.length ? (
                <ul className="outcome-list">
                  {completedOperations.slice(0, 5).map((o, i) => (
                    <li key={String(o.operation) + i}>
                      <a href="#activity">{show(o.issue)}</a>
                      <span>{show(o.operation)}</span>
                      <strong>Done</strong>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="empty">
                  {loading
                    ? "Loading operations…"
                    : "No completed operations returned; completion times are not available here."}
                </p>
              )}
            </div>
            <div>
              <h3>Incident summary</h3>
              <p className="history-caption">
                History state: {show(history?.state)}
              </p>
              <p className="history-caption">
                Error events by stage and outcome, last seven UTC days.
              </p>
              {incidents.length ? (
                <div className="table-wrap" tabIndex={0} role="region" aria-label="Scrollable operational evidence">
                  <table>
                    <thead>
                      <tr>
                        <th>Stage</th>
                        <th>Outcome</th>
                        <th>Events</th>
                      </tr>
                    </thead>
                    <tbody>
                      {incidents.map((row, i) => (
                        <tr key={i}>
                          <td>{show(row.stage)}</td>
                          <td>{show(row.outcome)}</td>
                          <td>{show(row.total)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="empty">
                  {history
                    ? "No incident rows returned."
                    : "History observation unavailable."}
                </p>
              )}
            </div>
          </div>
          <div className="history-trends">
            <h3>Event throughput by day and level</h3>
            <p className="history-caption">
              Last 30 UTC days reported by history. Missing days are not assumed
              to be zero.
            </p>
            {trends.length ? (
              <div className="table-wrap" tabIndex={0} role="region" aria-label="Scrollable operational evidence">
                <table>
                  <caption className="sr-only">
                    History events by UTC day and level
                  </caption>
                  <thead>
                    <tr>
                      <th>UTC day</th>
                      <th>Level</th>
                      <th>Events</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trends.map((row, i) => (
                      <tr key={i}>
                        <td>
                          <bdi>{show(row.day)}</bdi>
                        </td>
                        <td>{show(row.level)}</td>
                        <td>{show(row.total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="empty">
                {history
                  ? "No trend rows returned."
                  : "History observation unavailable."}
              </p>
            )}
          </div>
        </section>
      )}
      <div className="bottom-note">
        <span>Follow the evidence for each operation.</span>
        <span>UIF / READ ONLY</span>
      </div>
    </>
  );
}
function App() {
  const [session, setSession] = useState<Session | null>(
      demo ? { actor: "Demonstration", role: "operator", csrf: "" } : null,
    ),
    [checking, setChecking] = useState(!demo),
    [page, setPage] = useState(location.hash.slice(1) || "overview"),
    [settingsOpen, setSettingsOpen] = useState(false);
  useEffect(() => {
    const h = () => setPage(location.hash.slice(1) || "overview");
    addEventListener("hashchange", h);
    return () => removeEventListener("hashchange", h);
  }, []);
  useEffect(() => {
    if (demo) return;
    fetch("/api/v1/session", { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then(setSession)
      .catch(() => setSession(null))
      .finally(() => setChecking(false));
  }, []);
  const call = useCallback(
    async (name: string, args: Record<string, unknown> = {}) => {
      if (demo) {
        if (demoData[name]) return structuredClone(demoData[name]);
        return { items: [] };
      }
      const r = await fetch("/api/v1/" + encodeURIComponent(name), {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": session?.csrf || "",
        },
        body: JSON.stringify(args),
      });
      if (r.status === 401) setSession(null);
      if (!r.ok) {
        let message = "Request failed (" + r.status + ").";
        try {
          const d = await r.json();
          if (typeof d.detail === "string") message = d.detail;
        } catch {}
        throw new Error(message);
      }
      return r.json();
    },
    [session],
  );
  async function logout() {
    if (!demo)
      await fetch("/api/v1/logout", {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": session?.csrf || "" },
      });
    sessionStorage.removeItem("uif-operations-investigations");
    setSession(null);
  }
  if (checking) return <main className="loading">Opening workspace…</main>;
  if (!session) return <Login onSession={setSession} />;
  const route=page.split("/")[0];
  const known = navigation.some(([id]) => id === route);
  return (
    <div className={page === "wallboard" ? "app-shell wall-display" : "app-shell"}>
      <a className="skip" href="#main" onClick={event => {
        event.preventDefault();
        document.getElementById("main")?.focus();
      }}>
        Skip to content
      </a>
      <aside className="sidebar">
        <Brand />
        <p className="side-label">WORKSPACE</p>
        <nav aria-label="Workspace">
          {navigation.map(([id, label]) => (
            <a
              key={id}
              href={"#" + id}
              className={route === id ? "selected" : ""}
              aria-current={route === id ? "page" : undefined}
            >
              <span dir="auto">{translate(label)}</span>
              {route === id && <span aria-hidden="true">↗</span>}
            </a>
          ))}
        </nav>
        <span className="nav-hint">Scroll for more sections →</span>
        <div className="sidebar-foot">
          <span className="live-dot" />{" "}
          {demo ? "DEMONSTRATION" : "PRIVATE WORKSPACE"}
          <small>UIF / OPERATIONS</small>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <span>
            UIF <span className="divider">/</span>{" "}
            {navigation.find(([id]) => id === route)?.[1] || "Workspace"}
          </span>
          <button
            className="mobile-settings"
            aria-expanded={settingsOpen}
            onClick={() => setSettingsOpen(!settingsOpen)}
          >
            Display &amp; session
          </button>
          <div
            className={
              "topbar-controls " + (settingsOpen ? "mobile-expanded" : "")
            }
          >
            <Direction />
            <Zone />
            <Theme />
            <span className="actor">
              {session.actor === session.role ? session.role : session.actor + " · " + session.role}
            </span>
            <button className="link-button" onClick={logout}>
              Sign out
            </button>
          </div>
        </header>
        {demo && (
          <div className="demo-banner" dir="auto">
            Demonstration data · This view is isolated from live services.
          </div>
        )}
        <main id="main" tabIndex={-1} className="main-content">
          {!known ? (
            <div>
              <h1>Page not found</h1>
              <a href="#overview">Return to overview</a>
            </div>
          ) : ["overview", "portfolio", "wallboard"].includes(page) ? (
            <Overview
              call={call}
              portfolio={page === "portfolio"}
              wallboard={page === "wallboard"}
            />
          ) : (
            <Views key={page} page={route} call={call} role={session.role} demo={demo} />
          )}
        </main>
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
