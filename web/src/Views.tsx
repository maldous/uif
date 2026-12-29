import {date, translate, formatNumber} from "./locale"
import { useEffect, useRef, useState } from "react"
import type { FormEvent, ReactNode } from "react"
import "./views.css"

type Fields = Record<string, unknown>
type Call = (name: string, args?: Fields) => Promise<unknown>
type Row = Record<string, unknown>
type RequestState = { pending: boolean; data?: unknown; error?: string }

const initialRequest: RequestState = { pending: false }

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

function fieldCell(field: string, value: unknown) {
  if (typeof value==="string" && /^(at|last_sync|observed_at|created|expires_at|last_verified_at|reset_at)$/.test(field) && Number.isFinite(Date.parse(value))) return <time dateTime={value} title={value}>{date(value)}</time>
  if (typeof value==="number") return formatNumber.format(value)
  if ((field === "patch" || field === "content") && typeof value === "string") {
    return <pre tabIndex={0} className="ops-value ops-code"><code>{value || "Empty"}</code></pre>
  }
  if (Array.isArray(value) && value.some(entry => Object.keys(object(entry)).length)) {
    const items = rows(value)
    return <RecordTable items={items} columns={[...new Set(items.flatMap(Object.keys))]} />
  }
  return cell(value)
}

function cell(value: unknown): ReactNode {
  if (value === undefined || value === null || value === "") return "—"
  if (typeof value === "boolean") return value ? "Yes" : "No"
  if (typeof value === "string" || typeof value === "number") return value
  if (Array.isArray(value) && value.every(item => typeof item === "string")) return value.join(", ") || "—"
  return <pre className="ops-value">{JSON.stringify(value, null, 2)}</pre>
}

function stateText(error: unknown) {
  return error instanceof Error ? error.message : "The request could not be completed."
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
  if (request.pending) return <p className="ops-notice" role="status">Loading evidence…</p>
  if (request.error) return <p className="ops-error" role="alert">{request.error}</p>
  return null
}

function Panel({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return <section className="panel ops-panel">
    <div className="section-head ops-section-head"><h2>{title}</h2>{action}</div>
    {children}
  </section>
}

function FieldsList({ value }: { value: unknown }) {
  const fields = Object.entries(object(value))
  if (!fields.length) return <p className="ops-notice">No evidence was returned.</p>
  return <dl className="ops-fields">{fields.map(([key, entry]) =>
    <div key={key}><dt>{label(key)}</dt><dd>{fieldCell(key, entry)}</dd></div>,
  )}</dl>
}

function RecordTable({ items, columns, rowAction }: {
  items: Row[]
  columns: string[]
  rowAction?: (row: Row) => ReactNode
}) {
  if (!items.length) return <p className="ops-notice">No matching records.</p>
  const rowKey = (row: Row, index: number) => String(row.seq ?? row.operation ?? row.id ?? row.path ?? row.name ?? "") + ":" + index
  return <div tabIndex={0} role="region" aria-label="Scrollable evidence table" className="ops-table-wrap">
    <table className="ops-table">
      <thead><tr>{columns.map(column => <th scope="col" key={column}>{label(column)}</th>)}{rowAction && <th scope="col">Inspect</th>}</tr></thead>
      <tbody>{items.map((row, index) => <tr key={rowKey(row, index)}>
        {columns.map(column => <td key={column}>{fieldCell(column, row[column])}</td>)}
        {rowAction && <td>{rowAction(row)}</td>}
      </tr>)}</tbody>
    </table>
  </div>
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

function ReadPanel({ call, name, title }: { call: Call; name: string; title: string }) {
  const [version, refresh] = useState(0)
  const request = useRead(call, name, undefined, version)
  return <Panel title={title} action={<button className="button" onClick={() => refresh(n => n + 1)}>Refresh</button>}>
    <Results request={request} />
  </Panel>
}

function Input({ name, title, required, hint, type = "text", min, max, value }: {
  name: string; title: string; required?: boolean; hint?: string; type?: string; min?: number; max?: number; value?: string | number
}) {
  return <label className="ops-field">
    <span>{title}</span>
    <input name={name} type={type} required={required} min={min} max={max} defaultValue={value} />
    {hint && <small>{hint}</small>}
  </label>
}

function Textarea({ name, title, required }: { name: string; title: string; required?: boolean }) {
  return <label className="ops-field"><span>{title}</span><textarea rows={4} name={name} required={required} /></label>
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

function Lookup({ call, name, title, action, children, numbers }: {
  call: Call; name: string; title: string; action: string; children: ReactNode; numbers?: string[]
}) {
  const request = useRequest(call)
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void request.run(name, formFields(event.currentTarget, numbers))
  }
  return <Panel title={title}>
    <form className="ops-form" onSubmit={submit}>
      <div className="ops-grid">{children}</div>
      <button className="button" disabled={request.pending}>{action}</button>
    </form>
    <Results request={request} />
  </Panel>
}

function ProjectField({ projects }: { projects: RequestState }) {
  const items = rows(projects.data).filter(row => typeof row.id === "string")
  if (!items.length) return <Input name="project" title="Project identity" required />
  return <label className="ops-field"><span>Project</span><select name="project" required defaultValue="">
    <option value="" disabled>Choose a project</option>
    {items.map(row => <option key={String(row.id)} value={String(row.id)}>
      {String(row.name || row.id)}
    </option>)}
  </select></label>
}

function Propose({ call, name, confirm, action, children, numbers, arrays, canConfirm }: {
  call: Call; name: string; confirm: string; action: string; children?: ReactNode;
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
      <button className="button" disabled={!canConfirm || preview.pending || receipt.pending || Boolean(receipt.error)}>Preview {action}</button>
    </form>
    {!canConfirm && <p className="ops-notice">An administrator session is required to prepare and confirm this action.</p>}
    <Feedback request={preview} />
    {preview.data !== undefined && <section className="ops-review" aria-label="Proposal preview">
      <h3>Review the proposed action</h3>
      {response.preview !== undefined ? <Evidence value={response.preview} /> : <Evidence value={{
        state: response.state, detail: response.detail,
      }} />}
      {typeof response.expires_at === "string" && <p className="ops-notice">Expires <time dateTime={response.expires_at}>{response.expires_at}</time></p>}
      {confirmation && <div className="ops-confirm">
        <label><input type="checkbox" checked={acknowledged} disabled={started} onChange={event => setAcknowledged(event.target.checked)} />
          I reviewed the exact action and its target.</label>
        <button className="button ops-primary" disabled={!canConfirm || !acknowledged || started} onClick={() => void execute()}>
          Confirm {action}
        </button>
      </div>}
    </section>}
    <Results request={receipt} />
    {receipt.error && <p className="ops-notice">Check the audit receipts for the original action before preparing another.</p>}
  </div>
}

function Linear({ call, canConfirm }: { call: Call; canConfirm: boolean }) {
  const projects = useRead(call, "list_projects")
  const selected = useRequest(call)
  return <div className="ops-stack">
    <Panel title="Project inventory">
      <Feedback request={projects} />
      {projects.data !== undefined && <RecordTable items={rows(projects.data)} columns={["name", "state", "enrolled", "repository"]}
        rowAction={row => typeof row.id === "string" && <button className="button" onClick={() => void selected.run("get_project_status", { project: row.id })}>
          Status
        </button>} />}
      <Results request={selected} />
    </Panel>
    <Lookup call={call} name="get_issue_status" title="Issue evidence" action="Find issue">
      <Input name="issue" title="Issue identity" required />
    </Lookup>
    <Panel title="Compose a Linear issue">
      <Propose call={call} name="prepare_issue" confirm="submit_confirmed_issue" action="issue" canConfirm={canConfirm}
        numbers={["priority"]} arrays={["dependencies", "labels"]}>
        <ProjectField projects={projects} />
        <Input name="title" title="Title" required />
        <Textarea name="description" title="Description" required />
        <Textarea name="acceptance" title="Acceptance criteria" required />
        <Input name="priority" title="Priority" hint="1 urgent, 4 low" type="number" min={0} max={4} />
        <Input name="parent" title="Parent issue" />
        <Input name="dependencies" title="Dependencies" hint="Separate issue identities with commas." />
        <Input name="labels" title="Labels" hint="Separate labels with commas." />
        <label className="ops-field"><span>Delivery destination</span><select name="destination" defaultValue="github">
          <option value="github">GitHub</option><option value="source">Source</option>
          <option value="repository">Repository</option><option value="develop">Develop branch</option>
        </select></label>
        <Input name="qualification" title="Qualification evidence" required />
      </Propose>
    </Panel>
  </div>
}

function Source({ call }: { call: Call }) {
  return <div className="ops-stack">
    <div className="ops-split">
      <Lookup call={call} name="get_pull_request" title="Pull request" action="Find pull request" numbers={["number"]}>
        <Input name="number" title="Pull request number" type="number" min={1} required />
      </Lookup>
      <ReadPanel call={call} name="get_workflow_results" title="Workflow results" />
    </div>
    <Lookup call={call} name="inspect_diff" title="Compare revisions" action="Inspect diff">
      <Input name="base" title="Base revision" required /><Input name="head" title="Head revision" required />
    </Lookup>
    <div className="ops-split">
      <Lookup call={call} name="list_files" title="Source tree" action="List files">
        <Input name="head" title="Revision" required /><Input name="path" title="Directory" />
      </Lookup>
      <Lookup call={call} name="read_file" title="Source file" action="Read file">
        <Input name="head" title="Revision" required /><Input name="path" title="File path" required />
      </Lookup>
    </div>
    <Lookup call={call} name="get_file_history" title="File history" action="Show revisions">
      <Input name="head" title="Head revision" required /><Input name="path" title="File path" required />
    </Lookup>
    <ReadPanel call={call} name="get_deployment_evidence" title="Deployment evidence" />
  </div>
}

const eventColumns = ["seq", "at", "operation", "stage", "outcome", "level", "release"]
type Investigation = { name: string; filters: Fields }
const investigationKey = "uif-operations-investigations"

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
  const [stored, setStored] = useState(readInvestigations)
  const [storageNotice, setStorageNotice] = useState("")
  const [paused, setPaused] = useState(false)
  const [feed, setFeed] = useState<Row[]>([])
  const [stream, setStream] = useState("Connecting")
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
    setStream("Connecting")
    source.onopen = () => setStream("Connected")
    source.onerror = () => setStream("Reconnecting")
    source.onmessage = event => {
      try {
        const row = object(JSON.parse(event.data))
        const seq = Number(event.lastEventId || row.seq)
        if (!Number.isSafeInteger(seq) || seq <= (cursor.current ?? start)) return
        cursor.current = seq
        setFeed(previous => [{ ...row, seq }, ...previous].slice(0, 50))
      } catch {
        setStream("An event could not be read")
      }
    }
    source.addEventListener("gap", () => {
      source.close()
      setStream("Refresh required")
      setGap("Some activity could not be replayed. Refresh history to inspect the available records.")
    })
    source.addEventListener("unavailable", () => setStream("Event source unavailable"))
    return () => source.close()
  }, [demo, paused, gap, streamReady])

  async function recover() {
    setRecovering(true)
    try {
      const result = object(await call("search_logs", { limit: 1 }))
      if (typeof result.latest !== "number") throw new Error("The history cursor was unavailable.")
      cursor.current = result.latest
      refresh(number => number + 1)
      setGap("")
    } catch (error) {
      setGap("History refresh failed. " + stateText(error))
    } finally { setRecovering(false) }
  }

  function updateStored(next: Investigation[]) {
    setStored(next)
    try {
      sessionStorage.setItem(investigationKey, JSON.stringify(next))
      setStorageNotice("")
    } catch {
      setStorageNotice("Saved filters are available for this visit. Browser storage is unavailable.")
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
      )}>Timeline</button>}
      {typeof row.seq === "number" && (row.level === "error" || row.level === "warning") &&
        <button className="button" onClick={() => void error.run("inspect_error", { outcome: String(row.seq) })}>Error</button>}
    </div>
  }

  return <div className="ops-stack">
    <Panel title="Live activity" action={!demo && <button className="button" onClick={() => setPaused(value => !value)}>
      {paused ? "Resume live activity" : "Pause live activity"}
    </button>}>
      <p className="ops-stream" role="status"><span className={stream === "Connected" && !paused && !demo ? "ops-connected" : ""} />
        {demo ? "Demonstration · live feed disabled" : paused ? "Paused" : stream}
      </p>
      {gap && <div className="ops-error">
        <p role="alert">{gap}</p>
        <button className="button" disabled={recovering} onClick={() => void recover()}>
          {recovering ? "Refreshing history…" : "Refresh history"}
        </button>
      </div>}
      {feed.length ? <RecordTable items={feed} columns={eventColumns} rowAction={inspect} /> :
        <p className="ops-notice">New observations appear here while the feed is connected.</p>}
    </Panel>
    <Panel title="Search history" action={<button className="button" disabled={!rows(search.data).length} onClick={()=>{
      const content = rows(search.data).map(row=>JSON.stringify(Object.fromEntries(eventColumns.map(k=>[k,row[k]])))).join("\n")+"\n"
      const url = URL.createObjectURL(new Blob([content],{type:"application/x-ndjson"}))
      const link=document.createElement("a")
      link.href=url
      link.download="redacted-events.jsonl"
      link.click()
      setTimeout(()=>URL.revokeObjectURL(url),1000)
    }}>Export redacted page</button>}>
      <form className="ops-form" key={JSON.stringify({ ...filters, after: null })} onSubmit={apply}>
        <div className="ops-grid ops-grid-three">
          <Input name="query" title="Search terms" value={String(filters.query ?? "")} />
          <label className="ops-field"><span>Level</span><select name="level" defaultValue={String(filters.level ?? "")}>
            <option value="">All levels</option><option value="debug">Debug</option><option value="info">Info</option><option value="warning">Warning</option><option value="error">Error</option>
          </select></label>
          <Input name="operation" title="Operation identity" value={String(filters.operation ?? "")} />
          <Input name="stage" title="Stage" value={String(filters.stage ?? "")} />
          <Input name="outcome" title="Outcome" value={String(filters.outcome ?? "")} />
          <Input name="limit" title="Page size" type="number" min={1} max={100} value={Number(filters.limit ?? 50)} />
          <Input name="since" title="From local time" type="datetime-local" value={localInputTime(filters.since)} />
          <Input name="until" title="Before local time" type="datetime-local" value={localInputTime(filters.until)} />
        </div>
        <button className="button ops-primary" disabled={search.pending}>Search logs</button>
      </form>
      <Feedback request={search} />
      {search.data !== undefined && <>
        <RecordTable items={rows(search.data)} columns={eventColumns} rowAction={inspect} />
        {typeof next === "number" && <button className="button" onClick={() => setFilters({ ...filters, after: next })}>Next results</button>}
        {typeof filters.after === "number" && <button className="button" onClick={() => setFilters({ ...filters, after: undefined })}>First results</button>}
        {rows(object(search.data).gaps).length > 0 && <details className="ops-details">
          <summary>Recorded history gaps</summary><Evidence value={object(search.data).gaps} />
        </details>}
      </>}
    </Panel>
    {(timeline.pending || timeline.data || timeline.error) && <Panel title="Operation timeline"><Results request={timeline} /></Panel>}
    {(error.pending || error.data || error.error) && <Panel title="Error evidence"><Results request={error} /></Panel>}
    <Panel title="Saved investigations">
      <form className="ops-form ops-inline" onSubmit={save}>
        <label className="ops-field"><span>Investigation name</span><input value={investigation} onChange={event =>
          setInvestigation(event.target.value)} maxLength={80} required /></label>
        <button className="button">Save applied filters</button>
      </form>
      {storageNotice && <p className="ops-notice" role="status">{storageNotice}</p>}
      {stored.length ? <ul className="ops-investigations">{stored.map(item => <li key={item.name}>
        <button className="button" onClick={() => { setFilters(item.filters); refresh(n => n + 1) }}>{item.name}</button>
        <button className="button" aria-label={"Remove " + item.name} onClick={() => updateStored(stored.filter(entry => entry.name !== item.name))}>
          Remove
        </button>
      </li>)}</ul> : <p className="ops-notice">Save reusable filters for this browser tab.</p>}
    </Panel>
  </div>
}

function localInputTime(value: unknown) {
  if (typeof value !== "string") return ""
  const date = new Date(value)
  if (!Number.isFinite(date.valueOf())) return ""
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

function History({ call }: { call: Call }) {
  const operations = useRead(call, "list_operations")
  const timeline = useRequest(call)
  const history = useRead(call, "get_history")
  const { trends, incidents, archives, gaps, ...summary } = object(history.data)
  return <div className="ops-stack">
    <Panel title="History summary">
      <Feedback request={history} />
      {history.data !== undefined && <FieldsList value={summary} />}
    </Panel>
    {history.data !== undefined && <>
      <div className="ops-split">
        <Panel title="Recent incidents"><RecordTable items={rows(incidents)} columns={["stage", "outcome", "total"]} /></Panel>
        <Panel title="Event totals by day"><RecordTable items={rows(trends)} columns={["day", "level", "total"]} /></Panel>
      </div>
      <Panel title="History retention">
        <details className="ops-details"><summary>Recorded gaps</summary><Evidence value={gaps ?? []} /></details>
        <details className="ops-details"><summary>Archived segments</summary><Evidence value={archives ?? []} /></details>
      </Panel>
    </>}
    <Panel title="Operations">
      <Feedback request={operations} />
      {operations.data !== undefined && <RecordTable items={rows(operations.data)} columns={["operation", "issue", "stage", "attempt", "error", "retry_at"]}
        rowAction={row => typeof row.operation === "string" && <button className="button" onClick={() => void timeline.run(
          "get_operation_timeline", { operation: row.operation },
        )}>Timeline</button>} />}
      <Results request={timeline} />
    </Panel>
    <div className="ops-split">
      <Lookup title="Find an operation" call={call} name="get_operation_timeline" action="Find timeline">
        <Input name="operation" title="Operation identity" required />
      </Lookup>
      <Lookup title="Inspect an error" call={call} name="inspect_error" action="Find error">
        <Input name="outcome" title="Event sequence or outcome" required />
      </Lookup>
    </div>
  </div>
}

function Conversation({ call }: { call: Call }) {
  const projects = useRead(call, "list_projects")
  const [turns, setTurns] = useState<{ question: string; answer: unknown }[]>([])
  const [question, setQuestion] = useState("")
  const request = useRequest(call)
  const busy = useRef(false)
  const scope = useRef<{ project?: string; session?: string }>({})

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy.current) return
    const { project } = formFields(event.currentTarget)
    const text = question.trim()
    if (typeof project !== "string" || !text) return
    busy.current = true
    const session = scope.current.project === project ? scope.current.session : undefined
    try {
      const data = await request.run("ask", { project, question: text, ...(session ? { session } : {}) })
      if (data !== undefined) {
        const currentSession = object(data).session
        scope.current = { project, session: typeof currentSession === "string" ? currentSession : undefined }
        setTurns(previous => [...previous, { question: text, answer: data }].slice(-20))
        setQuestion("")
      }
    } finally { busy.current = false }
  }

  function reset() {
    request.clear()
    scope.current = {}
    setTurns([])
  }

  return <Panel title="Ask about delivery evidence" action={<button className="button" disabled={request.pending} onClick={reset}>New conversation</button>}>
    <p className="ops-notice">Each answer includes the source references returned by the selected provider.</p>
    {turns.map(({ question: prompt, answer }, index) => {
      const response = object(answer)
      return <article className="ops-turn" key={index}>
        <h3>{prompt}</h3>
        <p className="ops-answer">{typeof response.answer === "string" && response.answer ? response.answer : "No answer was returned."}</p>
        <FieldsList value={Object.fromEntries(Object.entries(response).filter(([key]) => !["answer", "references", "session"].includes(key)))} />
        <details className="ops-details" open><summary>Source references</summary><ul>{Array.isArray(response.references) && response.references.map((ref, i) => {
          const link = new Map([["get_system_status","overview"],["list_operations","history"],["get_provider_capacity","providers"],["search_logs","activity"]]).get(String(ref))
          return <li key={i}>{link ? <a href={"#"+link}>{label(String(ref))}</a> : label(String(ref))}</li>
        })}</ul></details>
      </article>
    })}
    <form className="ops-form" onSubmit={submit} onChange={event => {
      const target = event.target
      if ((target instanceof HTMLInputElement || target instanceof HTMLSelectElement) && target.name === "project" && !busy.current && scope.current.project && target.value !== scope.current.project) reset()
    }}>
      <fieldset disabled={request.pending} className="ops-grid ops-fieldset">
        <ProjectField projects={projects} />
        <label className="ops-field"><span>Question</span>
          <textarea rows={4} value={question} onChange={event => setQuestion(event.target.value)} maxLength={4000} required />
        </label>
      </fieldset>
      <button className="button ops-primary" disabled={request.pending}>Ask</button>
    </form>
    <Feedback request={request} />
  </Panel>
}

const adminActions = [
  { name: "prepare_configuration_change", confirm: "apply_confirmed_configuration", title: "Change debug duration", action: "debug duration change" },
  { name: "prepare_repair", confirm: "execute_confirmed_repair", title: "Repair an operation", action: "repair" },
  { name: "request_reconciliation", confirm: "confirm_action", title: "Reconcile an operation", action: "reconciliation" },
  { name: "pause_delivery", confirm: "confirm_action", title: "Pause delivery", action: "pause" },
  { name: "drain_delivery", confirm: "confirm_action", title: "Drain delivery", action: "drain" },
  { name: "resume_authorized_delivery", confirm: "confirm_action", title: "Resume authorised delivery", action: "resume" },
  { name: "restart_uif", confirm: "confirm_action", title: "Restart UIF", action: "restart" },
  { name: "shutdown_uif", confirm: "confirm_action", title: "Shut down UIF", action: "shutdown" },
]

function Admin({ call, canConfirm }: { call: Call; canConfirm: boolean }) {
  const [selection, setSelection] = useState(adminActions[0].name)
  const current = adminActions.find(item => item.name === selection)!
  return <div className="ops-stack">
    {canConfirm && <details className="ops-details"><summary>Administrative adapters · disconnected</summary><ReadPanel name="get_admin_catalog" call={call} title="Adapter definitions" /></details>}
    {canConfirm && <ReadPanel name="get_configuration_summary" call={call} title="Configuration summary" />}
    <Panel title="Control proposals">
      <label className="ops-field ops-control-selection"><span>Action</span>
        <select value={selection} onChange={event => setSelection(event.target.value)} disabled={!canConfirm}>
          {adminActions.map(item => <option key={item.name} value={item.name}>{item.title}</option>)}
        </select>
      </label>
      <Propose key={current.name} {...current} call={call} canConfirm={canConfirm} numbers={["debug_minutes"]}>
        {selection === "prepare_configuration_change" && <Input name="debug_minutes" title="Debug duration in minutes" hint="Use 0 to end debug logging." type="number" min={0} max={60} required />}
        {(selection === "prepare_repair" || selection === "request_reconciliation") && <Input name="operation" title="Operation identity" required />}
      </Propose>
    </Panel>
  </div>
}

function Health({call}:{call:Call}) {
  const [version,refresh]=useState(0)
  const selected=location.hash.split("/")[1]
  const report=useRead(call,"get_health_report",selected?{finding:selected}:{},version)
  const baseline=object(object(report.data).baseline)
  const comparison=String(object(report.data).comparison??"")
  const items=rows(report.data)
  const routes:Record<string,string>={get_system_status:"overview",get_history:"history",get_operation_timeline:"activity",list_operations:"history",get_health_report:"integrations"}
  return <Panel title="Service observations" action={<button className="button" onClick={()=>refresh(n=>n+1)}>Check again</button>}>
    <Feedback request={report} />
    {selected && comparison && <div className="ops-turn">
      <h3>Observation comparison</h3>
      <p role="status">{({same_condition:"Same condition observed",now_current:"Now current",insufficient_evidence:"Insufficient evidence",changed:"Condition or release changed",no_sample:"No retained sample for this finding"} as Record<string,string>)[comparison]}</p>
      {baseline.id ? <><p>Earlier sample · {String(baseline.component)} · {String(baseline.reason)}</p>
        <p>{date(baseline.first_seen)} – {date(baseline.last_seen)} · Samples {String(baseline.samples)}</p>
        <p>Release <code>{String(baseline.release)}</code></p></>:null}
      <p>Compare with the corrective issue and destination evidence. A change in health alone cannot establish what caused it.</p>
      <Lookup call={call} name="get_issue_status" title="Corrective work" action="Check progress">
        <Input name="issue" title="Linear issue identity" required />
      </Lookup>
    </div>}
    {selected && !report.pending && !report.error && !items.some(row=>row.id===selected) && <p role="status">This finding is no longer present in the current observations. Check the release and history before closing it.</p>}
    {items.map(row=><article className="ops-turn" key={String(row.id)} aria-current={row.id===selected?"true":undefined}>
      <h3>{String(row.component)} · {String(row.state)}</h3><p>{String(row.reason)}</p>
      <p>{date(row.observed_at)} · <a href={"#health/"+row.id}>Finding {String(row.id)}</a> · <a href={"#"+routes[String(row.reference)]}>Inspect evidence</a></p>
      {row.operation ? <p>Original operation {String(row.operation)} · Issue {String(row.issue)}</p>:null}
      <details><summary>Evidence and corrective work</summary><FieldsList value={row} />
        <p>Compare this observation with the destination and existing Linear work. A new corrective request needs the original finding, release, acceptance test and expected improvement.</p>
        <a href="#linear">Review Linear work</a>
      </details>
    </article>)}
  </Panel>
}

const headings: Record<string, [string, string]> = {
  health: ["Health checks","Correlate observed conditions with operational evidence."],
  linear: ["Linear", "Inspect project scope and create reviewable issue proposals."],
  github: ["GitHub", "Inspect revisions, workflow results and deployment evidence."],
  activity: ["Activity", "Follow new observations and investigate retained events."],
  providers: ["Providers", "Review recorded availability, model selection and capacity."],
  history: ["History", "Trace delivery operations, incidents and gaps in observations."],
  chat: ["Conversation", "Ask questions about the evidence available to this workspace."],
  admin: ["Administration", "Review configuration and prepare administrative actions."],
  acceptance: ["Acceptance", "Inspect qualification against the observed revision, artifact and deployment."],
  integrations: ["Integrations", "Review which authorized evidence sources are available."],
  audit: ["Audit", "Inspect administrative proposals and durable receipts."],
}

export default function Views({ page, call, role, demo = false }: { page: string; call: Call; role?: string; demo?: boolean }) {
  const canConfirm = role === "admin" && !demo
  const [title, description] = headings[page] ?? ["Page unavailable", ""]
  let content: ReactNode
  switch (page) {
    case "health": content = <Health call={call} />; break
    case "linear": content = <Linear call={call} canConfirm={canConfirm} />; break
    case "github": content = <Source call={call} />; break
    case "activity": content = <Activity call={call} demo={demo} />; break
    case "history": content = <History call={call} />; break
    case "chat": content = <Conversation call={call} />; break
    case "admin": content = <Admin call={call} canConfirm={canConfirm} />; break
    case "providers": content = <ReadPanel call={call} name="get_provider_capacity" title="Provider capacity" />; break
    case "acceptance": content = <ReadPanel call={call} name="get_acceptance" title="Acceptance evidence" />; break
    case "integrations": content = <ReadPanel call={call} name="get_integrations" title="Connected sources" />; break
    case "audit": content = canConfirm ? <ReadPanel call={call} name="get_audit_history" title="Audit receipts" /> :
      <Panel title="Audit receipts"><p className="ops-notice">An administrator session is required to view audit receipts.</p></Panel>; break
    default: content = <a href="#overview">Return to overview</a>
  }
  return <div className="ops-workbench" key={page}>
    <header className="page-title"><div><h1 dir="auto">{translate(title)}</h1>{description && <p>{description}</p>}</div></header>
    {content}
  </div>
}
