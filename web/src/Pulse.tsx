import { useId, useMemo, useState } from "react";
import { date, translate, countLabel } from "./locale";
import { pulseCopy as c } from "./messages/pulse.en-AU";
import "./pulse.css";

type Sample = {
  at: string;
  cpu_pct: number | null;
  rss_bytes: number | null;
  disk_free_bytes: number | null;
  poll_age_s: number | null;
  scans: number | null;
  active: number | null;
  exceptions: string[];
};
type Metric =
  | "cpu_pct"
  | "rss_bytes"
  | "disk_free_bytes"
  | "poll_age_s"
  | "scans"
  | "active";
const metrics: { key: Metric; label: keyof typeof c; color: string }[] = [
  { key: "cpu_pct", label: "cpu", color: "teal" },
  { key: "rss_bytes", label: "memory", color: "blue" },
  { key: "disk_free_bytes", label: "disk", color: "violet" },
  { key: "poll_age_s", label: "poll", color: "amber" },
  { key: "scans", label: "scans", color: "teal" },
  { key: "active", label: "active", color: "blue" },
];
const tr = (s: string) => translate(s);
function valid(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v) && v >= 0;
}
function format(key: Metric, value: number | null | undefined) {
  if (!valid(value)) return tr(c.missing);
  if (key === "rss_bytes" || key === "disk_free_bytes") {
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let n = value;
    let i = 0;
    while (n >= 1024 && i < units.length - 1) {
      n /= 1024;
      i++;
    }
    return `${new Intl.NumberFormat("en-AU", { maximumFractionDigits: i ? 1 : 0 }).format(n)} ${units[i]}`;
  }
  const n = new Intl.NumberFormat("en-AU", {
    maximumFractionDigits: key === "cpu_pct" ? 1 : 0,
  }).format(value);
  return key === "cpu_pct"
    ? `${n}%`
    : key === "poll_age_s"
      ? `${n} ${tr(c.seconds)}`
      : n;
}
function time(at: string) {
  const saved = localStorage.getItem("uif-zone");
  const zone =
    saved === "local" || saved === "UTC" ? saved : "Australia/Melbourne";
  return new Intl.DateTimeFormat("en-AU", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    ...(zone === "local" ? {} : { timeZone: zone }),
  }).format(new Date(at));
}
function samples(input: unknown): Sample[] {
  if (!Array.isArray(input)) return [];
  return input
    .slice(-120)
    .flatMap((v): Sample[] => {
      if (
        !v ||
        typeof v !== "object" ||
        typeof v.at !== "string" ||
        !Number.isFinite(Date.parse(v.at))
      )
        return [];
      const n = (key: Metric) => (valid(v[key]) ? v[key] : null);
      return [
        {
          at: v.at,
          cpu_pct: n("cpu_pct"),
          rss_bytes: n("rss_bytes"),
          disk_free_bytes: n("disk_free_bytes"),
          poll_age_s: n("poll_age_s"),
          scans: n("scans"),
          active: n("active"),
          exceptions: Array.isArray(v.exceptions)
            ? v.exceptions.filter(
                (x: unknown): x is string => typeof x === "string",
              )
            : [],
        },
      ];
    })
    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
}
/** Deterministic synthetic observations. Call only for explicitly labelled replay. */
export function demoTelemetry(): Sample[] {
  const end = Date.parse("2026-12-29T02:45:00Z");
  return Array.from({ length: 120 }, (_, i) => {
    const load = [0, 2, 1, 5, 2, 8, 3, 2, 0, 1, 2, 5, 1][i % 13];
    const burst =
      Math.max(0, 1 - Math.abs(i - 72) / 11) * 32 +
      Math.max(0, 1 - Math.abs(i - 28) / 5) * 15;
    const stale = i === 72 || i === 73;
    return {
      at: new Date(end - (119 - i) * 30000).toISOString(),
      cpu_pct: Math.round((6 + load + burst + 4 * Math.sin(i / 6)) * 10) / 10,
      rss_bytes: Math.round(
        (173 + 0.1 * i + burst * 0.7 + 5 * Math.cos(i / 8)) * 1048576,
      ),
      disk_free_bytes: Math.round(
        (82 - i * 0.007 + (i > 90 ? 0.35 : 0)) * 1073741824,
      ),
      poll_age_s: i === 119 ? 0 : stale ? 75 + (i - 72) * 30 : (i % 5) * 7,
      scans: 128 - Math.floor((119 - i) / 3),
      active: i < 18 ? 0 : i < 45 ? 2 : i < 74 ? 4 : i < 85 ? 1 : 3,
      exceptions: stale ? ["stale_poll"] : [],
    };
  });
}
function exception(code: string) {
  return tr(
    code === "stale_poll"
      ? c.stale
      : code === "disk_low"
        ? c.diskLow
        : code === "memory_pressure"
          ? c.pressure
          : c.exceptions,
  );
}
type Point = { x: number; y: number };
function plot(data: Sample[], metric: Metric) {
  const start = Date.parse(data[0]?.at),
    end = Date.parse(data.at(-1)?.at ?? "");
  const values = data.map((s) => s[metric]).filter(valid);
  const floor =
    metric === "rss_bytes" || metric === "disk_free_bytes" || metric === "scans"
      ? Math.min(...values)
      : 0;
  const min = Number.isFinite(floor) ? floor : 0;
  const max = Math.max(min, ...values);
  const groups: Point[][] = [];
  let segment: Point[] = [];
  const points = data.map((s, i) => {
    const x =
      end === start ? 500 : ((Date.parse(s.at) - start) / (end - start)) * 1000;
    const v = s[metric];
    if (
      !valid(v) ||
      (i && Date.parse(s.at) - Date.parse(data[i - 1].at) > 45000)
    )
      segment = [];
    if (!valid(v)) return { x, y: null };
    if (!segment.length) groups.push(segment);
    const y = max === min ? 50 : 94 - ((v - min) / (max - min)) * 88;
    const point = { x, y };
    segment.push(point);
    return point;
  });
  const paths = groups.map((group) => {
    const line = group
      .map(({ x, y }, i) => (i ? "L" : "M") + x.toFixed(2) + "," + y.toFixed(2))
      .join(" ");
    return {
      line,
      fill: line + " L" + group.at(-1)!.x + ",100 L" + group[0].x + ",100 Z",
    };
  });
  return { points, paths, max, min, known: values.length };
}
function Trace({ chart }: { chart: ReturnType<typeof plot> }) {
  return (
    <>
      {chart.paths.map(({ line, fill }, i) => (
        <g key={i}>
          <path className="pulse-fill" d={fill} />
          <path className="pulse-line" d={line} />
        </g>
      ))}
    </>
  );
}
export default function Pulse({
  history,
  compact = false,
}: {
  compact?: boolean;
  history: Record<string, any> | null;
}) {
  const data = useMemo(() => samples(history?.telemetry), [history?.telemetry]);
  const [metric, setMetric] = useState<Metric>("cpu_pct");
  const [selectedAt, setSelectedAt] = useState<string | null>(null);
  const id = useId();
  const [expanded, setExpanded] = useState(!compact);
  const selectedIndex = Math.max(
    0,
    data.findIndex((s) => s.at === selectedAt),
  );
  const index =
    selectedAt && data.some((s) => s.at === selectedAt)
      ? selectedIndex
      : data.length - 1;
  const selected = data[index];
  const spec = metrics.find((m) => m.key === metric)!;
  const charts = useMemo(() => metrics.map((m) => plot(data, m.key)), [data]);
  const chart = charts[metrics.indexOf(spec)];
  const marked = data.filter((s) => s.exceptions.length);
  const descriptions = (s: Sample) => s.exceptions.map(exception).join(", ");
  const point = chart.points[index];
  function scrub(event: React.PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const x = ((event.clientX - box.left) * 1000) / box.width;
    const i = chart.points.reduce(
      (prev, p, i) =>
        Math.abs(p.x - x) < Math.abs(chart.points[prev].x - x) ? i : prev,
      0,
    );
    setSelectedAt(i === data.length - 1 ? null : data[i].at);
  }
  function jump() {
    const next =
      marked.find((s) => Date.parse(s.at) > Date.parse(selected.at)) ||
      marked[0];
    setSelectedAt(next.at);
    if (next.exceptions.includes("stale_poll")) setMetric("poll_age_s");
    if (next.exceptions.includes("disk_low")) setMetric("disk_free_bytes");
    if (next.exceptions.includes("memory_pressure")) setMetric("rss_bytes");
  }
  const latest = index === data.length - 1;
  return (
    <section className="pulse" aria-labelledby={id}>
      <div className="pulse-head">
        <h2 id={id}>
          {selected ? (
            <button
              type="button"
              className="pulse-toggle"
              aria-expanded={expanded}
              aria-controls={id + "-plot"}
              onClick={() => {
                setSelectedAt(null);
                setExpanded(!expanded);
              }}
            >
              {tr(c.title)}
              <span aria-hidden="true">{expanded ? "⌃" : "⌄"}</span>
            </button>
          ) : (
            tr(c.title)
          )}
        </h2>
        {selected && (
          <span>{countLabel(data.length, c.observation, c.observations)}</span>
        )}
        {selected && !expanded && (
          <div className="pulse-stamp">
            <time dateTime={selected.at}>{date(selected.at)}</time>
            {selected.exceptions.length > 0 && (
              <strong>▲ {descriptions(selected)}</strong>
            )}
          </div>
        )}
        <a href="#history">
          {tr(c.history)} <span aria-hidden="true">→</span>
        </a>
      </div>
      {!selected ? (
        <p className="pulse-empty">{tr(c.unavailable)}</p>
      ) : (
        <>
          <div
            className="pulse-controls"
            role="group"
            aria-label={tr(c.metric)}
          >
            {metrics.map((m, i) => (
              <button
                key={m.key}
                type="button"
                className={"pulse-metric pulse-" + m.color}
                aria-pressed={expanded && metric === m.key}
                onClick={() => {
                  setMetric(m.key);
                  setExpanded(true);
                }}
              >
                <span>{tr(c[m.label])}</span>
                <strong>{format(m.key, selected[m.key])}</strong>
                <svg
                  viewBox="0 0 1000 100"
                  preserveAspectRatio="none"
                  aria-hidden="true"
                >
                  <Trace chart={charts[i]} />
                </svg>
              </button>
            ))}
          </div>
          <div id={id + "-plot"} hidden={!expanded}>
            <div className={"pulse-chart pulse-" + spec.color}>
              <div className="pulse-reading">
                <strong>
                  {tr(c[spec.label])}
                  {metric === "cpu_pct" ? " · " + tr(c.oneCore) : ""}
                </strong>
                {marked.length > 0 && (
                  <button type="button" className="pulse-alert" onClick={jump}>
                    <span aria-hidden="true">▲</span>{" "}
                    {countLabel(marked.length, c.flag, c.flags)}
                  </button>
                )}
                <button
                  className="pulse-latest"
                  type="button"
                  onClick={() => setSelectedAt(null)}
                  disabled={latest}
                >
                  {tr(latest ? c.latest : c.resume)}
                </button>
                <time title={date(selected.at)} dateTime={selected.at}>
                  {time(selected.at)}
                </time>
              </div>
              <div className="pulse-graph" dir="ltr">
                <div className="pulse-scale" aria-hidden="true">
                  {chart.known > 0 && (
                    <>
                      <span>{format(metric, chart.max)}</span>
                      {chart.min !== chart.max && (
                        <span>{format(metric, chart.min)}</span>
                      )}
                    </>
                  )}
                </div>
                <div
                  className="pulse-plot"
                  onPointerDown={(e) => {
                    e.currentTarget.setPointerCapture(e.pointerId);
                    scrub(e);
                  }}
                  onPointerMove={(e) => {
                    if (e.buttons) scrub(e);
                  }}
                >
                  <svg
                    viewBox="0 0 1000 100"
                    preserveAspectRatio="none"
                    aria-hidden="true"
                  >
                    <path
                      className="pulse-gridline"
                      d="M0 6H1000 M0 50H1000 M0 94H1000"
                    />
                    <Trace chart={chart} />
                    {data.map((s, i) =>
                      s.exceptions.length ? (
                        <line
                          key={i}
                          className="pulse-mark"
                          x1={chart.points[i].x}
                          x2={chart.points[i].x}
                          y1="0"
                          y2="100"
                        />
                      ) : null,
                    )}
                    <line
                      className="pulse-cursor"
                      x1={point.x}
                      x2={point.x}
                      y1="0"
                      y2="100"
                    />
                  </svg>
                  {chart.points.map(({ x, y }, i) =>
                    y !== null &&
                    (i === index ||
                      ((!i ||
                        chart.points[i - 1].y === null ||
                        Date.parse(data[i].at) - Date.parse(data[i - 1].at) >
                          45000) &&
                        (i === data.length - 1 ||
                          chart.points[i + 1].y === null ||
                          Date.parse(data[i + 1].at) - Date.parse(data[i].at) >
                            45000))) ? (
                      <span
                        key={i}
                        aria-hidden="true"
                        className="pulse-dot"
                        style={{ left: x / 10 + "%", top: y + "%" }}
                      />
                    ) : null,
                  )}
                  <input
                    aria-label={tr(c.sampleControl)}
                    className="pulse-range"
                    type="range"
                    min="0"
                    max={data.length - 1}
                    value={index}
                    aria-valuetext={
                      date(selected.at).split(",")[0] +
                      " " +
                      time(selected.at) +
                      " " +
                      tr(c[spec.label]) +
                      " " +
                      format(metric, selected[metric]) +
                      " " +
                      descriptions(selected)
                    }
                    onChange={(e) =>
                      setSelectedAt(
                        Number(e.target.value) === data.length - 1
                          ? null
                          : data[Number(e.target.value)].at,
                      )
                    }
                  />
                </div>
              </div>
              <div className="pulse-axis" dir="ltr">
                <span>{time(data[0].at)}</span>
                <span>{tr(c.explain)}</span>
                <small>{tr(c.drag)}</small>
                <span>{time(data.at(-1)!.at)}</span>
              </div>
            </div>
            {data.length === 1 && <p className="pulse-note">{tr(c.sparse)}</p>}
            {selected.exceptions.length > 0 && (
              <p className="pulse-exception" role="status">
                {descriptions(selected)} · <a href="#health">{tr(c.health)}</a>
              </p>
            )}
            <details className="pulse-details">
              <summary>{tr(c.table)}</summary>
              <div
                className="pulse-table-wrap"
                tabIndex={0}
                role="region"
                aria-label={tr(c.table)}
              >
                <table>
                  <thead>
                    <tr>
                      <th scope="col">{tr(c.time)}</th>
                      {metrics.map((m) => (
                        <th scope="col" key={m.key}>
                          {tr(c[m.label])}
                        </th>
                      ))}
                      <th scope="col">{tr(c.exceptions)}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.map((s, i) => (
                      <tr key={`${s.at}-${i}`}>
                        <th scope="row">
                          <time dateTime={s.at} dir="ltr">
                            {date(s.at).split(",")[0]} <span>{time(s.at)}</span>
                          </time>
                        </th>
                        {metrics.map((m) => (
                          <td key={m.key}>{format(m.key, s[m.key])}</td>
                        ))}
                        <td>
                          {s.exceptions.length ? descriptions(s) : tr(c.none)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </div>
        </>
      )}
    </section>
  );
}
