import { date, translate, formatNumber, retryTime } from "./locale"
import { useEffect, useId, useRef, useState } from "react"
import type { FormEvent, ReactNode } from "react"
import { viewsEnglishAU } from "./messages/views.en-AU"
import type { ViewMessage } from "./messages/views.en-AU"
import "./views.css"

type Fields = Record<string, unknown>
type Call = (name: string, args?: Fields) => Promise<unknown>
type Row = Record<string, unknown>
type RequestState = { pending: boolean; data?: unknown; error?: string }

const initialRequest: RequestState = { pending: false }

function viewText(key: ViewMessage, value?: string) {
  const message = translate(viewsEnglishAU[key])
  return value === undefined ? message : message.replace("{0}", () => value)
}

function object(value: unknown): Row {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Row : {}
}

function rows(value: unknown): Row[] {
  const source = Array.isArray(value) ? value : object(value).items
  return Array.isArray(source) ? source.map(item => Object.keys(object(item)).length ? object(item) : { value: item }) : []
}

function label(value: string) {
  return value.replace(/_/g, " ").replace(/^./, first => first.toUpperCase())
}

const evidenceLabels: Record<string, ViewMessage | undefined> = {
  attempt: "attempt", at: "at", bytes: "bytes", count: "count", created: "created", day: "day",
  debug: "debug", enrolled: "enrolled", error: "error", first_seen: "firstSeen", info: "info",
  issue: "issue", last_seen: "lastSeen", last_sync: "lastSync", level: "level",
  name: "name", observed_at: "observedAt", operation: "operation", original_operation: "originalOperation",
  outcome: "outcome", reading: "reading", reason: "reason", release: "release", repository: "repository",
  retry_at: "retryAt", samples: "samples", seq: "seq", stage: "stage", state: "state", total: "total",
  value: "value", warning: "warning",
}

function evidenceLabel(field: string) {
  const key = Object.hasOwn(evidenceLabels, field) ? evidenceLabels[field] : undefined
  return key ? viewText(key) : label(field)
}

function fieldCell(field: string, value: unknown): ReactNode {
  if (field === "retry_at") value = retryTime(value)
  if (typeof value === "string" && /^(at|last_sync|observed_at|created|expires_at|last_verified_at|reset_at|retry_at|first_seen|last_seen)$/.test(field) && Number.isFinite(Date.parse(value))) {
    return <time dir="auto" dateTime={value} title={value}>{date(value)}</time>
  }
  if ((field === "patch" || field === "content") && typeof value === "string") {
    return <pre dir="ltr" tabIndex={0} className="ops-code"><code>{value || viewText("empty")}</code></pre>
  }
  if (value === undefined || value === null || value === "") return "—"
  if (typeof value === "boolean") return viewText(value ? "yes" : "no")
  if (field === "seq" && typeof value === "number") return <bdi>{String(value)}</bdi>
  if (typeof value === "number") return formatNumber.format(value)
  if (typeof value === "string") return <bdi>{value}</bdi>
  if (Array.isArray(value)) {
    if (!value.length) return "—"
    if (value.every(entry => typeof entry === "string")) return <bdi>{value.join(", ")}</bdi>
    return <ul className="ops-value-list">{value.map((entry, index) => <li key={index}>{fieldCell(field, entry)}</li>)}</ul>
  }
  return <FieldsList value={value} nested />
}

function stateText(error: unknown) {
  return error instanceof Error ? error.message : viewText("requestFailed")
}

function useRequest(call: Call) {
  const [state, setState] = useState<RequestState>(initialRequest)
  const request = useRef(0)
  async function run(name: string, args?: Fields) {
    const current = ++request.current
    setState({ pending: true })
    try {
      const data = await call(name, args)
      if (current === request.current) setState({ pending: false, data })
      return data
    } catch (error) {
      if (current === request.current) setState({ pending: false, error: stateText(error) })
    }
  }

  function clear() {
    request.current += 1
    setState(initialRequest)
  }

  return { ...state, run, clear }
}

function useRead(call: Call, name: string, args?: Fields, version = 0) {
  const [state, setState] = useState<RequestState>({ pending: true })
  const encoded = JSON.stringify(args)
  useEffect(() => {
    let active = true
    setState({ pending: true })
    call(name, encoded ? JSON.parse(encoded) : undefined).then(
      data => { if (active) setState({ pending: false, data }) },
      error => { if (active) setState({ pending: false, error: stateText(error) }) },
    )
    return () => { active = false }
  }, [call, name, encoded, version])
  return state
}

function Feedback({ request }: { request: RequestState }) {
  if (request.pending) return <p className="ops-notice" role="status">{viewText("loadingEvidence")}</p>
  if (request.error) return <p className="ops-error" role="alert" dir="auto">{request.error}</p>
  return null
}

function Panel({ title, action, children, inline = false }: { title: ViewMessage; action?: ReactNode; children: ReactNode; inline?: boolean }) {
  const Heading = inline ? "h4" : "h2"
  return <section className={inline ? "ops-inline-section" : "ops-panel"}>
    <div className="ops-section-head"><Heading>{viewText(title)}</Heading>{action}</div>
    {children}
  </section>
}

function FieldsList({ value, nested = false }: { value: unknown; nested?: boolean }) {
  const fields = Object.entries(object(value))
  if (!fields.length) return nested ? <>—</> : <p className="ops-notice">{viewText("noEvidence")}</p>
  return <dl className={nested ? "ops-fields ops-fields-nested" : "ops-fields"}>{fields.map(([key, entry]) =>
    <div key={key}><dt>{evidenceLabel(key)}</dt><dd>{fieldCell(key, entry)}</dd></div>,
  )}</dl>
}

function RecordTable({ items, columns, rowAction }: {
  items: Row[]
  columns: string[]
  rowAction?: (row: Row) => ReactNode
}) {
  const wrap = useRef<HTMLDivElement>(null)
  const [overflow, setOverflow] = useState(false)
  useEffect(() => {
    const node = wrap.current
    if (!node) return
    const observer = new ResizeObserver(() => setOverflow(node.scrollWidth > node.clientWidth + 1))
    observer.observe(node)
    observer.observe(node.querySelector("table")!)
    return () => observer.disconnect()
  }, [items.length])
  if (!items.length) return <p className="ops-notice">{viewText("noMatchingRecords")}</p>
  const rowKey = (row: Row, index: number) => String(row.seq ?? row.operation ?? row.id ?? row.path ?? row.name ?? "") + ":" + index
  return <>
    {overflow && <p className="ops-notice">{viewText("scrollHint")}</p>}
    <div ref={wrap} tabIndex={0} role="region" aria-label={viewText("scrollableEvidenceTable")} className="ops-table-wrap">
    <table className="ops-table">
      <thead><tr>{columns.map(column => <th scope="col" key={column}>{evidenceLabel(column)}</th>)}{rowAction && <th scope="col">{viewText("inspect")}</th>}</tr></thead>
      <tbody>{items.map((row, index) => <tr key={rowKey(row, index)}>
        {columns.map(column => <td key={column}>{fieldCell(column, row[column])}</td>)}
        {rowAction && <td>{rowAction(row)}</td>}
      </tr>)}</tbody>
    </table>
  </div></>
}

function Evidence({ value }: { value: unknown }) {
  const items = rows(value)
  const { items: collected, ...meta } = object(value)
  if (Array.isArray(value) || Array.isArray(collected)) {
    const columns = [...new Set(items.flatMap(item => Object.keys(item)))]
    return <>{Object.keys(meta).length > 0 && <FieldsList value={meta} />}
      <RecordTable items={items} columns={columns} /></>
  }
  return <FieldsList value={value} />
}

function Results({ request }: { request: RequestState }) {
  return <><Feedback request={request} />{request.data !== undefined && <Evidence value={request.data} />}</>
}

function isEvidenceId(value: unknown) {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0
}

function DeploymentEvidence({ data }: { data: unknown }) {
  const { items, releases, ...metadata } = object(data)
  const revision = typeof metadata.revision === "string" && /^[0-9a-f]{40}$/.test(metadata.revision)
    ? metadata.revision : null
  const bound = metadata.state === "observed" && revision !== null &&
    typeof metadata.repository === "string" && /^[^/]+\/[^/]+$/.test(metadata.repository)
  const deployments = bound && Array.isArray(items) && items.every(item => {
    const row = object(item)
    return isEvidenceId(row.id) && (row.status_id == null || isEvidenceId(row.status_id)) &&
      row.revision === revision && typeof row.status === "string" && row.status.length > 0
  }) ? items : null
  const message = metadata.state === "invalidated" ? "deploymentChanged"
    : deployments === null ? "deploymentUnknown"
    : metadata.truncated !== false ? "deploymentPartial"
    : deployments.length === 0 ? "deploymentEmpty" : null
  return <>
    {message && <p className="ops-notice" role="status">{viewText(message)}</p>}
    {deployments && deployments.length > 0 ? <Evidence value={{ ...metadata, items: deployments }} />
      : Object.keys(metadata).length > 0 && <FieldsList value={metadata} />}
    {revision && deployments && releases !== undefined && <Panel title="releaseEvidence" inline>
      <DeploymentReleaseEvidence data={releases} revision={revision} />
    </Panel>}
  </>
}

function DeploymentReleaseEvidence({ data, revision }: { data: unknown; revision: string }) {
  const { items, ...metadata } = object(data)
  const usable = metadata.state === "observed" && Array.isArray(items) &&
    items.every(item => {
      const row = object(item)
      return isEvidenceId(row.id) && row.revision === revision
    })
  if (!usable) return <p className="ops-notice" role="status">{viewText("releaseEvidenceUnknown")}</p>
  return <>
    {metadata.truncated !== false && <p className="ops-notice" role="status">{viewText("releaseEvidencePartial")}</p>}
    {metadata.truncated === false && items.length === 0 && <p className="ops-notice" role="status">
      {viewText("releaseEvidenceEmpty")}
    </p>}
    {items.length > 0 && <Evidence value={data} />}
  </>
}

function ReadPanel({ call, name, title }: { call: Call; name: string; title: ViewMessage }) {
  const [version, refresh] = useState(0)
  const request = useRead(call, name, undefined, version)
  return <Panel title={title} action={<button className="button" onClick={() => refresh(n => n + 1)}>{viewText("refresh")}</button>}>
    {name === "get_deployment_evidence" && request.data !== undefined
      ? <DeploymentEvidence data={request.data} />
      : <Results request={request} />}
  </Panel>
}

function ProviderPanel({ call }: { call: Call }) {
  const [version, refresh] = useState(0)
  const request = useRead(call, "get_provider_capacity", undefined, version)
  const seen = new Set<string>()
  const quotas = rows(request.data).flatMap(provider =>
    (Array.isArray(provider.quotas) ? provider.quotas : []).flatMap((entry: unknown) => {
      const quota = object(entry)
      if (typeof quota.used !== "number" || !Number.isFinite(quota.used) || quota.used < 0 ||
          typeof quota.limit !== "number" || !Number.isFinite(quota.limit) || quota.limit <= 0 ||
          typeof quota.observed_at !== "string" || typeof quota.unit !== "string") return []
      const key = JSON.stringify([provider.name, provider.account_label, quota.window, quota.unit, quota.used, quota.limit, quota.observed_at, quota.reset_at])
      if (seen.has(key)) return []
      seen.add(key)
      return [{ provider, quota, used: quota.used, limit: quota.limit }]
    }),
  )
  return <Panel title="providerCapacity" action={<button className="button" onClick={() => refresh(n => n + 1)}>{viewText("refresh")}</button>}>
    {quotas.length > 0 && <section className="ops-quota-chart" aria-label={viewText("recordedQuotaUse")}>
      <h3>{viewText("recordedQuotaUse")}</h3>
      <p className="ops-notice">{viewText("quotaChartScope")}</p>
      {quotas.map(({ provider, quota, used, limit }, index) => <div className="ops-quota-row" key={index}>
        <div><strong dir="auto">{String(provider.name ?? "—")}</strong>{typeof provider.account_label === "string" && <> · <bdi>{provider.account_label}</bdi></>}</div>
        <div className="ops-quota-meta"><span><bdi>{String(quota.unit)}</bdi>{typeof quota.window === "string" && <> · <bdi>{quota.window}</bdi></>}</span>
          <span><bdi>{formatNumber.format(used)} / {formatNumber.format(limit)}</bdi></span></div>
        <div className="ops-quota-track" aria-hidden="true"><span style={{ width: `${Math.min(100, used / limit * 100)}%` }} /></div>
        <small>{viewText("observedAt")}: {fieldCell("observed_at", quota.observed_at)}</small>
      </div>)}
    </section>}
    <Results request={request} />
  </Panel>
}

function Input({ name, title, required, hint, type = "text", min, max, pattern, value }: {
  name: string; title: ViewMessage; required?: boolean; hint?: ViewMessage; type?: string;
  min?: number; max?: number; pattern?: string; value?: string | number
}) {
  const id = useId()
  const hintId = hint ? `${id}-hint` : undefined
  return <div className="ops-field">
    <label htmlFor={id}>{viewText(title)}</label>
    <input id={id} name={name} type={type} required={required} min={min} max={max} pattern={pattern} defaultValue={value} aria-describedby={hintId} />
    {hint && <small id={hintId}>{viewText(hint)}</small>}
  </div>
}

function Textarea({ name, title, required }: { name: string; title: ViewMessage; required?: boolean }) {
  return <label className="ops-field"><span>{viewText(title)}</span><textarea rows={4} name={name} required={required} /></label>
}

function formFields(form: HTMLFormElement, numbers: string[] = [], arrays: string[] = []): Fields {
  return Object.fromEntries([...new FormData(form)].flatMap<[string, unknown]>(([key, value]) => {
    const trimmed = String(value).trim()
    if (!trimmed) return []
    if (numbers.includes(key)) return [[key, Number(trimmed)]]
    if (arrays.includes(key)) return [[key, trimmed.split(",").map(item => item.trim()).filter(Boolean)]]
    return [[key, trimmed]]
  }))
}

function Lookup({ call, name, title, action, children, numbers, inline }: {
  call: Call; name: string; title: ViewMessage; action: ViewMessage; children: ReactNode; numbers?: string[]; inline?: boolean
}) {
  const request = useRequest(call)
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void request.run(name, formFields(event.currentTarget, numbers))
  }
  return <Panel title={title} inline={inline}>
    <form className="ops-form" onSubmit={submit} onChange={name === "review_uif_draft" ? request.clear : undefined}>
      <div className="ops-grid">{children}</div>
      <button className="button" disabled={request.pending}>{viewText(action)}</button>
    </form>
    <Results request={request} />
  </Panel>
}

function ProjectField({ projects }: { projects: RequestState }) {
  const items = rows(projects.data).filter(row => typeof row.id === "string")
  if (!items.length) return <Input name="project" title="projectIdentity" required />
  return <label className="ops-field"><span>{viewText("project")}</span><select name="project" required defaultValue="">
    <option value="" disabled>{viewText("chooseAProject")}</option>
    {items.map(row => <option key={String(row.id)} value={String(row.id)}>
      {String(row.name || row.id)}
    </option>)}
  </select></label>
}

function Propose({ call, name, confirm, previewLabel, confirmLabel, children, numbers, arrays, canConfirm }: {
  call: Call; name: string; confirm: string; previewLabel: ViewMessage; confirmLabel: ViewMessage; children?: ReactNode;
  numbers?: string[]; arrays?: string[]; canConfirm: boolean
}) {
  const preview = useRequest(call)
  const receipt = useRequest(call)
  const inFlight = useRef(false)
  const preparing = useRef(false)
  const used = useRef(false)
  const [acknowledged, setAcknowledged] = useState(false)
  const [started, setStarted] = useState(false)
  const response = object(preview.data)
  const confirmation = typeof response.confirmation === "string" ? response.confirmation : undefined

  async function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canConfirm || inFlight.current || preparing.current || receipt.error) return
    preparing.current = true
    setAcknowledged(false)
    setStarted(false)
    used.current = false
    receipt.clear()
    try { await preview.run(name, formFields(event.currentTarget, numbers, arrays)) }
    finally { preparing.current = false }
  }

  async function execute() {
    if (!canConfirm || !confirmation || !acknowledged || inFlight.current || used.current) return
    inFlight.current = true
    used.current = true
    setStarted(true)
    try { await receipt.run(confirm, { confirmation }) }
    finally { inFlight.current = false }
  }

  return <div className="ops-proposal">
    <form className="ops-form" onSubmit={prepare} onChange={() => {
      if (preview.data || preview.pending) preview.clear()
      setAcknowledged(false)
    }}>
      {children && <div className="ops-grid">{children}</div>}
      <button className="button" disabled={!canConfirm || preview.pending || receipt.pending || Boolean(receipt.error)}>{viewText(previewLabel)}</button>
    </form>
    {!canConfirm && <p className="ops-notice">{viewText("proposalAdminRequired")}</p>}
    <Feedback request={preview} />
    {preview.data !== undefined && <section className="ops-review" aria-label={viewText("proposalPreview")}>
      <h3>{viewText("reviewTheProposedAction")}</h3>
      {response.preview !== undefined ? <Evidence value={response.preview} /> : <Evidence value={{
        state: response.state, detail: response.detail,
      }} />}
      {typeof response.expires_at === "string" && <p className="ops-notice">{viewText("expires")} {fieldCell("expires_at", response.expires_at)}</p>}
      {confirmation && <div className="ops-confirm">
        <label><input type="checkbox" checked={acknowledged} disabled={started} onChange={event => setAcknowledged(event.target.checked)} />
          {viewText("confirmReviewedTarget")}</label>
        <button className="button ops-primary" disabled={!canConfirm || !acknowledged || started} onClick={() => void execute()}>
          {viewText(confirmLabel)}
        </button>
      </div>}
    </section>}
    <Results request={receipt} />
    {receipt.error && <p className="ops-notice">{viewText("checkOriginalAuditReceipt")}</p>}
  </div>
}

function Linear({ call, canConfirm }: { call: Call; canConfirm: boolean }) {
  const projects = useRead(call, "list_projects")
  const selected = useRequest(call)
  return <div className="ops-stack">
    <Panel title="projectInventory">
      <Feedback request={projects} />
      {projects.data !== undefined && <RecordTable items={rows(projects.data)} columns={["name", "state", "enrolled", "repository"]}
        rowAction={row => typeof row.id === "string" && <button className="button" onClick={() => void selected.run("get_project_status", { project: row.id })}>
          {viewText("status")}
        </button>} />}
      <Results request={selected} />
    </Panel>
    <Lookup call={call} name="get_issue_status" title="issueEvidence" action="findIssue">
      <Input name="issue" title="issueIdentity" hint="issueIdentityHelp" required />
    </Lookup>
    <Panel title="composeALinearIssue">
      <Propose call={call} name="prepare_issue" confirm="submit_confirmed_issue" previewLabel="previewIssue" confirmLabel="confirmIssue" canConfirm={canConfirm}
        numbers={["priority"]} arrays={["dependencies", "labels"]}>
        <ProjectField projects={projects} />
        <Input name="title" title="title" required />
        <Textarea name="description" title="description" required />
        <Textarea name="acceptance" title="acceptanceCriteria" required />
        <Input name="priority" title="priority" hint="priorityHelp" type="number" min={0} max={4} />
        <Input name="parent" title="parentIssue" />
        <Input name="dependencies" title="dependencies" hint="dependenciesHelp" />
        <Input name="labels" title="labels" hint="labelsHelp" />
        <label className="ops-field"><span>{viewText("deliveryDestination")}</span><select name="destination" defaultValue="github">
          <option value="github">{viewText("github")}</option><option value="source">{viewText("source")}</option>
          <option value="repository">{viewText("repository")}</option><option value="develop">{viewText("developBranch")}</option>
        </select></label>
        <Input name="qualification" title="qualificationEvidence" required />
      </Propose>
    </Panel>
  </div>
}

function Source({ call }: { call: Call }) {
  return <div className="ops-stack">
    <div className="ops-split">
      <Lookup call={call} name="get_pull_request" title="pullRequest" action="findPullRequest" numbers={["number"]}>
        <Input name="number" title="pullRequestNumber" type="number" min={1} required />
      </Lookup>
      <ReadPanel call={call} name="get_workflow_results" title="workflowResults" />
    </div>
    <Lookup call={call} name="inspect_diff" title="compareRevisions" action="inspectDiff">
      <Input name="base" title="baseRevision" required /><Input name="head" title="headRevision" required />
    </Lookup>
    <div className="ops-split">
      <Lookup call={call} name="list_files" title="sourceTree" action="listFiles">
        <Input name="head" title="revision" required /><Input name="path" title="directory" />
      </Lookup>
      <Lookup call={call} name="read_file" title="sourceFile" action="readFile">
        <Input name="head" title="revision" required /><Input name="path" title="filePath" required />
      </Lookup>
    </div>
    <Lookup call={call} name="get_file_history" title="fileHistory" action="showRevisions">
      <Input name="head" title="headRevision" required /><Input name="path" title="filePath" required />
    </Lookup>
    <ReadPanel call={call} name="get_deployment_evidence" title="deploymentEvidence" />
  </div>
}

const eventColumns = ["seq", "at", "operation", "stage", "outcome", "level", "release"]
type Investigation = { name: string; filters: Fields }
const investigationKey = "uif-operations-investigations"

export function clearInvestigations() {
  try { sessionStorage.removeItem(investigationKey) } catch { /* Storage may be disabled. */ }
}

function readInvestigations(): Investigation[] {
  try {
    const stored: unknown = JSON.parse(sessionStorage.getItem(investigationKey) ?? "[]")
    return Array.isArray(stored) ? stored.filter(entry => typeof entry?.name === "string" && entry?.filters) : []
  } catch {
    return []
  }
}

function Activity({ call, demo }: { call: Call; demo: boolean }) {
  const [filters, setFilters] = useState<Fields>({ limit: 50 })
  const [version, refresh] = useState(0)
  const [investigation, setInvestigation] = useState("")
  const [stored, setStored] = useState<Investigation[]>(() => demo ? [] : readInvestigations())
  const [storageUnavailable, setStorageUnavailable] = useState(false)
  const [paused, setPaused] = useState(false)
  const [feed, setFeed] = useState<Row[]>([])
  const [stream, setStream] = useState<ViewMessage>("connecting")
  const [gap, setGap] = useState("")
  const [streamReady, setStreamReady] = useState(false)
  const [recovering, setRecovering] = useState(false)
  const cursor = useRef<number | undefined>(undefined)
  const search = useRead(call, "search_logs", filters, version)
  const error = useRequest(call)
  const timeline = useRequest(call)
  const latest = object(search.data).latest
  const next = object(search.data).next_after
  useEffect(() => {
    if (!streamReady && !gap && !search.pending) {
      cursor.current = typeof latest === "number" ? latest : 0
      setStreamReady(true)
    }
  }, [latest, search.pending, streamReady, gap])

  useEffect(() => {
    if (demo || paused || gap || !streamReady || typeof EventSource === "undefined") return
    const start = cursor.current ?? 0
    const source = new EventSource("/api/v1/events?after=" + encodeURIComponent(start))
    setStream("connecting")
    source.onopen = () => setStream("connected")
    source.onerror = () => setStream("reconnecting")
    source.onmessage = event => {
      try {
        const row = object(JSON.parse(event.data))
        const seq = Number(event.lastEventId || row.seq)
        if (!Number.isSafeInteger(seq) || seq <= (cursor.current ?? start)) return
        cursor.current = seq
        setFeed(previous => [{ ...row, seq }, ...previous].slice(0, 50))
      } catch {
        setStream("eventUnreadable")
      }
    }
    source.addEventListener("gap", () => {
      source.close()
      setStream("refreshRequired")
      setGap(viewText("activityReplayGap"))
    })
    source.addEventListener("unavailable", () => setStream("eventSourceUnavailable"))
    return () => source.close()
  }, [demo, paused, gap, streamReady])

  async function recover() {
    setRecovering(true)
    try {
      const result = object(await call("search_logs", { limit: 1 }))
      if (typeof result.latest !== "number") throw new Error(viewText("historyCursorUnavailable"))
      cursor.current = result.latest
      refresh(number => number + 1)
      setGap("")
    } catch (error) {
      setGap(viewText("historyRefreshFailed", stateText(error)))
    } finally { setRecovering(false) }
  }

  function updateStored(next: Investigation[]) {
    setStored(next)
    if (demo) return
    try {
      sessionStorage.setItem(investigationKey, JSON.stringify(next))
      setStorageUnavailable(false)
    } catch {
      setStorageUnavailable(true)
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = investigation.trim()
    if (!name) return
    const { after: _offset, ...applied } = filters
    updateStored([{ name, filters: applied }, ...stored.filter(item => item.name !== name)].slice(0, 20))
    setInvestigation("")
  }

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const next = formFields(event.currentTarget, ["limit", "after"])
    for (const name of ["since", "until"]) {
      const localDate = next[name]
      if (typeof localDate === "string") {
        const parsed = new Date(localDate)
        if (Number.isFinite(parsed.getTime())) next[name] = parsed.toISOString()
        else delete next[name]
      }
    }
    setFilters(next)
    refresh(number => number + 1)
  }

  function inspect(row: Row) {
    return <div className="ops-row-actions">
      {typeof row.operation === "string" && <button className="button" onClick={() => void timeline.run(
        "get_operation_timeline", { operation: row.operation },
      )}>{viewText("timeline")}</button>}
      {typeof row.seq === "number" && (row.level === "error" || row.level === "warning") &&
        <button className="button" onClick={() => void error.run("inspect_error", { outcome: String(row.seq) })}>{viewText("error")}</button>}
    </div>
  }

  return <div className="ops-stack">
    <Panel title="liveActivity" action={!demo && <button className="button" onClick={() => setPaused(value => !value)}>
      {viewText(paused ? "resumeLiveActivity" : "pauseLiveActivity")}
    </button>}>
      <p className="ops-stream" role="status"><span className={stream === "connected" && !paused && !demo ? "ops-connected" : ""} />
        {viewText(demo ? "demoFeedDisabled" : paused ? "paused" : stream)}
      </p>
      {gap && <div className="ops-error">
        <p role="alert">{gap}</p>
        <button className="button" disabled={recovering} onClick={() => void recover()}>
          {viewText(recovering ? "refreshingHistory" : "refreshHistory")}
        </button>
      </div>}
      {feed.length ? <RecordTable items={feed} columns={eventColumns} rowAction={inspect} /> :
        <p className="ops-notice">{viewText("liveFeedEmpty")}</p>}
    </Panel>
    <Panel title="searchHistory" action={<button className="button" disabled={!rows(search.data).length} onClick={()=>{
      const content = rows(search.data).map(row=>JSON.stringify(Object.fromEntries(eventColumns.map(k=>[k,row[k]])))).join("\n")+"\n"
      const url = URL.createObjectURL(new Blob([content],{type:"application/x-ndjson"}))
      const link=document.createElement("a")
      link.href=url
      link.download="redacted-events.jsonl"
      link.click()
      setTimeout(()=>URL.revokeObjectURL(url),1000)
    }}>{viewText("exportRedactedPage")}</button>}>
      <form className="ops-form" key={JSON.stringify({ ...filters, after: null })} onSubmit={apply}>
        <div className="ops-grid ops-grid-three">
          <Input name="query" title="searchTerms" value={String(filters.query ?? "")} />
          <label className="ops-field"><span>{viewText("level")}</span><select name="level" defaultValue={String(filters.level ?? "")}>
            <option value="">{viewText("allLevels")}</option><option value="debug">{viewText("debug")}</option><option value="info">{viewText("info")}</option><option value="warning">{viewText("warning")}</option><option value="error">{viewText("error")}</option>
          </select></label>
        </div>
        <details className="ops-details ops-filter-details" open={Boolean(filters.operation || filters.stage || filters.outcome || filters.since || filters.until || (filters.limit && filters.limit !== 50))}>
          <summary>{viewText("moreFilters")}</summary>
          <div className="ops-grid ops-grid-three">
            <Input name="operation" title="operationIdentity" hint="operationIdentityHelp" value={String(filters.operation ?? "")} />
            <Input name="stage" title="stage" value={String(filters.stage ?? "")} />
            <Input name="outcome" title="outcome" value={String(filters.outcome ?? "")} />
            <Input name="limit" title="pageSize" type="number" min={1} max={100} value={Number(filters.limit ?? 50)} />
            <Input name="since" title="fromLocalTime" type="datetime-local" value={localInputTime(filters.since)} />
            <Input name="until" title="beforeLocalTime" type="datetime-local" value={localInputTime(filters.until)} />
          </div>
        </details>
        <button className="button ops-primary" disabled={search.pending}>{viewText("searchLogs")}</button>
      </form>
      <Feedback request={search} />
      {search.data !== undefined && <>
        <RecordTable items={rows(search.data)} columns={eventColumns} rowAction={inspect} />
        {typeof next === "number" && <button className="button" onClick={() => setFilters({ ...filters, after: next })}>{viewText("nextResults")}</button>}
        {typeof filters.after === "number" && <button className="button" onClick={() => setFilters({ ...filters, after: undefined })}>{viewText("firstResults")}</button>}
        {rows(object(search.data).gaps).length > 0 && <details className="ops-details">
          <summary>{viewText("recordedHistoryGaps")}</summary><Evidence value={object(search.data).gaps} />
        </details>}
      </>}
    </Panel>
    {(timeline.pending || timeline.data || timeline.error) && <Panel title="operationTimeline"><Results request={timeline} /></Panel>}
    {(error.pending || error.data || error.error) && <Panel title="errorEvidence"><Results request={error} /></Panel>}
    <Panel title="savedInvestigations">
      <form className="ops-form ops-inline" onSubmit={save}>
        <label className="ops-field"><span>{viewText("investigationName")}</span><input value={investigation} onChange={event =>
          setInvestigation(event.target.value)} maxLength={80} required /></label>
        <button className="button">{viewText("saveAppliedFilters")}</button>
      </form>
      {storageUnavailable && <p className="ops-notice" role="status">{viewText("savedFiltersUnavailable")}</p>}
      {stored.length ? <ul className="ops-investigations">{stored.map(item => <li key={item.name}>
        <button className="button" onClick={() => { setFilters(item.filters); refresh(n => n + 1) }}>{item.name}</button>
        <button className="button" aria-label={viewText("removeInvestigation", item.name)} onClick={() => updateStored(stored.filter(entry => entry.name !== item.name))}>
          {viewText("remove")}
        </button>
      </li>)}</ul> : <p className="ops-notice">{viewText(demo ? "demoFiltersHelp" : "savedFiltersHelp")}</p>}
    </Panel>
  </div>
}

function localInputTime(value: unknown) {
  if (typeof value !== "string") return ""
  const date = new Date(value)
  if (!Number.isFinite(date.valueOf())) return ""
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

function ReleaseEvidence({ title, value }: { title: ViewMessage; value: unknown }) {
  const { release, first_seen, last_seen, total, levels, incidents } = object(value)
  const groups = rows(incidents)
  return <section>
    <h3>{viewText(title)}</h3>
    <FieldsList value={{ release, ...(typeof total === "number" && { first_seen, last_seen, total, ...object(levels) }) }} />
    {typeof total !== "number" && <p className="ops-notice">{viewText("releaseUnobserved")}</p>}
    {groups.length > 0 && <>
      <h4>{viewText("releaseIncidents")}</h4>
      <RecordTable items={groups} columns={["level", "stage", "outcome", "total"]} />
    </>}
  </section>
}

function ReleaseComparison({ call, demo }: { call: Call; demo: boolean }) {
  const comparison = useRequest(call)
  const [sameRelease, setSameRelease] = useState(false)
  const { baseline, candidate } = object(comparison.data)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = formFields(event.currentTarget)
    if (fields.baseline_release === fields.candidate_release) {
      comparison.clear()
      setSameRelease(true)
      return
    }
    void comparison.run("compare_history_releases", fields)
  }

  return <Panel title="compareRecordedReleases">
    {demo ? <p className="ops-notice">{viewText("releaseComparisonDemo")}</p> : <>
      <p className="ops-notice">{viewText("releaseComparisonScope")}</p>
      <p className="ops-notice"><a href="#activity">{viewText("findReleaseInActivity")}</a></p>
      <form className="ops-form" onSubmit={submit} onChange={() => setSameRelease(false)}>
        <div className="ops-grid">
          <Input name="baseline_release" title="baselineRelease" hint="releaseRevisionHelp" pattern="[0-9a-f]{40}" required />
          <Input name="candidate_release" title="candidateRelease" hint="releaseRevisionHelp" pattern="[0-9a-f]{40}" required />
        </div>
        <button className="button ops-primary" disabled={comparison.pending}>{viewText("compareReleases")}</button>
      </form>
      {sameRelease && <p className="ops-error" role="alert">{viewText("compareDistinctReleases")}</p>}
      <Feedback request={comparison} />
      {comparison.data !== undefined && <div>
        <p className="ops-notice" role="status">{viewText("releaseComparisonReady")}</p>
        <div className="ops-split">
          <ReleaseEvidence title="baselineRelease" value={baseline} />
          <ReleaseEvidence title="candidateRelease" value={candidate} />
        </div>
      </div>}
    </>}
  </Panel>
}

function HistoryTrend({ value }: { value: unknown }) {
  const [picked, select] = useState("")
  const grouped = new Map<string, { total: number; errors: number }>()
  for (const row of rows(value)) {
    if (typeof row.day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(row.day) ||
        typeof row.total !== "number" || !Number.isFinite(row.total) || row.total < 0 || typeof row.level !== "string") continue
    const day = grouped.get(row.day) ?? { total: 0, errors: 0 }
    day.total += row.total
    if (row.level === "error") day.errors += row.total
    grouped.set(row.day, day)
  }
  const days = [...grouped].sort(([a], [b]) => a.localeCompare(b))
  if (!days.length) return null
  const max = Math.max(1, ...days.map(([, counts]) => counts.total))
  const [day, values] = days.find(([key]) => key === picked) ?? days[days.length - 1]
  return <figure className="ops-history-chart">
    <figcaption>{viewText("historyChartCaption")}</figcaption>
    <p className="ops-chart-key"><span>{viewText("reportedEvents")}</span><span>{viewText("errorEvents")}</span></p>
    <div className="ops-chart-bars">
      {days.map(([key, counts]) => <button type="button" key={key} className="ops-chart-column"
        aria-label={`${key} · ${viewText("reportedEvents")} ${formatNumber.format(counts.total - counts.errors)} · ${viewText("errorEvents")} ${formatNumber.format(counts.errors)}`}
        aria-pressed={key === day} onClick={() => select(key)}>
        <span className="ops-chart-bar" style={{ height: `${(counts.total / max) * 100}%` }}>
          <span className="ops-chart-error" style={{ height: `${counts.total ? (counts.errors / counts.total) * 100 : 0}%` }} />
        </span>
      </button>)}
    </div>
    <div aria-live="polite" className="ops-chart-readout"><bdi>{day} UTC</bdi> · {viewText("reportedEvents")} {formatNumber.format(values.total - values.errors)} · <span>{viewText("errorEvents")} {formatNumber.format(values.errors)}</span></div>
    <div className="ops-chart-range"><span><bdi>{days[0][0]}</bdi></span><span><bdi>{days[days.length - 1][0]}</bdi></span></div>
    <p className="ops-notice">{viewText("historyChartScope")}</p>
  </figure>
}

function readGapCursor(value: unknown) {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : null
}

function GapHistory({ call, initial }: { call: Call; initial: Row }) {
  const [gaps, setGaps] = useState(() => rows(initial.gaps))
  const [cursor, setCursor] = useState(() => readGapCursor(initial.next_before_gap))
  const request = useRequest(async (name, args) => {
    const page = object(await call(name, args))
    const older = rows(page.gaps)
    const next = readGapCursor(page.next_before_gap)
    let previous = readGapCursor(args?.before_gap)
    if (previous === null) throw new Error(viewText("gapPageUnavailable"))
    for (const gap of older) {
      const seq = readGapCursor(gap.seq)
      if (seq === null || seq >= previous) throw new Error(viewText("gapPageUnavailable"))
      previous = seq
    }
    if (!Array.isArray(page.gaps) || (page.next_before_gap !== null && (!older.length || next !== previous))) {
      throw new Error(viewText("gapPageUnavailable"))
    }
    setGaps(current => [...current, ...older])
    setCursor(next)
  })
  const total = typeof initial.gap_total === "number" && Number.isSafeInteger(initial.gap_total) && initial.gap_total >= 0
    ? initial.gap_total
    : null
  const count = formatNumber.format(gaps.length)
  const status = total === null ? "gapTotalUnavailable"
    : cursor !== null ? "gapPagePartial"
    : gaps.length !== total || (initial.next_before_gap !== null && readGapCursor(initial.next_before_gap) === null) ? "gapPageIncomplete"
    : "gapPageComplete"
  const totalCount = total === null ? "" : formatNumber.format(total)

  return <details className="ops-details ops-disclosure">
    <summary>{viewText("recordedGaps")}</summary>
    <p className="ops-notice" role="status">{viewText(status, count).replace("{1}", () => totalCount)}</p>
    <Feedback request={request} />
    {cursor !== null && <button className="button" type="button" disabled={request.pending}
      onClick={() => void request.run("get_history", { before_gap: cursor })}>{viewText("loadOlderGaps")}</button>}
    <RecordTable items={gaps.map(gap => {
      const classification = gap.classification === "intentionally_excluded" ? "gapIntentionallyExcluded"
        : gap.classification === "missing" ? "gapMissing"
        : "gapUnknown"
      return { ...gap, classification: viewText(classification) }
    })} columns={["seq", "first", "last", "kind", "classification"]} />
  </details>
}

function History({ call, demo }: { call: Call; demo: boolean }) {
  const operations = useRead(call, "list_operations")
  const timeline = useRequest(call)
  const history = useRead(call, "get_history")
  const { trends, incidents, telemetry, telemetry_exceptions, archives, gaps, gap_total, next_before_gap, archive_state, archive_stats, disk, retention_days, ...summary } = object(history.data)
  return <div className="ops-stack">
    {history.data !== undefined && <div className="ops-split">
        <Panel title="eventTotalsByDay"><HistoryTrend value={trends} /><details className="ops-details ops-disclosure"><summary>{viewText("dailyEvidenceTable")}</summary><RecordTable items={rows(trends)} columns={["day", "level", "total"]} /></details></Panel>
      <div className="ops-stack">
        <Panel title="recentIncidents"><RecordTable items={rows(incidents)} columns={["stage", "outcome", "total"]} /></Panel>
        <Panel title="flaggedSamples">
          {Array.isArray(telemetry_exceptions) ? <>
            <p className="ops-notice">{viewText("sampleScope")}</p>
            {telemetry_exceptions.length > 0 && <details className="ops-details ops-disclosure">
              <summary>{viewText("sampleList")} · {formatNumber.format(telemetry_exceptions.length)}</summary>
              <RecordTable items={rows(telemetry_exceptions)} columns={["at","exceptions","poll_age_s","disk_free_bytes","rss_bytes","cpu_pct"]} />
            </details>}
            {!telemetry_exceptions.length && <p>{viewText("noRecordedFlags")}</p>}
          </> : <p>{viewText("noMetricEvidence")}</p>}
        </Panel>
      </div>
    </div>}
    <Panel title="operations">
      <Feedback request={operations} />
      {operations.data !== undefined && <RecordTable items={rows(operations.data)} columns={["operation", "issue", "stage", "attempt", "error", "retry_at"]}
        rowAction={row => typeof row.operation === "string" && <button className="button" onClick={() => void timeline.run(
          "get_operation_timeline", { operation: row.operation },
        )}>{viewText("timeline")}</button>} />}
    </Panel>
    {(timeline.pending || timeline.data !== undefined || timeline.error) && <Panel title="operationTimeline"><Results request={timeline} /></Panel>}
    <div className="ops-split">
      <Lookup title="findAnOperation" call={call} name="get_operation_timeline" action="findTimeline">
        <Input name="operation" title="operationIdentity" hint="operationIdentityHelp" required />
      </Lookup>
      <Lookup title="inspectAnError" call={call} name="inspect_error" action="findError">
        <Input name="outcome" title="eventSequenceOrOutcome" hint="errorOutcomeHelp" required />
      </Lookup>
    </div>
    <ReleaseComparison call={call} demo={demo} />
    <Panel title="historySummary">
      <Feedback request={history} />
      {history.data !== undefined && <FieldsList value={summary} />}
    </Panel>
    {history.data !== undefined && <>
      <Panel title="historyRetention">
        <details className="ops-details ops-disclosure"><summary>{viewText("retentionDetails")}</summary><FieldsList value={{ retention_days, archive_state, archive_stats, disk }} /></details>
        <GapHistory call={call} initial={{ gaps, gap_total, next_before_gap }} />
        <details className="ops-details ops-disclosure"><summary>{viewText("archivedSegments")}</summary><Evidence value={archives ?? []} /></details>
      </Panel>
    </>}
  </div>
}

const adminActions: { name: string; confirm: string; title: ViewMessage; previewLabel: ViewMessage; confirmLabel: ViewMessage }[] = [
  { name: "prepare_configuration_change", confirm: "apply_confirmed_configuration", title: "changeDebugDuration", previewLabel: "previewDebugDurationChange", confirmLabel: "confirmDebugDurationChange" },
  { name: "prepare_repair", confirm: "execute_confirmed_repair", title: "repairAnOperation", previewLabel: "previewRepair", confirmLabel: "confirmRepair" },
  { name: "request_reconciliation", confirm: "confirm_action", title: "reconcileAnOperation", previewLabel: "previewReconciliation", confirmLabel: "confirmReconciliation" },
  { name: "pause_delivery", confirm: "confirm_action", title: "pauseDelivery", previewLabel: "previewPause", confirmLabel: "confirmPause" },
  { name: "drain_delivery", confirm: "confirm_action", title: "drainDelivery", previewLabel: "previewDrain", confirmLabel: "confirmDrain" },
  { name: "resume_authorized_delivery", confirm: "confirm_action", title: "resumeAuthorisedDelivery", previewLabel: "previewResume", confirmLabel: "confirmResume" },
  { name: "restart_uif", confirm: "confirm_action", title: "restartUif", previewLabel: "previewRestart", confirmLabel: "confirmRestart" },
  { name: "shutdown_uif", confirm: "confirm_action", title: "shutDownUif", previewLabel: "previewShutdown", confirmLabel: "confirmShutdown" },
]

function AdminCatalogue({ call }: { call: Call }) {
  const [version, refresh] = useState(0)
  const request = useRead(call, "get_admin_catalog", undefined, version)
  const adapters = rows(request.data)
  return <Panel title="administrativeAdaptersDisconnected">
    <details className="ops-details ops-disclosure">
      <summary>{viewText("adapterDefinitions")}</summary>
      <button className="button" onClick={() => refresh(n => n + 1)}>{viewText("refresh")}</button>
      <Feedback request={request} />
      {request.data !== undefined && !adapters.length && <p className="ops-notice">{viewText("noMatchingRecords")}</p>}
      {adapters.map(({ capability, owner, ...definition }, index) =>
        <details className="ops-details ops-disclosure ops-adapter" key={String(capability ?? index)}>
          <summary>
            <span>{typeof capability === "string" ? label(capability) : viewText("adapter")}</span>
            {typeof owner === "string" && <bdi>{owner}</bdi>}
          </summary>
          <FieldsList value={{ capability, owner, ...definition }} />
        </details>,
      )}
    </details>
  </Panel>
}

function Admin({ call, canConfirm }: { call: Call; canConfirm: boolean }) {
  const [selection, setSelection] = useState(adminActions[0].name)
  const current = adminActions.find(item => item.name === selection)!
  return <div className="ops-stack">
    <Panel title="controlProposals">
      <label className="ops-field ops-control-selection"><span>{viewText("action")}</span>
        <select value={selection} onChange={event => setSelection(event.target.value)} disabled={!canConfirm}>
          {adminActions.map(item => <option key={item.name} value={item.name}>{viewText(item.title)}</option>)}
        </select>
      </label>
      <Propose key={current.name} {...current} call={call} canConfirm={canConfirm} numbers={["debug_minutes"]}>
        {selection === "prepare_configuration_change" && <Input name="debug_minutes" title="debugDurationInMinutes" hint="debugDurationHelp" type="number" min={0} max={60} required />}
        {(selection === "prepare_repair" || selection === "request_reconciliation") && <Input name="operation" title="operationIdentity" hint="operationIdentityHelp" required />}
      </Propose>
    </Panel>
    {canConfirm && <ReadPanel name="get_configuration_summary" call={call} title="configurationSummary" />}
    {canConfirm && <Lookup call={call} name="review_uif_draft" title="reviewUifDraft" action="inspectDraft">
      <Textarea name="document" title="draftDocument" required />
      <p className="ops-notice">{viewText("draftNotice")}</p>
    </Lookup>}
    {canConfirm && <AdminCatalogue call={call} />}
  </div>
}

const healthComparisons: Record<string, ViewMessage> = {
  same_condition: "sameConditionObserved",
  now_current: "nowCurrent",
  insufficient_evidence: "insufficientEvidence",
  changed: "conditionOrReleaseChanged",
  no_sample: "noRetainedSample",
}

const healthEvidenceRoutes: Record<string, string> = {
  get_system_status: "overview",
  get_history: "history",
  get_operation_timeline: "activity",
  list_operations: "history",
  get_health_report: "integrations",
}

function Health({ call }: { call: Call }) {
  const [version, refresh] = useState(0)
  const selected = location.hash.split("/")[1]
  const report = useRead(call, "get_health_report", selected ? { finding: selected } : {}, version)
  const { baseline: earlier, comparison, incidents, investigation } = object(report.data)
  const baseline = object(earlier)
  const items = rows(report.data)
  const incidentRows = rows(incidents)
  const detail = object(investigation)
  const incident = object(detail.incident)
  return <Panel title="serviceObservations" action={<button className="button" onClick={() => refresh(n => n + 1)}>{viewText("checkAgain")}</button>}>
    <Feedback request={report} />
    {incidentRows.length > 0 && <section className="ops-comparison">
      <h3>{viewText("openIncidents")}</h3>
      <ul>{incidentRows.map(row => typeof row.id === "string" &&
        <li key={row.id}><a href={"#health/" + row.id}>
          {String(row.component ?? viewText("service"))} · {String(row.outcome ?? viewText("unknown"))}
        </a> <bdi>{row.id}</bdi></li>)}</ul>
      {object(incidents).truncated === true && <p role="status">{viewText("incidentListLimited")}</p>}
    </section>}
    {typeof incident.id === "string" && <section className="ops-comparison">
      <h3>{viewText("incidentInvestigation")}</h3>
      <FieldsList value={incident} />
      <FieldsList value={{ ...object(detail.scope), ...object(detail.investigation), ...object(detail.corrective_action) }} />
      <FieldsList value={object(detail.evidence)} />
    </section>}
    {selected && typeof comparison === "string" && <section className="ops-comparison">
      <h3>{viewText("observationComparison")}</h3>
      <p role="status"><strong>{viewText(Object.hasOwn(healthComparisons, comparison) ? healthComparisons[comparison] : "comparisonUnavailable")}</strong></p>
      {typeof baseline.id === "string" && <FieldsList value={{
        earlier_sample: baseline.component,
        reason: baseline.reason,
        first_seen: baseline.first_seen,
        last_seen: baseline.last_seen,
        samples: baseline.samples,
        release: baseline.release,
      }} />}
      <p>{viewText("comparisonEvidenceHelp")}</p>
      <Lookup call={call} name="get_issue_status" title="correctiveWork" action="checkProgress" inline>
        <Input name="issue" title="linearIssueIdentity" hint="correctiveIssueIdentityHelp" required />
      </Lookup>
    </section>}
    {selected && report.data !== undefined && !incident.id && !items.some(row => row.id === selected) && <p role="status">
      {viewText("findingMissing")}
    </p>}
    {report.data !== undefined && !items.length && <p className="ops-notice">{viewText("noServiceObservations")}</p>}
    <div className="ops-findings">
      {items.map((row, index) => {
        const { id, component, state, reason, observed_at, reference, operation, issue } = row
        const route = typeof reference === "string" ? healthEvidenceRoutes[reference] : undefined
        const tone = state === "attention" || state === "current" ? state : "unknown"
        const stateLabel = tone === "unknown" && typeof state === "string" && state !== "unknown" ? state : viewText(tone)
        return <article className="ops-finding" key={String(id ?? index)} aria-current={selected && id === selected ? "true" : undefined}>
          <header className="ops-finding-head">
            <h3 dir="auto">{String(component ?? viewText("service"))}</h3>
            <span className="ops-state" data-state={tone}>{stateLabel}</span>
          </header>
          {typeof reason === "string" && <p dir="auto">{reason}</p>}
          <div className="ops-finding-meta">
            {typeof observed_at === "string" ? fieldCell("observed_at", observed_at) : date(observed_at)}
            {typeof id === "string" && <a href={"#health/" + id}>{viewText("finding")} <bdi>{id}</bdi></a>}
            {route && <a href={"#" + route}>{viewText("inspectEvidence")}</a>}
          </div>
          {typeof operation === "string" && <FieldsList value={{ original_operation: operation, issue }} />}
          <details className="ops-details">
            <summary>{viewText("evidenceAndCorrectiveWork")}</summary>
            <FieldsList value={row} />
            <p>{viewText("findingCorrectiveWorkHelp")}</p>
            <a href="#linear">{viewText("reviewLinearWork")}</a>
          </details>
        </article>
      })}
    </div>
  </Panel>
}

const headings: Record<string, [ViewMessage, ViewMessage]> = {
  health: ["healthChecks", "healthDescription"],
  linear: ["linear", "linearDescription"],
  github: ["github", "githubDescription"],
  activity: ["activity", "activityDescription"],
  providers: ["providers", "providersDescription"],
  history: ["history", "historyDescription"],
  chat: ["conversation", "conversationDescription"],
  admin: ["administration", "administrationDescription"],
  acceptance: ["acceptance", "acceptanceDescription"],
  integrations: ["integrations", "integrationsDescription"],
  audit: ["audit", "auditDescription"],
}

export default function Views({ page, call, role, demo = false }: { page: string; call: Call; role?: string; demo?: boolean }) {
  const canConfirm = role === "admin" && !demo
  const [title, description] = headings[page] ?? ["pageUnavailable"]
  let content: ReactNode
  switch (page) {
    case "health": content = <Health call={call} />; break
    case "linear": content = <Linear call={call} canConfirm={canConfirm} />; break
    case "github": content = <Source call={call} />; break
    case "activity": content = <Activity call={call} demo={demo} />; break
    case "history": content = <History call={call} demo={demo} />; break
    case "admin": content = <Admin call={call} canConfirm={canConfirm} />; break
    case "providers": content = <ProviderPanel call={call} />; break
    case "acceptance": content = <ReadPanel call={call} name="get_acceptance" title="acceptanceEvidence" />; break
    case "integrations": content = <ReadPanel call={call} name="get_integrations" title="connectedSources" />; break
    case "audit": content = canConfirm ? <ReadPanel call={call} name="get_audit_history" title="auditReceipts" /> :
      <Panel title="auditReceipts"><p className="ops-notice">{viewText("auditAdminRequired")}</p></Panel>; break
    default: content = <a href="#overview">{viewText("returnToOverview")}</a>
  }
  return <div className="ops-workbench" key={page}>
    <header className="page-title"><div><h1 dir="auto">{viewText(title)}</h1>{description && <p>{viewText(description)}</p>}</div></header>
    {content}
  </div>
}
