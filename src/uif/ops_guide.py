"""Public product knowledge, local evidence and approved workbench destinations.

Only questions constructed from the catalogue may go to the shared public
provider. The operator's words, source observations and IDs stay on Foo.
"""

import re
import sqlite3

_OBSERVATION_ERRORS = (
    OSError,
    RuntimeError,
    LookupError,
    sqlite3.Error,
    ValueError,
    TypeError,
)

# Key, search phrases, public help text. These keys are also the only allowed
# client navigation targets. Never accept an action or URL from a completion.
GUIDE = {
    "overview": (
        "overview status state current running happening doing today scan scans poll polling intake coordinator uptime release version active",
        "Overview shows the release, last scan, active work and latest outcomes. "
        "Compare the last scan with the observation time. Open Health checks to investigate a stale scan.",
    ),
    "health": (
        "health healthy unhealthy check checks diagnosis diagnose doctor broken incident incidents stalled stuck failing failure failures intervention attention watchdog why problem problems",
        "Open Health checks and select a finding to see its observation, evidence and earlier samples. "
        "Follow the original operation before proposing a correction. A missing sample cannot establish recovery.",
    ),
    "portfolio": (
        "portfolio repositories portfolio projects project enrolled enrolment supported inventory holds",
        "Portfolio separates enrolled projects from reference projects. Open a record to check its repository, enrolment and current holds. A listed project may have no delivery grant.",
    ),
    "linear": (
        "linear issue issues ticket tickets create submit intake proposal draft propose dependency dependencies priority acceptance criteria",
        "Linear is the only live issue intake. Choose an enrolled project, describe the outcome and acceptance criteria, then preview the issue. Preview does not create an issue or authorise delivery.",
    ),
    "github": (
        "github repository repo pull pr requests branch commit source file files diff code workflow workflows jobs build builds deployment deployments change changes",
        "GitHub shows permitted pull requests, checks and deployments. To compare code, enter the full base and head revisions under Compare revisions. A merge alone cannot prove deployment.",
    ),
    "activity": (
        "activity log logs logging tail stream events errors error exceptions diagnostics search debug filters filter trace correlation",
        "Activity shows the live journal. Pause the stream to inspect entries, filter by level or operation, then resume. Use the original operation identifier to follow related observations.",
    ),
    "providers": (
        "providers provider model models ai llm agent agents capacity quota inference tokens token limits limit exhausted exhaustion throttle throttled codex openrouter availability available cooldown reset",
        "Providers shows model and account observations when supplied. Check the observation time, remaining quota and eligibility. A listed model does not guarantee usable capacity.",
    ),
    "history": (
        "history historical trends trend previous prior comparison compare releases regressions regression timeline timelines throughput",
        "History shows recorded outcomes. Enter two distinct full release revisions to compare observations. Different sampling windows or retention gaps can affect counts.",
    ),
    "acceptance": (
        "acceptance accepted tests testing uat coverage evidence artefact artifact screenshots preview qualification sonarqube",
        "Acceptance checks evidence against repository, branch, revision, artifact and deployment. A changed target requires new evidence. Missing evidence is not a pass.",
    ),
    "integrations": (
        "integrations integration sentry connection connections connected services service external monitoring",
        "Integrations lists the available service observations. Check their age and status. An unknown observation is not proof of a service outage.",
    ),
    "wallboard": (
        "wallboard rotate rotation density fullscreen full screen monitor tv television display pause",
        "Wallboard is the continuous display. Expand Wallboard controls to pause rotation, change density or enter fullscreen. Use a labelled replay on shared screens.",
    ),
    "settings": (
        "theme dark light appearance language locale timezone zone melbourne utc settings preferences colours",
        "Open Display options in the top bar. On mobile open Display and session first. Choose system, dark or light appearance and Melbourne, UTC or local time.",
    ),
}
INTRO = (
    "UIF follows eligible Linear work from intake through implementation, checks and destination evidence. "
    "Start in Overview for current activity, Health checks for exceptions or Providers for model availability."
)
_FOLLOW = {"it", "this", "that", "there", "them", "more", "again", "next"}


def topics(text, context=None):
    words = set(re.findall(r"[a-z]+", text.lower()))
    ranked = []
    for key, (terms, _) in GUIDE.items():
        matches = words.intersection(terms.split())
        if matches:
            ranked.append((-(len(matches) + 2 * (key in words)), key))
    if ranked:
        return [key for _, key in sorted(ranked)[:3]]
    if context in GUIDE and words.intersection(_FOLLOW):
        return [context]
    if "uif" in words:
        return ["overview"]
    return []


def _observations(core, guide, answer):
    # These small projections go straight to the authorised browser. They
    # never enter a model prompt, a conversation summary or a guest asset.
    if "providers" in guide:
        rows = core.providers()["items"]
        measured = [
            row
            for row in rows
            if row.get("observed_at") and row["name"] != "UIF OpenAPI"
        ]
        measured.sort(key=lambda row: row.get("eligible") is not True)
        answer["capacity"] = [
            {
                k: row.get(k)
                for k in ("name", "model", "state", "observed_at", "requests_remaining")
            }
            for row in measured[:4]
        ]
    if "health" in guide:
        findings = core.health()["items"]
        answer["findings"] = [
            {k: row[k] for k in ("id", "component", "reason", "state")}
            for row in findings
            if row["state"] != "current"
        ][:4]
    if "activity" in guide or "history" in guide:
        summary = core.history.summary()
        answer["incidents"] = [
            {k: row[k] for k in ("stage", "outcome", "total")}
            for row in summary["incidents"][:3]
        ]


def explain(core, actor, *, question, project, session=None, route=None, context=None):
    if project != core.project["id"] or not question.strip():
        raise PermissionError()
    if len(question.encode("utf-8")) > 4000:
        raise ValueError("Question exceeds the supported length")
    keys = topics(question, context)
    guide = keys or ["overview", "health", "providers"]
    evidence = {
        "sources": [
            {"reference": key, "text": GUIDE[key][1], "visibility": "public"}
            for key in guide
        ]
    }
    # A closed vocabulary preserves the topic and intent without forwarding
    # user input, project data, account details or the contents of a finding.
    words = set(re.findall(r"[a-z]+", question.lower()))
    if words.intersection(("where", "find", "show", "open", "locate")):
        intent = "Show the shortest navigation steps for"
    elif words.intersection(("why", "stuck", "troubleshoot", "failing", "stalled")):
        intent = "Explain how to investigate problems with"
    elif words.intersection(("how", "use", "demo", "demonstrate")):
        intent = "Walk me through using"
    else:
        intent = "Explain the purpose and limits of"
    subjects = []
    for key in guide:
        terms = GUIDE[key][0].split()
        detail = [term for term in terms if term in words and term != key][:4]
        subjects.append(" ".join([key, *detail]))
    prompt = f"{intent} UIF {' and '.join(subjects)}. Use concise Australian English."
    answer = None
    browser = actor.get("human") is True and actor.get("conversation")
    if browser and keys:
        answer = core.chat.ask(
            actor=actor["conversation"],
            project=project,
            question=prompt,
            session=session,
            route=route,
            evidence=evidence,
        )
    if answer is None:
        answer = dict(
            state="unavailable" if keys else "unrecognised", session=None, references=[]
        )
    generated = answer["state"] == "answered"
    if not generated:
        answer["notice"] = answer.get("answer")
        answer["answer"] = GUIDE[guide[0]][1] if keys else INTRO
        answer["references"] = guide
    answer["destinations"] = guide
    answer["generated"] = generated
    # Bind every observation to its origin locally, never to model output.
    if any(k in ("overview", "health", "providers", "activity") for k in guide):
        try:
            status = core.status()
            answer["observation"] = {
                k: status[k]
                for k in ("scans", "last_sync", "active", "state", "release")
            }
        except _OBSERVATION_ERRORS:
            answer["partial"] = True
            answer["observation"] = None
    if browser and keys:
        try:
            _observations(core, guide, answer)
        except _OBSERVATION_ERRORS:
            # A locally unavailable observation must never lead to a retry.
            answer["partial"] = True
    return answer
