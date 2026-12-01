"""Observe a Control-owned hosted start through authenticated Codex history."""

from .handoff_store import require
from .morgan_owner_start import MorganHostedAcknowledgement, MorganStartOriginal
from .quota_handoff import TOKEN, token

_MAX_PAGES = 32
_STATES = {"queued": "queued", "inProgress": "accepted", "completed": "completed"}


class ControlHostedStartPorts:
    """One Control-owned delegation and history pair for an admitted start.

    ``submit_delegation`` and ``read_thread`` are supplied by the existing
    authenticated Control owner.  They are deliberately capabilities rather
    than a generic Codex client: this module cannot select an owner, log in,
    create a thread, or recover a missing mounted platform route.

    A submit reply is not a hosted-start receipt.  The platform can accept a
    delegation before it is visible in history, so ``submit`` immediately
    performs the same exact-history observation as recovery.  Only that
    observation can return a ``MorganHostedAcknowledgement`` with the
    platform-issued run identity.
    """

    def __init__(self, *, source_thread_id, submit_delegation, read_thread):
        token(source_thread_id)
        require(callable(submit_delegation) and callable(read_thread),
                "morgan_hosted_port_unavailable")
        self._source_thread_id = source_thread_id
        self._submit_delegation = submit_delegation
        self._read_thread = read_thread

    def submit(self, original):
        """Issue the one exact delegation, then independently observe it.

        The return value from the platform submit call is intentionally
        ignored.  It may only be an enqueue response; accepting it as a run
        receipt would permit a synthetic or stale response to open the Morgan
        lifecycle.  Transport exceptions propagate to the durable reconciler,
        which preserves the original and observes rather than resubmitting.
        """
        self._submit_delegation(original.target_task_id, hosted_start_input(original))
        return self.observe(original)

    def observe(self, original):
        return observe_hosted_start(original, source_thread_id=self._source_thread_id,
                                    read_thread=self._read_thread)


def control_hosted_start_ports(*, source_thread_id, submit_delegation, read_thread):
    """Bind the existing Control owner callbacks to one hosted-start port pair."""
    return ControlHostedStartPorts(source_thread_id=source_thread_id,
                                   submit_delegation=submit_delegation,
                                   read_thread=read_thread)


def hosted_start_input(original):
    """Build the exact admitted prompt for the one original start."""
    require(type(original) is MorganStartOriginal, "morgan_hosted_original_binding")
    return (
        f"UIF Morgan hosted start {original.start_id}\n"
        f"Run uif-morgan-launcher {original.dispatch_id} --first-submission "
        "for this admitted original. Report the launcher disposition only."
    )


def _complete(value):
    return type(value) is dict and all(
        value.get(key, False) is False for key in ("truncated", "outputTruncated", "contentTruncated")
    )


def observe_hosted_start(original, *, source_thread_id, read_thread):
    """Return one exact acknowledgement or None for an unknown outcome.

    The existing owner supplies its pinned delegating thread and authenticated
    native history reader. read_thread(target, cursor) returns a decoded
    schemaVersion 1 page with complete typed user content. It must report any
    omitted or clipped typed data as truncation. It is read-only and must not
    manufacture platform metadata from message text.
    """
    token(source_thread_id)
    expected = hosted_start_input(original)
    marker = expected.partition("\n")[0]
    cursor = None
    seen = set()
    match = None
    for _ in range(_MAX_PAGES):
        try:
            result = read_thread(original.target_task_id, cursor)
        except OSError:
            return None
        if not _complete(result) or type(result.get("schemaVersion")) is not int or result["schemaVersion"] != 1:
            return None
        thread, page, turns = result.get("thread"), result.get("page"), result.get("turns")
        if (not _complete(thread) or thread.get("kind") != "codex"
                or thread.get("id") != original.target_task_id
                or not _complete(page) or page.get("order") != "newest_first"
                or type(page.get("hasMore")) is not bool or "nextCursor" not in page
                or type(turns) is not list):
            return None
        for turn in turns:
            if not _complete(turn) or type(turn.get("items")) is not list:
                return None
            for item in turn["items"]:
                if type(item) is not dict:
                    return None
                if item.get("type") != "userMessage":
                    continue
                if not _complete(item) or type(item.get("content")) is not list:
                    return None
                for content in item["content"]:
                    if not _complete(content):
                        return None
                    if "codexDelegation" not in content:
                        continue
                    delegation = content["codexDelegation"]
                    if (not _complete(delegation)
                            or type(delegation.get("sourceThreadId")) is not str
                            or type(delegation.get("input")) is not str):
                        return None
                    if delegation["sourceThreadId"] != source_thread_id:
                        continue
                    observed_input = delegation["input"]
                    if observed_input != expected:
                        if observed_input.partition("\n")[0] == marker:
                            return None
                        continue
                    turn_id, state = turn.get("id"), turn.get("status")
                    item_id = item.get("id")
                    if (match is not None or content.get("type") != "text"
                            or type(item_id) is not str or not TOKEN.fullmatch(item_id)
                            or type(turn_id) is not str or not TOKEN.fullmatch(turn_id)
                            or type(state) is not str or state not in _STATES):
                        return None
                    match = MorganHostedAcknowledgement(original, original.start_id,
                                                        turn_id, _STATES[state])
        cursor = page["nextCursor"]
        if not page["hasMore"]:
            return match if cursor is None else None
        if type(cursor) is not str or not 0 < len(cursor) <= 4096 or cursor in seen:
            return None
        seen.add(cursor)
    return None
