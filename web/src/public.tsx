import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { guest } from "./snapshot";
import "./style.css";
type Snapshot = {
  at: string;
  projects: number;
  completed: number;
  active: number;
  days: number[];
};
const replay: Snapshot = {
  at: "2026-12-01T00:00:00Z",
  projects: 5,
  completed: 28,
  active: 4,
  days: [2, 4, 3, 5, 2, 6, 4, 3, 5, 4, 7, 3, 5, 6],
};
function Public() {
  const [data, setData] = useState<Snapshot | null>(null);
  const [replayed, setReplayed] = useState(true);
  useEffect(() => {
    let alive = true;
    let generation = 0;
    let expiryTimer: ReturnType<typeof setTimeout> | undefined;
    const fallback = () => {
      setData(replay);
      setReplayed(true);
    };
    const refresh = async () => {
      const current = ++generation;
      const v = await guest().catch(() => null);
      if (!alive || current !== generation) return;
      if (expiryTimer) clearTimeout(expiryTimer);
      const now = Date.now();
      const expiry = v
        ? Math.min(v.expires * 1000, Date.parse(v.at) + 300000)
        : 0;
      if (!v || Date.parse(v.at) > now || expiry <= now) {
        fallback();
        return;
      }
      setData(v);
      setReplayed(false);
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
  return (
    <div className="public-page">
      <header className="public-nav">
        <a className="brand" href="#top">
          <span className="brand-mark" aria-hidden="true">
            U<span>I</span>F
          </span>
          <span className="brand-word">
            UIF
            <br />
            OPERATIONS
          </span>
        </a>
        <a href="#story">
          Explore the work <span aria-hidden="true">↘</span>
        </a>
      </header>
      <main id="top">
        <section className="public-hero">
          <div>
            <p className="public-kicker">A FRAMEWORK FOR WORK THAT MOVES</p>
            <h1>
              From request
              <br />
              <em>to reviewed</em>
              <br />
              delivery<span>.</span>
            </h1>
          </div>
          <div className="public-hero-side">
            <p>
              UIF takes an authorised native Linear request through reviewed
              code and checks the requested destination before marking the work
              complete.
            </p>
            <a
              className="round-link"
              href="#story"
              aria-label="Explore the work"
            >
              ↓
            </a>
          </div>
          <div className="hero-bottom">
            <span>FROM LINEAR TO</span>
            <span>VERIFIED DESTINATION</span>
          </div>
        </section>
        <section className="public-story" id="story">
          <div>
            <p className="public-kicker">THE IDEA</p>
            <h2>
              The work,
              <br />
              <em>made visible.</em>
            </h2>
          </div>
          <div>
            <p className="lede">
              An authorised request is the beginning, not the receipt.
            </p>
            <p>
              UIF reads native Linear for eligible work, prepares changes in
              isolation, and checks the candidate before publication. Completion
              depends on evidence from the requested destination. An unavailable
              observation or unresolved effect stays open for review.
            </p>
            <div className="story-rule">
              <span>01 / INTENT</span>
              <span>02 / WORK</span>
              <span>03 / EVIDENCE</span>
            </div>
          </div>
        </section>
        <section className="public-story public-evidence">
          <div>
            <p className="public-kicker">WHAT HAS BEEN OBSERVED</p>
            <h2>
              Evidence has
              <br />
              <em>boundaries.</em>
            </h2>
          </div>
          <div>
            <p className="lede">
              Commissioning and real delivery are different tests.
            </p>
            <p>
              On 29 December 2026, UIF resumed polling after a controlled
              restart and left pre-existing work untouched. A new request still
              needs to complete the full delivery path.
            </p>
            <h3>Projects in scope</h3>
            <p>
              UIF, ANQR, OffMenu, CircularQuay and CIX retain their own project
              boundaries. Cloud infrastructure has a separate supporting role.
            </p>
            <h3>Example conversation</h3>
            <p className="example-label">
              Illustrative conversation
            </p>
            <blockquote>
              <p>
                <strong>Operator:</strong> What happened to the request?
              </p>
              <p>
                <strong>UIF:</strong> Review the operation and destination
                evidence. A missing receipt is not a completed delivery.
              </p>
            </blockquote>
          </div>
        </section>
        <section className="public-pulse">
          <div className="pulse-head">
            <div>
              <p className="public-kicker">A WINDOW INTO THE WORK</p>
              <h2>A portfolio in motion.</h2>
              <p>
                {replayed
                  ? "Illustrative replay · not live data"
                  : "Verified public snapshot"}
                {data?.at
                  ? " · " +
                    new Intl.DateTimeFormat("en-AU", {
                      dateStyle: "medium",
                      timeZone: "Australia/Melbourne",
                    }).format(new Date(data.at))
                  : ""}
              </p>
            </div>
            <span className="pulse-tag">
              {replayed ? "REPLAY" : "SNAPSHOT"}
            </span>
          </div>
          {data && (
            <>
              <div className="pulse-stats">
                <div>
                  <strong>{data.projects}</strong>
                  <span>Projects</span>
                </div>
                <div>
                  <strong>{data.completed}</strong>
                  <span>Completed</span>
                </div>
                <div>
                  <strong>{data.active}</strong>
                  <span>Active</span>
                </div>
              </div>
              <div
                className="bar-chart"
                role="img"
                aria-label={
                  (replayed
                    ? "Illustrative activity values: "
                    : "Public snapshot activity values: ") +
                  data.days.join(", ")
                }
              >
                {data.days.map((n, i) => (
                  <div
                    key={i}
                    style={{
                      height: `${Math.max(4, (n / Math.max(...data.days, 1)) * 100)}%`,
                    }}
                  />
                ))}
              </div>
              <details>
                <summary>Daily activity values</summary>
                <table><caption>{replayed ? "Demonstration" : "Signed observation"} • oldest first</caption>
                <thead><tr><th scope="col">Day</th><th scope="col">Events</th></tr></thead>
                <tbody>{data.days.map((n,i)=><tr key={i}><th scope="row">{i+1}</th><td>{n.toLocaleString("en-AU")}</td></tr>)}</tbody></table>
              </details>
              <div className="chart-labels">
                <span>ACTIVITY OVER TIME</span>
                <span>
                  {replayed ? "ILLUSTRATIVE VALUES" : "PUBLIC PROJECTION"}
                </span>
              </div>
            </>
          )}
        </section>
        <section className="public-end">
          <p>From request to receipt.</p>
          <h2>
            See what
            <br />
            <em>changed.</em>
          </h2>
        </section>
      </main>
      <footer className="public-footer">
        <span className="brand-mark">
          U<span>I</span>F
        </span>
        <span>UIF / OPERATIONS</span>
        <a href="#top">Back to top ↑</a>
      </footer>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<Public />);
