import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Identity";
import { date, formatNumber, navigation, translate as t } from "./locale";
import { assistant as copy } from "./messages/assistant.en-AU";
import "./assistant.css";

type Topic = keyof typeof copy.steps;
type Answer = {
  answer: string;
  state: string;
  generated: boolean;
  provider?: string;
  model?: string;
  provider_changed?: boolean;
  references?: string[];
  destinations?: string[];
  session?: string;
  capacity?: {
    name: string;
    model?: string;
    state: string;
    observed_at: string;
    requests_remaining?: number;
  }[];
  findings?: { id: string; component: string; reason: string; state: string }[];
  incidents?: { stage: string; outcome: string; total: number }[];
  partial?: boolean;
  observation?: {
    last_sync: string;
    scans: number;
    active: number;
    state: string;
  };
};
type Turn = { question: string; response: Answer };
type Call = (name: string, args?: Record<string, unknown>) => Promise<unknown>;
type Props = {
  call: Call;
  page: string;
  demo: boolean;
  settings: () => void;
  launchHost: HTMLElement | null;
  onLaunch: () => void;
};

const targets: Partial<Record<Topic, string>> = {
  overview: ".observation",
  activity: "select[name=level]",
  health: ".ops-panel h2",
  linear: "input[name=title]",
  github: "input[name=base]",
  history: "input[name=baseline_release]",
  providers: ".ops-panel h2",
  acceptance: ".ops-panel h2",
  integrations: ".ops-panel h2",
  settings: ".preferences summary",
  wallboard: ".wall-settings summary",
};
function name(topic: Topic) {
  return t(navigation.find(([id]) => id === topic)?.[1] ?? copy.settings);
}
function localMessage(state: string) {
  switch (state) {
    case "unexpected_billing":
      return copy.billing;
    case "unrecognised":
      return copy.unrecognised;
    case "busy":
      return copy.busy;
    case "exhausted":
    case "budget_exhausted":
      return copy.exhausted;
    case "throttled":
      return copy.throttled;
    case "uncertain":
      return copy.uncertain;
    case "insufficient_evidence":
      return copy.noMatch;
    default:
      return copy.unavailable;
  }
}
function topic(value: string): value is Topic {
  return Object.prototype.hasOwnProperty.call(copy.steps, value);
}

export default function Assistant({
  call, page, demo, settings, launchHost, onLaunch,
}: Props) {
  const expanded = page.split("/")[0] === "chat";
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [walk, setWalk] = useState<Topic | null>(null);
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const feed = useRef<HTMLDivElement>(null);
  const session = useRef<string | undefined>(undefined);
  const enrolled = useRef<string | undefined>(undefined);
  const sending = useRef(false);
  const returnTo = useRef("");
  const visible = open || expanded;
  const route = page.split("/")[0];

  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport || !open || expanded) return;
    function resize() {
      if (!viewport) return;
      dialog.current?.style.setProperty(
        "--visible-height",
        viewport.height + "px",
      );
      dialog.current?.style.setProperty(
        "--visible-top",
        viewport.offsetTop + "px",
      );
    }
    resize();
    viewport.addEventListener("resize", resize);
    viewport.addEventListener("scroll", resize);
    return () => {
      viewport.removeEventListener("resize", resize);
      viewport.removeEventListener("scroll", resize);
    };
  }, [open, expanded]);
  useEffect(() => {
    if (open && !expanded) {
      if (dialog.current && !dialog.current.open) {
        dialog.current.showModal();
        if (!matchMedia("(pointer: coarse)").matches) input.current?.focus();
      }
    } else if (dialog.current?.open) {
      dialog.current.close();
      if (!walk) launcher.current?.focus({ preventScroll: true });
    }
  }, [open, expanded, walk]);
  useEffect(() => {
    if (visible && feed.current && (turns.length || pending || error))
      feed.current.scrollTop = feed.current.scrollHeight;
  }, [visible, turns, pending, error]);
  useEffect(() => {
    if (!walk) {
      setAnchor(null);
      return;
    }
    if (walk !== "settings" && route !== walk) {
      if (location.hash === "#" + walk) return;
      setWalk(null);
      return;
    }
    let el: HTMLElement | null = null;
    const host = document.createElement("div");
    let details: HTMLDetailsElement | null = null;
    function onToggle() {
      if (!details?.open) setWalk(null);
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setWalk(null);
    };
    document.addEventListener("keydown", escape);
    const id = requestAnimationFrame(() => {
      el = document.querySelector<HTMLElement>(targets[walk] ?? "#main h1");
      if (!el) el = document.querySelector<HTMLElement>("#main h1");
      if (!el) return;
      if (walk === "settings" || walk === "wallboard") {
        details = el.closest("details");
        if (details) {
          details.open = true;
          details.addEventListener("toggle", onToggle);
        }
      }
      const field = el.closest(".ops-field") ?? el;
      host.style.gridColumn = "1 / -1";
      if (walk === "settings") el.nextElementSibling?.prepend(host);
      else if (walk === "wallboard") el.after(host);
      else if (walk === "activity") {
        // Applying filters replaces the form. Keep the guide in the stable panel.
        (el.closest("form") ?? field).before(host);
      } else field.before(host);
      setAnchor(host);
      el.classList.add("uif-guided");
      if (el.tabIndex < 0) el.tabIndex = -1;
      el.focus({ preventScroll: true });
      el.scrollIntoView({ block: "center", behavior: "instant" });
    });
    return () => {
      cancelAnimationFrame(id);
      document.removeEventListener("keydown", escape);
      details?.removeEventListener("toggle", onToggle);
      host.remove();
      el?.classList.remove("uif-guided");
    };
  }, [walk, route]);

  function reset() {
    if (sending.current) return;
    session.current = undefined;
    enrolled.current = undefined;
    setText("");
    setError("");
    setTurns([]);
    input.current?.focus();
  }
  function show(key: Topic) {
    returnTo.current = page;
    setOpen(false);
    if (key === "settings") settings();
    else location.hash = key;
    setWalk(key);
  }
  async function send(question: string) {
    const q = question.trim();
    if (!q || sending.current || demo) return;
    if (new TextEncoder().encode(q).length > 4000) {
      setError(copy.tooLong);
      return;
    }
    sending.current = true;
    setPending(true);
    setError("");
    try {
      if (!enrolled.current) {
        const data = (await call("list_projects")) as {
          items?: { id: string; enrolled: boolean }[];
        };
        enrolled.current = data.items?.find((p) => p.enrolled === true)?.id;
      }
      if (!enrolled.current) {
        setError(copy.noProject);
        return;
      }
      const previous = turns.at(-1)?.response.destinations?.[0];
      const response = (await call("ask", {
        question: q,
        project: enrolled.current,
        session: session.current,
        context: previous || (topic(route) ? route : undefined),
      })) as Answer;
      if (response.state !== "unrecognised")
        session.current = response.session || undefined;
      setTurns((old) => [...old, { question: q, response }].slice(-20));
      setText("");
    } catch (failure) {
      const missing =
        failure instanceof Error &&
        "status" in failure &&
        failure.status === 404;
      setError(session.current && missing ? copy.expired : copy.failure);
    } finally {
      sending.current = false;
      setPending(false);
    }
  }
  const Heading = expanded ? "h1" : "h2";
  const body = (
    <div className="uif-assistant">
      <div className="uif-assistant-bar">
        <Heading id="assistant-title">
          <Icon name="chat" />
          {t(copy.title)}
        </Heading>
        {!demo && turns.length > 0 && (
          <button type="button" disabled={pending} onClick={reset}>
            {t(copy.clear)}
          </button>
        )}
        {!expanded && (
          <button
            className="uif-dismiss"
            aria-label={t(copy.close)}
            onClick={() => setOpen(false)}
          >
            <Icon name="close" />
          </button>
        )}
      </div>
      {demo ? (
        <p className="uif-guest-note">{t(copy.guest)}</p>
      ) : (
        <>
          <div
            ref={feed}
            className="uif-thread"
            role="log"
            aria-label={t(copy.title)}
          >
            {!turns.length && (
              <div className="uif-intro">
                <p>{t(copy.intro)}</p>
                <span>{t(copy.help)}</span>
                <div className="uif-examples">
                  {copy.suggestions.map(([id, prompt]) => (
                    <button
                      type="button"
                      key={id}
                      disabled={pending}
                      onClick={() => send(prompt)}
                    >
                      <Icon name={id} />
                      <span>{t(prompt)}</span>
                      <Icon name="next" />
                    </button>
                  ))}
                </div>
              </div>
            )}
            {turns.map(({ question, response: a }, i) => {
              const observation = a.observation;
              const refs = (a.references ?? []).filter(topic);
              const links = [
                ...new Set([...refs, ...(a.destinations ?? []).filter(topic)]),
              ];
              return (
                <article className="uif-exchange" key={i}>
                  <p className="uif-question" dir="auto">
                    {question}
                  </p>
                  <strong className="uif-byline">
                    {a.generated ? (
                      <>
                        {a.provider_changed && t(copy.switch) + " · "}
                        <bdi>{a.provider}</bdi> / <bdi>{a.model}</bdi>
                      </>
                    ) : (
                      t(copy.local)
                    )}
                  </strong>
                  <p className="uif-answer" dir="auto">
                    {a.answer}
                  </p>
                  {observation && (
                    <a
                      href="#overview"
                      className="uif-observed"
                      onClick={() => setOpen(false)}
                    >
                      {observation.state !== "current" && t(copy.stale) + " · "}
                      {t(copy.lastScan)}{" "}
                      {formatNumber.format(observation.scans)} ·{" "}
                      {date(observation.last_sync)}
                      <br />
                      {t(copy.active)} {formatNumber.format(observation.active)}
                    </a>
                  )}
                  {a.capacity && (
                    <div className="uif-local-data">
                      <strong>{t(copy.capacity)}</strong>
                      {!a.capacity.length && <span>{t(copy.unobserved)}</span>}
                      {a.capacity.map((row, n) => (
                        <a
                          href="#providers"
                          key={n}
                          onClick={() => setOpen(false)}
                        >
                          <bdi>
                            {row.name} {row.model}
                          </bdi>{" "}
                          · {row.state} · {date(row.observed_at)}
                          {typeof row.requests_remaining === "number" && (
                            <>
                              {" "}
                              · {t(copy.remaining)}{" "}
                              {formatNumber.format(row.requests_remaining)}
                            </>
                          )}
                        </a>
                      ))}
                    </div>
                  )}
                  {!!a.findings?.length && (
                    <div className="uif-local-data">
                      <strong>{t(copy.findings)}</strong>
                      {a.findings.map((row) => (
                        <a
                          key={row.id}
                          href={"#health/" + encodeURIComponent(row.id)}
                          onClick={() => setOpen(false)}
                        >
                          {row.component} · {row.reason}
                        </a>
                      ))}
                    </div>
                  )}
                  {!!a.incidents?.length && (
                    <div className="uif-local-data">
                      <strong>{t(copy.incidents)}</strong>
                      {a.incidents.map((row, n) => (
                        <a
                          href="#history"
                          key={n}
                          onClick={() => setOpen(false)}
                        >
                          {row.stage} · {row.outcome} ×{" "}
                          {formatNumber.format(row.total)}
                        </a>
                      ))}
                    </div>
                  )}
                  {a.partial && (
                    <p className="uif-fallback">{t(copy.partial)}</p>
                  )}
                  {!a.generated && (
                    <p className="uif-fallback">{t(localMessage(a.state))}</p>
                  )}
                  <div className="uif-guides">
                    {links.map((key) => (
                      <button key={key} type="button" onClick={() => show(key)}>
                        <Icon name={key} />
                        {t(copy.demo)} · {name(key)}
                        <Icon name="next" />
                      </button>
                    ))}
                  </div>
                </article>
              );
            })}
            {pending && <p role="status">{t(copy.waiting)}</p>}
            {error && <p role="alert">{t(error)}</p>}
          </div>
          <form
            className="uif-ask-form"
            onSubmit={(event) => {
              event.preventDefault();
              void send(text);
            }}
          >
            <div>
              <textarea
                ref={input}
                rows={2}
                aria-label={t(copy.prompt)}
                maxLength={4000}
                placeholder={t(copy.placeholder)}
                readOnly={pending}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (
                    e.key === "Enter" &&
                    !e.shiftKey &&
                    !e.nativeEvent.isComposing
                  ) {
                    e.preventDefault();
                    void send(text);
                  }
                }}
              />
              <button type="submit" disabled={pending || !text.trim()}>
                {t(copy.send)}
                <Icon name="next" />
              </button>
            </div>
            <small>
              <Icon name="lock" />
              <span>
                {t(copy.auto)}. {t(copy.privacy)}
              </span>
            </small>
          </form>
        </>
      )}
    </div>
  );
  return (
    <>
      {expanded ? (
        body
      ) : (
        <dialog
          ref={dialog}
          className="uif-chat-window"
          aria-labelledby="assistant-title"
          onCancel={(event) => {
            event.preventDefault();
            setOpen(false);
          }}
          onClick={(e) => {
            if (e.target === dialog.current) setOpen(false);
          }}
        >
          {body}
        </dialog>
      )}
      {walk &&
        anchor &&
        createPortal(
          <div className="uif-tour" role="region" aria-label={t(copy.demo)}>
            <span role="status">{t(copy.steps[walk])}</span>
            <button
              type="button"
              onClick={() => {
                setWalk(null);
                if (returnTo.current === "chat") location.hash = "chat";
                else if (!expanded) setOpen(true);
              }}
            >
              {t(copy.return)}
            </button>
            <button
              type="button"
              aria-label={t(copy.stop)}
              onClick={() => setWalk(null)}
            >
              <Icon name="close" />
            </button>
          </div>,
          anchor,
        )}
      {launchHost && !expanded && !walk && route !== "wallboard" && createPortal(
        <button
          ref={launcher}
          type="button"
          className="uif-ask-launch"
          aria-haspopup="dialog"
          aria-label={t(copy.title)}
          onClick={() => {
            onLaunch();
            setOpen(true);
          }}
        >
          <Icon name="chat" />
          <span className="launch-label" aria-hidden="true">{t(copy.title)}</span>
          <span className="launch-label-short" aria-hidden="true">{t(copy.send)}</span>
        </button>,
        launchHost,
      )}
    </>
  );
}
