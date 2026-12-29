import { copy } from "./messages/workbench.en-AU";
import { useState, useRef, useEffect } from "react";
import { Icon, Status } from "./Identity";
import { date, formatNumber, countLabel, retryTime, translate } from "./locale";
type RecordRow = Record<string, any>;
const short = (v: unknown) =>
  typeof v === "string"
    ? /^[a-f\d-]{36}$/i.test(v)
      ? v.slice(0, 8)
      : v
    : "Unknown";
const quantity = (n: number) => formatNumber.format(n);
const closed = (r: RecordRow) =>
  ["done", "excluded", "canceled"].includes(String(r.stage).toLowerCase());
export function Register({
  items,
  loading,
  unavailable,
  truncated,
}: {
  items: RecordRow[];
  loading: boolean;
  unavailable: boolean;
  truncated: boolean;
}) {
  const [filter, setFilter] = useState("Open");
  const [chosen, setChosen] = useState("");
  const selections: Record<string, RecordRow[]> = {
    Open: items.filter((r) => !closed(r)),
    Completed: items.filter((r) => String(r.stage).toLowerCase() === "done"),
    All: items,
  };
  const rows = selections[filter];
  return (
    <section className="register">
      <header className="region-title">
        <h2>{translate(copy.delivery)}</h2>
        <a href="#activity">
          {translate(copy.activity)} <Icon name="next" />
        </a>
      </header>
      <div
        className="switches"
        role="group"
        aria-label={translate(copy.filterDeliveryRecords)}
      >
        {Object.entries(selections).map(([name, selection]) => (
          <button
            type="button"
            key={name}
            aria-pressed={name === filter}
            onClick={() => {
              setFilter(name);
              setChosen("");
            }}
          >
            {translate(copy.filters[name as keyof typeof copy.filters])}{" "}
            <span>
              {unavailable || loading ? "—" : quantity(selection.length)}
            </span>
          </button>
        ))}
      </div>
      {truncated && <p className="notice">{translate(copy.operationLimit)} </p>}
      {rows.length > 0 ? (
        <div className="delivery-list">
          <div className="line-head" aria-hidden="true">
            <span>{translate(copy.issue)}</span>
            <span>{translate(copy.stage)}</span>
            <span>{translate(copy.attempt)}</span>
          </div>
          {rows.map((row, i) => {
            const retry = retryTime(row.retry_at);
            const key = String(row.operation) + i,
              open = chosen === key;
            return (
              <div className="delivery-line" key={key}>
                <button
                  className="line-control"
                  type="button"
                  aria-expanded={open}
                  onClick={() => setChosen(open ? "" : key)}
                >
                  <strong>{short(row.issue)}</strong>
                  <Status value={row.stage} />
                  <span>{row.attempt ?? "—"}</span>
                  <Icon name="expand" />
                </button>
                {open && (
                  <div className="line-info">
                    <dl>
                      {[
                        [copy.issue, row.issue],
                        [copy.operation, row.operation],
                        [copy.created, date(row.created)],
                        [copy.attempt, row.attempt],
                        [copy.error, row.error],
                        [copy.retry, retry && date(retry)],
                      ].map(([label, v]) =>
                        v != null ? (
                          <div key={label}>
                            <dt>{translate(label)}</dt>
                            <dd>
                              <bdi>{v}</bdi>
                            </dd>
                          </div>
                        ) : null,
                      )}
                    </dl>
                    <a href="#linear">
                      {translate(copy.issueEvidence)} <Icon name="next" />
                    </a>
                    <a href="#history">
                      {translate(copy.history)} <Icon name="next" />
                    </a>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        <p className="empty">
          {loading
            ? translate(copy.checkingOperations)
            : unavailable
              ? translate(copy.operationsUnavailable)
              : translate(copy.noMatches)}
        </p>
      )}
    </section>
  );
}
export function Findings({ items }: { items: RecordRow[] }) {
  return (
    <section className="findings">
      <header className="region-title">
        <h2>{translate(copy.healthChecks)}</h2>
        <a href="#health">
          {translate(copy.inspect)} <Icon name="next" />
        </a>
      </header>
      {items.length ? (
        items.map((row) => (
          <a key={row.id} className="finding" href={"#health/" + row.id}>
            <span>{translate(String(row.component))}</span>
            <Status value={row.state} />
            <Icon name="next" />
          </a>
        ))
      ) : (
        <p className="empty">
          {translate(copy.noHealthReportAvailable)}{" "}
          <a href="#health">{translate(copy.runChecks)}</a>
        </p>
      )}
    </section>
  );
}
export function Trend({ items }: { items: RecordRow[] }) {
  const totals = new Map<string, { total: number; errors: number }>();
  for (const row of items) {
    if (typeof row.day !== "string" || !Number.isSafeInteger(row.total))
      continue;
    const d = totals.get(row.day) ?? { total: 0, errors: 0 };
    d.total += row.total;
    if (["error", "critical"].includes(String(row.level).toLowerCase()))
      d.errors += row.total;
    totals.set(row.day, d);
  }
  const [days, setDays] = useState(7);
  const [selection, select] = useState("");
  const latest = Array.from(totals.keys()).sort().at(-1);
  const strip = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = strip.current;
    if (!el) return;
    const selected = el.querySelector<HTMLButtonElement>("[aria-pressed=true]");
    if (selected)
      el.scrollLeft +=
        selected.getBoundingClientRect().left -
        el.getBoundingClientRect().left -
        (el.clientWidth - selected.offsetWidth) / 2;
  }, [days, latest]);
  if (!latest || !Number.isFinite(Date.parse(latest))) return null;
  const dates = Array.from({ length: days }, (_, i) =>
    new Date(Date.parse(latest) - (days - i - 1) * 86400000)
      .toISOString()
      .slice(0, 10),
  );
  const key = dates.includes(selection) ? selection : latest;
  const value = totals.get(key);
  const scale = Math.max(1, ...dates.map((d) => totals.get(d)?.total ?? 0));
  return (
    <section className="event-plot">
      <header className="region-title">
        <h2>{translate(copy.journalEvents)}</h2>
        <select
          aria-label={translate(copy.windowLabel)}
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
        >
          <option value="7">{translate(copy.n7Days)}</option>
          <option value="30">{translate(copy.n30Days)}</option>
        </select>
      </header>
      <p className="plot-reading" aria-live="polite">
        <bdi>{key} UTC</bdi> ·{" "}
        {value
          ? countLabel(value.total, copy.event, copy.events) +
            " · " +
            countLabel(value.errors, copy.errorCount, copy.errors)
          : translate(copy.noObservation)}
      </p>
      <div
        ref={strip}
        className="bars"
        role="group"
        aria-label={translate(copy.chartDescription)}
      >
        {dates.map((day) => {
          const d = totals.get(day);
          const summary =
            day +
            " UTC, " +
            (d
              ? countLabel(d.total, copy.event, copy.events) +
                ", " +
                countLabel(d.errors, copy.errorCount, copy.errors)
              : translate(copy.noObservation));
          return (
            <button
              key={day}
              title={summary}
              type="button"
              aria-label={summary}
              aria-pressed={key === day}
              onClick={() => select(day)}
            >
              {d ? (
                <>
                  <i
                    style={{
                      height: ((d.total - d.errors) / scale) * 100 + "%",
                    }}
                  />
                  {d.errors > 0 && (
                    <i
                      className="error-volume"
                      style={{ height: (d.errors / scale) * 100 + "%" }}
                    />
                  )}
                </>
              ) : (
                <span aria-hidden="true">—</span>
              )}
            </button>
          );
        })}
      </div>
      <div className="axis">
        {days === 30 ? (
          <span>{translate(copy.scrollDays)}</span>
        ) : (
          <bdi>{dates[0]}</bdi>
        )}
        <span>— {translate(copy.noObservation)}</span>
        {days === 7 && <bdi>{latest}</bdi>}
      </div>
    </section>
  );
}
