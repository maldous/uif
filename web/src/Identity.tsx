const paths: Record<string, string> = {
  overview: "M3 3h7v8H3zM14 3h7v5h-7zM3 15h7v6H3zM14 12h7v9h-7z",
  activity: "M2 12h5l3-8 4 16 3-8h5",
  portfolio: "M3 6h7l2 2h9v12H3zM3 11h18",
  health: "M12 2l8 3v6c0 5-3 8-8 11-5-3-8-6-8-11V5zM8 12l3 3 5-6",
  linear: "M3 12a9 9 0 1 1 9 9M5 6l13 13M3 11l10 10M3 16l5 5",
  github:
    "M6 8a3 3 0 1 1 0-6 3 3 0 0 1 0 6Zm0 14a3 3 0 1 1 0-6 3 3 0 0 1 0 6Zm12 0a3 3 0 1 1 0-6 3 3 0 0 1 0 6ZM6 8v8M18 16v-5q0-6-6-6m2-3-3 3 3 3",
  providers: "M4 4h16v6H4zM4 14h16v6H4zM7 7h2m-2 10h2",
  history: "M3 12a9 9 0 1 0 2-6L3 9m0-5v5h5M12 7v6l4 2",
  chat: "M4 4h16v13H9l-5 4zM8 9h8m-8 4h5",
  acceptance: "M8 4H4v17h16V4h-4M8 2h8v5H8zM8 14l3 3 5-6",
  integrations:
    "M9 15l6-6M7 11l-2 2a4 4 0 0 0 6 6l2-2m-2-10 2-2a4 4 0 0 1 6 6l-2 2",
  audit: "M5 3h10l4 4v14H5zM9 8h3m-3 4h6m-6 4h6",
  admin: "M3 7h4m4 0h10M7 5h4v4H7zM3 17h10m4 0h4m-8-2h4v4h-4z",
  wallboard: "M2 4h20v13H2zM12 17v4m-5 0h10",
  menu: "M3 6h18M3 12h18M3 18h18",
  close: "M5 5l14 14M5 19 19 5",
  next: "M6 12h12m-5-5 5 5-5 5",
  expand: "M6 9l6 6 6-6",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3",
  refresh: "M20 11a8 8 0 1 0-2 7M20 4v7h-7",
  ok: "M4 12l5 5L20 6",
  warn: "M12 2 2 21h20zM12 9v5m0 3v.3",
  unknown: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0m5 0h8",
  active: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0M12 7v5l3 2",
  user: "M5 21v-2a7 5 0 0 1 14 0v2M8 7a4 4 0 1 0 8 0 4 4 0 1 0-8 0",
};
export function Icon({ name }: { name: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="18"
      height="18"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={paths[name]} />
    </svg>
  );
}
export function Brand() {
  return (
    <a className="brand" href="#overview" aria-label="UIF Operations">
      <svg
        viewBox="0 0 36 36"
        width="34"
        height="34"
        aria-hidden="true"
        fill="none"
        strokeWidth="4.5"
      >
        <path d="M4 4v15a12 12 0 0 0 24 0v-8" stroke="currentColor" />
        <path d="M12 4v15a4 4 0 0 0 8 0V4h14" stroke="#6bddc4" />
        <path d="M26 11h8" stroke="#fa866a" />
      </svg>
      <span>
        UIF <strong>Operations</strong>
      </span>
    </a>
  );
}
export function Status({ value }: { value: unknown }) {
  const state = String(value || "Unknown");
  const kind =
    /^(current|success|available|active|done|verified|observed|enrolled|clear)$/i.test(
      state,
    )
      ? "ok"
      : /^(stale|held|attention|error|unavailable|throttled|exhausted|failed|expired|blocked)$/i.test(
            state,
          )
        ? "warn"
        : /^(unknown|disabled|unverified|not observed)$/i.test(state)
          ? "unknown"
          : "active";
  return (
    <span className={"status state-" + kind}>
      <Icon name={kind} />
      {state.replaceAll("_", " ")}
    </span>
  );
}
