import { copy } from "./messages/workbench.en-AU";
import { Brand, Icon, Status } from "./Identity";
import { Register, Findings, Trend } from "./Register";
import {
  date,
  navigation,
  translate,
  rtl,
  pseudo,
  formatNumber,
} from "./locale";
import React, { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import Views, { clearInvestigations } from "./Views";
import "./style.css";
import Assistant from "./Assistant";
import Pulse, { demoTelemetry } from "./Pulse";

type Session = { actor: string; role: string; csrf: string };
type Datum = Record<string, any>;
const demo = new URLSearchParams(location.search).get("demo") === "1";
const dockBreakpoint = "(max-width: 1050px)";
const replaySamples = demo ? demoTelemetry() : [];
const demoData: Record<string, Datum> = {
  get_health_report: {
    state: "unknown",
    items: [
      {
        id: "demo-intake",
        component: "Intake",
        state: "current",
        reason: "Example of a recent scan",
        reference: "get_system_status",
      },
      {
        id: "demo-delivery",
        component: "Delivery",
        state: "attention",
        reason: "Held",
        reference: "get_operation_timeline",
      },
      {
        id: "demo-access",
        component: "Credential scope",
        state: "unknown",
        reason: "Replay has no live checks",
        reference: "get_system_status",
      },
      {
        id: "demo-history",
        component: "History",
        state: "current",
        reason: "Example of retained observations",
        reference: "get_history",
      },
    ],
  },
  get_system_status: {
    state: "current",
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
        operation: "Example operation 1",
        issue: "Review deployment evidence",
        stage: "Review",
        attempt: 1,
      },
      {
        operation: "Example operation 2",
        issue: "Verify project checks",
        stage: "Validation",
        attempt: 1,
      },
      {
        operation: "Example operation 3",
        issue: "Resolve a pending receipt",
        stage: "Held",
        attempt: 2,
      },
      {
        operation: "Demonstration completed operation",
        issue: "Confirm a destination",
        stage: "done",
        attempt: 1,
      },
    ],
  },
  get_history: {
    state: "observing",
    telemetry: replaySamples,
    telemetry_exceptions: replaySamples.filter(s => s.exceptions.length).reverse(),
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
      { name: "Example provider", state: "Available", model: "Demonstration", account_label: "example",
        quotas: [{unit:"percent",used:42,limit:100,window:"weekly",observed_at:"2026-12-29T02:45:00Z"}] },
    ],
  },
};
const show = (v: unknown) =>
  v === null || v === undefined || v === ""
    ? "—"
    : typeof v === "number"
      ? formatNumber.format(v)
      : String(v);
function Language() {
  const locale = rtl ? "ar-XB" : pseudo ? "en-XA" : "en-AU";
  return (
    <label className="theme-control">
      {translate(copy.language)}
      <select
        aria-label={translate(copy.language)}
        value={locale}
        onChange={(event) => {
          const url = new URL(location.href);
          url.searchParams.set("locale", event.target.value);
          location.assign(url);
        }}
      >
        <option value="en-AU">English (AU)</option>
        <option value="en-XA">Expanded English · test</option>
        <option value="ar-XB">RTL · test</option>
      </select>
    </label>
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
      {translate(copy.theme)}{" "}
      <select
        value={theme}
        onChange={(e) => setTheme(e.target.value)}
        aria-label={translate(copy.colourTheme)}
      >
        <option value="system">{translate(copy.system)}</option>
        <option value="light">{translate(copy.light)}</option>
        <option value="dark">{translate(copy.dark)}</option>
      </select>
    </label>
  );
}
function Login({
  onSession,
  notice,
}: {
  notice: string;
  onSession: (s: Session) => void;
}) {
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
          res.status === 401
            ? translate(copy.invalidSecret)
            : res.status === 429
              ? translate(copy.signInRateLimit)
              : translate(copy.serviceUnavailable),
        );
      onSession(await res.json());
      setSecret("");
    } catch (err) {
      setError(
        err instanceof TypeError
          ? translate(copy.connectionFailed)
          : err instanceof Error
            ? err.message
            : translate(copy.unableToSignIn),
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-layout">
      <header className="access-bar">
        <Brand />
        <div>
          <Language />
          <Theme />
        </div>
      </header>
      <main className="login-form">
        <form onSubmit={submit}>
          <Icon name="lock" />
          <h1>{translate(copy.signInToOperations)}</h1>
          <p>{translate(copy.signInHint)}</p>
          {notice && (
            <p role="alert" className="error">
              {notice}
            </p>
          )}
          <label htmlFor="secret">{translate(copy.accessSecret)}</label>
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
            {busy ? translate(copy.signingIn) : translate(copy.signIn)}{" "}
            <Icon name="next" />
          </button>
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
        </form>
        <aside className="demo-access">
          <h2>{translate(copy.exploreWithoutSigningIn)}</h2>
          <p>{translate(copy.demoHint)} </p>
          <a
            href={
              pseudo
                ? "?demo=1&locale=" + (rtl ? "ar-XB" : "en-XA") + "#overview"
                : "?demo=1#overview"
            }
          >
            {translate(copy.openDemonstration)} <Icon name="next" />
          </a>
        </aside>
      </main>
    </div>
  );
}
function Direction() {
  const [direction, setDirection] = useState(() =>
    rtl ? "rtl" : localStorage.getItem("uif-direction") || "ltr",
  );
  useEffect(() => {
    document.documentElement.dir = direction;
    if (!pseudo) localStorage.setItem("uif-direction", direction);
  }, [direction]);
  return (
    <label className="theme-control">
      {translate(copy.direction)}{" "}
      <select value={direction} onChange={(e) => setDirection(e.target.value)}>
        <option value="ltr">{translate(copy.leftToRight)}</option>
        <option value="rtl">{translate(copy.rightToLeft)}</option>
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
      {translate(copy.timeZone)}{" "}
      <select
        value={zone}
        onChange={(e) => {
          localStorage.setItem("uif-zone", e.target.value);
          setZone(e.target.value);
          window.dispatchEvent(new Event("uif-zone"));
        }}
      >
        <option value="local">{translate(copy.local)}</option>
        <option value="Australia/Melbourne">{translate(copy.melbourne)}</option>
        <option value="UTC">UTC</option>
      </select>
    </label>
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
  const isOverview = !wallboard && !portfolio;
  const [panel, setPanel] = useState<"delivery" | "signals" | "outcomes">(
    "delivery",
  );
  const [status, setStatus] = useState<Datum | null>(null),
    [projects, setProjects] = useState<Datum[]>([]),
    [operations, setOperations] = useState<Datum[]>([]),
    [providers, setProviders] = useState<Datum[]>([]),
    [checks, setChecks] = useState<Datum[]>([]),
    [unavailable, setUnavailable] = useState(false),
    [truncated, setTruncated] = useState(false),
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
  const request = React.useRef(0);
  const refresh = useCallback(async () => {
    const seq = ++request.current;
    setLoading(true);
    setError("");
    const results = await Promise.allSettled([
      call("get_system_status"),
      call("list_projects"),
      call("list_operations"),
      call("get_provider_capacity"),
      call("get_history"),
      call("get_health_report"),
    ]);
    if (seq !== request.current) return;
    if (results[0].status === "fulfilled") setStatus(results[0].value);
    else setStatus(null);
    if (results[1].status === "fulfilled") {
      setProjects(results[1].value.items || []);
      setProjectState(results[1].value.state || "available");
    } else {
      setProjects([]);
      setProjectState("unavailable");
    }
    setUnavailable(results[2].status === "rejected");
    setTruncated(
      results[2].status === "fulfilled" && !!results[2].value.truncated,
    );
    setChecks(
      results[5].status === "fulfilled" ? results[5].value.items || [] : [],
    );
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
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 30000);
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
  const inventory = (
    <section className="section-block">
      <div className="section-head">
        <div>
          <h2>
            {portfolio
              ? translate(copy.projectInventory)
              : translate(copy.projectPortfolio)}
          </h2>
          {!isOverview && (
            <p>
              {portfolio
                ? translate(copy.enrolmentHint)
                : translate(copy.portfolioHint)}
            </p>
          )}
        </div>
        {!portfolio && (
          <a href="#portfolio">
            {translate(copy.viewPortfolio)} <Icon name="next" />
          </a>
        )}
      </div>
      <div
        className="table-wrap"
        tabIndex={0}
        role="region"
        aria-label={translate(copy.projectObservations)}
      >
        <table className="project-table">
          <thead>
            <tr>
              <th>{translate(copy.project)}</th>
              <th>{translate(copy.source)}</th>
              <th>{translate(copy.enrolment)}</th>
              <th>{translate(copy.state)}</th>
            </tr>
          </thead>
          <tbody>
            {projects
              .slice(0, portfolio ? 100 : wallboard ? 6 : 7)
              .map((p, i) => (
                <tr key={String(p.id || p.name || i)}>
                  <th scope="row">
                    <span className="project-dot" />
                    <span>{show(p.name)}</span>
                    <span className="narrow-source">{show(p.repository)}</span>
                  </th>
                  <td>{show(p.repository)}</td>
                  <td>
                    {p.enrolled === true
                      ? translate(copy.enrolled)
                      : p.enrolled === false
                        ? translate(copy.portfolioOnly)
                        : "Unknown"}
                  </td>
                  <td>
                    <Status value={p.state} />
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
        {projects.length > (portfolio ? 100 : wallboard ? 6 : 7) && (
          <a href="#portfolio">
            {translate(copy.all)} {projects.length} {translate(copy.projects)}
          </a>
        )}
        {projectState === "unavailable" && (
          <p className="notice">{translate(copy.sourceUnavailable)} </p>
        )}
        {!projects.length && (
          <p className="empty">
            {loading
              ? translate(copy.loadingProjects)
              : translate(copy.noProjectObservationsAvailable)}
          </p>
        )}
      </div>
    </section>
  );
  const outcomes = (
    <>
      <div className="section-head">
        <div>
          <h2 id="history-heading">{translate(copy.outcomesAndIncidents)}</h2>
          {!isOverview && <p>{translate(copy.journalHint)}</p>}
        </div>
        <a href="#history">
          {translate(copy.inspectHistory)} <Icon name="next" />
        </a>
      </div>
      <div className="history-grid">
        <div>
          <h3>{translate(copy.recentlyCompleted)}</h3>
          <p className="history-caption">{translate(copy.activityHint)} </p>
          {completedOperations.length ? (
            <ul className="outcome-list">
              {completedOperations.slice(0, 5).map((o, i) => (
                <li key={String(o.operation) + i}>
                  <a href="#activity">{show(o.issue)}</a>
                  <span>{show(o.operation)}</span>
                  <strong>{translate(copy.done)}</strong>
                </li>
              ))}
            </ul>
          ) : (
            <p className="empty">
              {loading
                ? translate(copy.loadingOperations)
                : translate(copy.noCompleted)}
            </p>
          )}
        </div>
        <div>
          <h3>{translate(copy.incidentSummary)}</h3>
          <p className="history-caption">
            {translate(copy.historyState)} {show(history?.state)}
          </p>
          <p className="history-caption">{translate(copy.incidentHint)} </p>
          {incidents.length ? (
            <div
              className="table-wrap"
              tabIndex={0}
              role="region"
              aria-label={translate(copy.incidentCounts)}
            >
              <table>
                <thead>
                  <tr>
                    <th>{translate(copy.stage)}</th>
                    <th>{translate(copy.outcome)}</th>
                    <th>{translate(copy.events)}</th>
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
                ? translate(copy.noIncidentRowsReturned)
                : translate(copy.historyObservationUnavailable)}
            </p>
          )}
        </div>
      </div>
    </>
  );
  const dailyCounts = (
    <>
      <p className="history-caption">
        {translate(copy.historyCoverage)}{" "}
      </p>
      {trends.length ? (
        <div
          className="table-wrap"
          tabIndex={0}
          role="region"
          aria-label={translate(copy.dailyEventCounts)}
        >
          <table>
            <caption className="sr-only">
              {translate(copy.historyEventsByUtcDayAndLevel)}{" "}
            </caption>
            <thead>
              <tr>
                <th>UTC day</th>
                <th>{translate(copy.level)}</th>
                <th>{translate(copy.events)}</th>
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
            ? translate(copy.noTrendRowsReturned)
            : translate(copy.historyObservationUnavailable)}
        </p>
      )}
    </>
  );
  return (
    <>
      <header className={"page-title" + (isOverview ? " overview-title" : "")}>
        <div>
          <h1>
            {translate(
              wallboard
                ? copy.operationsWallboard
                : portfolio
                  ? copy.projectPortfolio
                  : copy.operationsOverview,
            )}
          </h1>
          <p>
            {demo ? (
              !isOverview && <>{translate(copy.illustrativeReplay)} · </>
            ) : (
              <>
                {status?.release ? (
                  <span>
                    {translate(copy.release)}{" "}
                    <bdi>{String(status.release).slice(0, 8)}</bdi>
                  </span>
                ) : (
                  translate(copy.releaseUnavailable)
                )}
                {" · "}
              </>
            )}
            {translate(copy.observed)} {date(status?.observed_at)}
          </p>
        </div>
        <button className="quiet-button" onClick={refresh} disabled={loading}>
          <Icon name="refresh" />
          {loading ? translate(copy.refreshing) : translate(copy.refresh)}
        </button>
      </header>
      {error && (
        <p className="notice" role="alert">
          {error}
        </p>
      )}
      {wallboard && (
        <details className="wall-settings">
          <summary>{translate(copy.wallboardControls)}</summary>
          <div className="wall-controls">
            <button
              className="quiet-button"
              onClick={() => setRotation(!rotation)}
            >
              {rotation
                ? translate(copy.pauseRotation)
                : translate(copy.resumeRotation)}
            </button>
            <button
              className="quiet-button"
              onClick={() => setSlide((slide + 1) % 2)}
            >
              {translate(copy.nextPanel)}{" "}
            </button>
            <label>
              {translate(copy.density)}{" "}
              <select
                value={density}
                onChange={(e) => setDensity(e.target.value)}
              >
                <option value="comfortable">
                  {translate(copy.comfortable)}
                </option>
                <option value="compact">{translate(copy.compact)}</option>
              </select>
            </label>
            <button
              className="quiet-button"
              onClick={() => {
                if (document.fullscreenElement) void document.exitFullscreen();
                else void document.documentElement.requestFullscreen();
              }}
            >
              {translate(copy.toggleFullscreen)}{" "}
            </button>
            <span aria-live="polite">
              {slide === 0
                ? translate(copy.portfolioAndOperations)
                : translate(copy.providersAndInterventions)}
            </span>
          </div>
        </details>
      )}
      <div className={"observation" + (isOverview ? " overview-observation" : "")}>
        <a href="#health">
          <Status value={status?.state} />
          <span>{translate(copy.coordinator)}</span>
        </a>
        <span>
          {translate(copy.lastScan)} <strong>{date(status?.last_sync)}</strong>{" "}
          · {localStorage.getItem("uif-zone") || "Australia/Melbourne"}
        </span>
        <a href="#activity">
          {translate(copy.activeOperations)}{" "}
          <strong>{show(status?.active)}</strong>
        </a>
        <a href="#history">
          {translate(copy.scans)} <strong>{show(status?.scans)}</strong>
        </a>
      </div>
      {wallboard && history?.telemetry?.length > 0 && <Pulse key="wall" history={history} compact />}
      {isOverview && (
        <>
          <Pulse history={history} />
          <div
            className="overview-switcher"
            role="group"
            aria-label={translate(copy.overviewSections)}
          >
            {([
              ["delivery", copy.delivery, "portfolio"],
              ["signals", copy.overviewSignals, "health"],
              ["outcomes", copy.overviewOutcomes, "history"],
            ] as const).map(([key, label, icon]) => (
              <button
                key={key}
                type="button"
                aria-pressed={panel === key}
                aria-controls="overview-panels"
                onClick={() => setPanel(key)}
              >
                <Icon name={icon} />
                <span>{translate(label)}</span>
              </button>
            ))}
          </div>
          <div
            className="priorities overview-priorities"
            id="overview-panels"
            data-panel={panel}
          >
            <div>
              <div className="overview-delivery">
                <Register
                  items={operations}
                  unavailable={unavailable}
                  truncated={truncated}
                  loading={loading}
                />
                {inventory}
              </div>
              <section
                className="history-section overview-outcomes"
                aria-labelledby="history-heading"
              >
                {outcomes}
              </section>
            </div>
            <div>
              <div className="overview-signals">
                <Findings items={checks} />
              </div>
              <div className="overview-trend">
                <Trend items={trends} />
              </div>
              <div className="recent overview-signals">
                <header className="region-title">
                  <h2>{translate(copy.providerCapacity)}</h2>
                  <a href="#providers">
                    {translate(copy.details)} <Icon name="next" />
                  </a>
                </header>
                {providers.length ? (
                  providers.map((p) => (
                    <div
                      className="provider"
                      key={JSON.stringify([p.name,p.account_label,p.model])}
                    >
                      <span>{p.name}{p.model && <> · <bdi>{p.model}</bdi></>}</span>
                      <Status value={p.state} />
                    </div>
                  ))
                ) : (
                  <p className="empty">
                    {translate(copy.noProviderObservationAvailable)}
                  </p>
                )}
              </div>
            </div>
          </div>
        </>
      )}
      {!wallboard && !portfolio ? null : wallboard && slide === 1 ? (
        <div className="overview-grid">
          <section className="section-block">
            <div className="section-head">
              <div>
                <h2>{translate(copy.providerCapacity)}</h2>
                <p>{translate(copy.latestReturnedObservations)}</p>
              </div>
              <a href="#providers">
                {translate(copy.inspectProviders)} <Icon name="next" />
              </a>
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
              <p className="empty">
                {translate(copy.noProviderObservationsAvailable)}
              </p>
            )}
          </section>
          <section className="section-block">
            <div className="section-head">
              <div>
                <h2>{translate(copy.interventions)}</h2>
                <p>{translate(copy.attentionHint)}</p>
              </div>
              <a href="#activity">
                {translate(copy.inspectActivity)} <Icon name="next" />
              </a>
            </div>
            {operations
              .filter(
                (o) =>
                  o.error ||
                  /hold|held|error|fail|block/i.test(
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
            <p className="empty">{translate(copy.reviewHint)} </p>
          </section>
        </div>
      ) : (
        <div
          className={
            "overview-grid " + (density === "compact" ? "compact" : "")
          }
        >
          {inventory}
          {portfolio ? (
            <section className="section-block">
              <div className="section-head">
                <div>
                  <h2>{translate(copy.understandingEnrolment)}</h2>
                  <p>{translate(copy.inventoryHint)} </p>
                </div>
              </div>
              <p>{translate(copy.enrolmentDefinition)} </p>
              <a href="#integrations">
                {translate(copy.inspectSourceAvailability)} <Icon name="next" />
              </a>
            </section>
          ) : (
            <section className="section-block activity-block">
              <div className="section-head">
                <div>
                  <h2>{translate(copy.inProgress)}</h2>
                  <p>{translate(copy.operationsHint)}</p>
                </div>
                <a href="#activity">
                  {translate(copy.allActivity)} <Icon name="next" />
                </a>
              </div>
              {activeOperations.length ? (
                activeOperations.slice(0, 5).map((o, i) => (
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
                    ? translate(copy.loadingOperations)
                    : translate(copy.noNonTerminalOperationsReturned)}
                </p>
              )}
            </section>
          )}
        </div>
      )}
      {!portfolio && (
        <section
          className={
            "history-section" + (isOverview ? " overview-journal-data" : "")
          }
          aria-labelledby={wallboard ? "history-heading" : "throughput-heading"}
          data-panel={isOverview ? panel : undefined}
        >
          {wallboard && outcomes}
          {isOverview ? (
            <details>
              <summary id="throughput-heading">
                {translate(copy.eventThroughputByDayAndLevel)}
              </summary>
              {dailyCounts}
            </details>
          ) : (
            <div className="history-trends">
              <h2 id="throughput-heading">
                {translate(copy.eventThroughputByDayAndLevel)}
              </h2>
              {dailyCounts}
            </div>
          )}
        </section>
      )}
    </>
  );
}
function App() {
  useEffect(() => {
    document.documentElement.lang = pseudo
      ? rtl
        ? "ar-XB"
        : "en-XA"
      : "en-AU";
    document.documentElement.dir = rtl
      ? "rtl"
      : pseudo
        ? "ltr"
        : localStorage.getItem("uif-direction") || "ltr";
  }, []);
  const [session, setSession] = useState<Session | null>(
      demo ? { actor: "Demonstration", role: "operator", csrf: "" } : null,
    ),
    [checking, setChecking] = useState(!demo),
    [page, setPage] = useState(location.hash.slice(1) || "overview"),
    [menuOpen, setMenuOpen] = useState(false),
    [notice, setNotice] = useState(""),
    [settingsOpen, setSettingsOpen] = useState(false);
  const [mobileDock, setMobileDock] = useState(
    () => matchMedia(dockBreakpoint).matches,
  );
  const [headerLauncher, setHeaderLauncher] = useState<HTMLDivElement | null>(null);
  const [dockLauncher, setDockLauncher] = useState<HTMLDivElement | null>(null);
  useEffect(() => {
    const media = matchMedia(dockBreakpoint);
    function update() {
      setMobileDock(media.matches);
      setMenuOpen(false);
    }
    setMobileDock(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  const previousPage = React.useRef(page);
  function focusDestination() {
    const heading = document.querySelector<HTMLElement>("#main h1");
    if (heading) {
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
  }
  useEffect(() => {
    const close = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (menuOpen)
          document.querySelector<HTMLButtonElement>(".menu-toggle")?.focus();
        if (settingsOpen)
          document
            .querySelector<HTMLButtonElement>(".mobile-settings")
            ?.focus();
        document
          .querySelector<HTMLDetailsElement>(".preferences")
          ?.removeAttribute("open");
        setMenuOpen(false);
        setSettingsOpen(false);
      }
    };
    addEventListener("keydown", close);
    return () => removeEventListener("keydown", close);
  }, [menuOpen, settingsOpen]);
  useEffect(() => {
    if (previousPage.current.split("/")[0] !== page.split("/")[0]) {
      window.scrollTo({ top: 0 });
      focusDestination();
    }
    previousPage.current = page;
    setMenuOpen(false);
    setSettingsOpen(false);
  }, [page]);
  useEffect(() => {
    const h = () => setPage(location.hash.slice(1) || "overview");
    addEventListener("hashchange", h);
    return () => removeEventListener("hashchange", h);
  }, []);
  useEffect(() => {
    if (!menuOpen || !mobileDock) return;
    const selected =
      document.querySelector<HTMLElement>('#destinations [aria-current="page"]') ??
      document.querySelector<HTMLElement>("#destinations a");
    selected?.focus({ preventScroll: true });
    selected?.scrollIntoView({ block: "nearest" });
    const navigationSelector = "#destinations, .mobile-dock";
    function dismissOnBlur(event: FocusEvent) {
      const from = event.target;
      const to = event.relatedTarget;
      if (
        from instanceof Element &&
        from.closest(navigationSelector) &&
        !(to instanceof Element && to.closest(navigationSelector))
      ) {
        setMenuOpen(false);
      }
    }
    document.addEventListener("focusout", dismissOnBlur);
    return () => document.removeEventListener("focusout", dismissOnBlur);
  }, [menuOpen, mobileDock]);
  useEffect(() => {
    if (demo) return;
    fetch("/api/v1/session", { credentials: "same-origin" })
      .then(async (r) => {
        if (r.ok) return r.json();
        await r.body?.cancel();
        return null;
      })
      .then((current) => {
        if (!current) clearInvestigations();
        setSession(current);
      })
      .catch(() => {
        clearInvestigations();
        setSession(null);
      })
      .finally(() => setChecking(false));
  }, []);
  const call = useCallback(
    async (name: string, args: Record<string, unknown> = {}) => {
      if (demo) {
        if (
          name === "search_logs" &&
          Object.keys(args).every((k) => k === "limit")
        )
          return {
            items: [
              {
                seq: 3,
                at: "2026-12-29T02:45:00Z",
                stage: "review",
                outcome: "checking",
                level: "info",
              },
              {
                seq: 4,
                at: "2026-12-29T02:46:00Z",
                stage: "build",
                outcome: "confirmed",
                level: "info",
              },
            ],
            latest: 4,
          };
        if (demoData[name]) return structuredClone(demoData[name]);
        throw new Error(translate(copy.replayUnavailable));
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
      if (r.status === 401) {
        if (!demo) clearInvestigations();
        setNotice(translate(copy.yourSessionHasExpiredSignInAgain));
        setSession(null);
      }
      if (!r.ok) {
        let message = "Request failed (" + r.status + ").";
        try {
          const d = await r.json();
          if (typeof d.detail === "string") message = d.detail;
        } catch {}
        throw Object.assign(new Error(message), { status: r.status });
      }
      return r.json();
    },
    [session],
  );
  useEffect(() => {
    if (!session) {
      setMenuOpen(false);
      setSettingsOpen(false);
    }
  }, [session]);
  async function logout() {
    setNotice("");
    try {
      if (!demo) {
        const response = await fetch("/api/v1/logout", {
          method: "POST",
          credentials: "same-origin",
          headers: { "X-CSRF-Token": session?.csrf || "" },
          signal: AbortSignal.timeout(5000),
        });
        if (!response.ok && response.status !== 401) throw new Error();
      } else {
        location.assign(location.pathname);
      }
    } catch {
      setNotice(translate(copy.unconfirmedLogout));
    } finally {
      if (!demo) clearInvestigations();
      setSession(null);
    }
  }
  if (checking)
    return <main className="loading">{translate(copy.openingWorkspace)}</main>;
  if (!session)
    return (
      <Login
        notice={notice}
        onSession={(s) => {
          clearInvestigations();
          setSession(s);
          setNotice("");
        }}
      />
    );
  const route = page.split("/")[0];
  const known = navigation.some(([id]) => id === route);
  function moveTo(id: string) {
    if (page === id) focusDestination();
    setMenuOpen(false);
    window.scrollTo({ top: 0 });
  }
  return (
    <div
      className={page === "wallboard" ? "app-shell wall-display" : "app-shell"}
    >
      <a
        className="skip"
        href="#main"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById("main")?.focus();
        }}
      >
        {translate(copy.skipToContent)}{" "}
      </a>
      <aside className={"sidebar" + (menuOpen ? " open" : "")}>
        <div className="rail-top">
          <Brand />
        </div>
        <nav id="destinations" aria-label={translate(copy.workspace)}>
          {Object.entries({
            Monitor: ["overview", "health", "activity", "wallboard"],
            Delivery: ["portfolio", "linear", "github", "acceptance"],
            Investigate: ["history", "providers", "chat"],
            Manage: ["integrations", "audit", "admin"],
          }).map(([group, ids]) => (
            <div key={group}>
              <h2>
                {translate(copy.groups[group as keyof typeof copy.groups])}
              </h2>
              {ids.map((id) => {
                const label = navigation.find((a) => a[0] === id)![1];
                return (
                  <a
                    key={id}
                    href={"#" + id}
                    onClick={() => moveTo(id)}
                    className={route === id ? "selected" : ""}
                    aria-current={route === id ? "page" : undefined}
                  >
                    <Icon name={id} />
                    <span dir="auto">{translate(label)}</span>
                  </a>
                );
              })}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <Icon name="lock" />
          {demo
            ? translate(copy.isolatedReplay)
            : translate(copy.readOnlyAccess)}
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div className="mobile-brand">
            <Brand />
          </div>
          {route !== "overview" && (
            <span className="current-view">
              <span>UIF / </span>
              {translate(
                navigation.find((a) => a[0] === route)?.[1] || copy.workspace,
              )}
            </span>
          )}
          <button
            className="mobile-settings"
            aria-expanded={settingsOpen}
            onClick={() => {
              setMenuOpen(false);
              setSettingsOpen(!settingsOpen);
            }}
          >
            <Icon name="user" />
            <span>{translate(copy.displaySession)}</span>
          </button>
          <div
            className={
              "topbar-controls " + (settingsOpen ? "mobile-expanded" : "")
            }
          >
            <details className="preferences">
              <summary>{translate(copy.displayOptions)}</summary>
              <div>
                <Language />
                <Direction />
                <Zone />
              </div>
            </details>
            <Theme />
            <div className="header-launch-slot" ref={setHeaderLauncher} />
            <span className="actor">
              {session.actor === session.role
                ? session.role
                : session.actor + " · " + session.role}
            </span>
            <button className="link-button" onClick={logout}>
              {demo ? translate(copy.exitReplay) : translate(copy.signOut)}
            </button>
          </div>
        </header>
        {demo && (
          <div className="demo-banner" dir="auto">
            {translate(copy.demoBanner)}{" "}
          </div>
        )}
        <main id="main" tabIndex={-1} className="main-content">
          {route === "chat" ? null : !known ? (
            <div>
              <h1>{translate(copy.pageNotFound)}</h1>
              <a href="#overview">{translate(copy.returnToOverview)}</a>
            </div>
          ) : ["overview", "portfolio", "wallboard"].includes(page) ? (
            <Overview
              call={call}
              portfolio={page === "portfolio"}
              wallboard={page === "wallboard"}
            />
          ) : (
            <Views
              key={page}
              page={route}
              call={call}
              role={session.role}
              demo={demo}
            />
          )}
          <Assistant
            page={page}
            demo={demo}
            call={call}
            settings={() => setSettingsOpen(true)}
            launchHost={mobileDock ? dockLauncher : headerLauncher}
            onLaunch={() => {
              setMenuOpen(false);
              setSettingsOpen(false);
            }}
          />
        </main>
      </div>
      <div
        className="mobile-dock"
        role="navigation"
        aria-label={translate(copy.quickNavigation)}
      >
        {([
          ["overview", copy.quickHome],
          ["activity", copy.activity],
          ["portfolio", copy.quickProjects],
        ] as const).map(([id, label]) => (
          <a
            key={id}
            href={"#" + id}
            aria-current={route === id ? "page" : undefined}
            onClick={() => moveTo(id)}
          >
            <Icon name={id} />
            <span>{translate(label)}</span>
          </a>
        ))}
        <div className="dock-launch-slot" ref={setDockLauncher} />
        <button
          className="menu-toggle"
          type="button"
          aria-controls="destinations"
          aria-expanded={menuOpen}
          onClick={() => {
            setSettingsOpen(false);
            setMenuOpen(!menuOpen);
          }}
        >
          <Icon name={menuOpen ? "close" : "menu"} />
          <span>{translate(menuOpen ? copy.close : copy.menu)}</span>
        </button>
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
