"""Protected launch binding for the native Stokowski controller."""

import asyncio
from collections import OrderedDict
from contextlib import ExitStack, asynccontextmanager, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from functools import wraps
from hashlib import sha256
from inspect import getclosurevars, getsource, iscoroutinefunction
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import time
from weakref import WeakKeyDictionary

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, decode, digest, require
from ..quota_handoff import token
from ..stokowski_diagnostics import diagnostic_scope, record_diagnostic
from ..stokowski_scan_diagnostics import record_skip
from ..stokowski_foo_retirement_fence import FILE_ENV, PIN_ENV, shared_retirement_fence
from .account_admission import FreeRoute
from .budget import BudgetRefused, PAID_ACCOUNT, PROJECTS, ProjectAccountRouter
from .client import MODEL, WorkersAIClient
from .intake import READY_STATES, intake_profile, intake_stages
from .managed_codex import managed_turn_timeout
from .native import NativeTurnBinding, install_native_runner
from .review import prepare_review
from .review_preparation import prepare_review_binding
from .turn import Attempt


def _native_source_prompt(prompt, head, branch, review_binding=None):
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('Workers AI requires a scoped owner prompt')
    prompt += ('\nController-verified current worktree source: '
               + json.dumps({'head': head, 'branch': branch})
               + '. Use this source identity for current observations. '
                 'Treat other source identities in issue history as provenance.\n')
    if review_binding is not None:
        prompt += '\nNative review binding for the admitted candidate: ' + json.dumps(review_binding)
    return prompt


@dataclass
class _RecipientDispatch:
    owner: object
    issue: object
    record: dict
    claim: object
    attempt: object = None
    started: bool = False
    stage: str = 'assess'


def _handoff_stock_dispatch_reservation(owner, issue_id, previous, reservation, release):
    """Give a reservation to exactly the task registered by this dispatch.

    A failed dispatcher may not leave the next issue blocked.  Conversely, a
    task that was not registered for this owner/issue cannot release the
    reservation belonging to the actual registered task.
    """
    current = owner.running.get(issue_id)
    task = owner._tasks.get(issue_id)
    if current is None or current is previous or not isinstance(task, asyncio.Task):
        release(reservation)
        return False
    task.add_done_callback(lambda _done: release(reservation))
    return True


@contextmanager
def _native_retirement_admission():
    # Classify only a failure to enter the fence as a retirement hold. The
    # selected dispatch still owns the meaning of holds raised inside it.
    with ExitStack() as acquired:
        try:
            acquired.enter_context(shared_retirement_fence())
        except Hold as error:
            if error.args != ('foo_retirement_fence_busy',):
                raise
            yield False
        else:
            yield True


_retirement_fence_edges = WeakKeyDictionary()


def _retirement_fence_edge_lock():
    """Serialize blocking successor reads on one Native event loop only."""
    loop = asyncio.get_running_loop()
    lock = _retirement_fence_edges.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _retirement_fence_edges[loop] = lock
    return lock


async def _retirement_fence_edge(call, *args):
    # This excludes only the synchronous before/after reader call. The fenced
    # Native coroutine is outside this lock and may yield to discovery.
    async with _retirement_fence_edge_lock():
        return await asyncio.to_thread(call, *args)


async def _await_retirement_fence_edge(call, *args):
    """Complete an edge after cancellation so an entered fence cannot leak."""
    task = asyncio.create_task(_retirement_fence_edge(call, *args))
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    return task.result(), cancelled


@asynccontextmanager
async def _await_native_retirement_admission():
    """Hold the exact retirement fence without blocking Native's event loop.

    ``guard_send`` performs the authenticated successor reads on entry and
    exit.  Those reads can wait for Native while a guarded asynchronous effect
    is already on Native's loop.  Run only the synchronous context-manager
    edges on a worker thread.  The yielded operation stays on its original
    Native task while the same context, file descriptor and before/after pair
    remain live.
    """
    context = _native_retirement_admission()
    admitted, cancelled = await _await_retirement_fence_edge(context.__enter__)
    if cancelled:
        await _await_retirement_fence_edge(context.__exit__, None, None, None)
        raise asyncio.CancelledError
    try:
        yield admitted
    except BaseException as error:
        suppressed, _ = await _await_retirement_fence_edge(
            context.__exit__, type(error), error, error.__traceback__)
        if suppressed:
            return
        raise
    else:
        _, cancelled = await _await_retirement_fence_edge(context.__exit__, None, None, None)
        if cancelled:
            raise asyncio.CancelledError


def _observe_scheduler_pickup(owner, issue, attempt, origin, started):
    """Only the exact Author task created by the scheduler can report pickup."""
    try:
        if (origin is not None and origin[0] is owner and origin[1] is issue
                and owner.running.get(issue.id) is attempt
                and owner._tasks.get(issue.id) is asyncio.current_task()):
            with diagnostic_scope(issue, origin[2], assignment=True):
                record_diagnostic("native", "handoff", "observed", "scheduler_author_pickup", started)
    except Exception:
        pass


def _observe_author_exit(attempt, started):
    """Observe the first outcome before Core can overwrite it during settlement."""
    status = getattr(attempt, "status", None)
    no_start = getattr(attempt, "native_author_no_start", None)
    error = getattr(attempt, "error", None)
    if status == "failed":
        reason = {"no-route": "author_exit_no_route",
                  "confirmed-not-invoked": "author_exit_not_invoked"}.get(
                      no_start if type(no_start) is str else None)
        if reason is None:
            reason = {"on_stage_enter hook failed for state investigate": "author_exit_stage_hook",
                      "before_run hook failed": "author_exit_before_run",
                      "Original dispatch input/state changed before worker prologue":
                          "author_exit_input_changed"}.get(
                              error if type(error) is str else None, "author_exit_failed")
        record_diagnostic("author", "handoff", "hold", reason, started)
    elif status in ("input-held", "canceled", "succeeded"):
        outcome, reason = {"input-held": ("hold", "author_exit_input_held"),
                           "canceled": ("cancelled", "author_exit_cancelled"),
                           "succeeded": ("observed", "author_exit_succeeded")}[status]
        record_diagnostic("author", "handoff", outcome, reason, started)


def _guard_native_effect(operation, *, held=None, wait=False, settlement=False):
    @wraps(operation)
    async def guarded(*args, **kwargs):
        while True:
            entered = False
            started = time.monotonic()
            try:
                async with _await_native_retirement_admission() as admitted:
                    if admitted:
                        # Once the guarded operation begins, its own exact
                        # original/reconciliation path owns every refusal.
                        entered = True
                        return await operation(*args, **kwargs)
            except Hold as error:
                if not settlement or entered:
                    raise
                # An admission-reader refusal occurred before the settlement
                # operation began. Preserve the existing retained task and
                # let its normal retry/reconciliation path decide next work.
                reason = ("settlement_guard_invalid_json"
                          if error.args == ("invalid_json",)
                          else "settlement_guard_held")
                record_diagnostic("native", "settlement", "hold", reason, started)
                return held
            if not wait:
                return held
            # A dispatched gate already owns a registered task. Keep that
            # exact gate parked until the brief retirement section is over.
            await asyncio.sleep(0.1)

    if settlement:
        @wraps(operation)
        async def scoped(*args, **kwargs):
            issue = args[1] if len(args) > 1 else kwargs.get("issue")
            attempt = args[2] if len(args) > 2 else kwargs.get("attempt")
            with diagnostic_scope(issue, attempt):
                return await guarded(*args, **kwargs)
        return scoped
    return guarded


# The authenticated Native owner changes only the manager pause flag before
# successor admission. Its synchronous, single-use check cannot admit a tick,
# a toggle, a dispatch, or any other writer under the retirement lock.
_isolated_resume_check = ContextVar('isolated_resume_check', default=None)


def _guard_native_resume(operation, *, toggle=False):
    @wraps(operation)
    def guarded(manager, project, *args, **kwargs):
        check = _isolated_resume_check.get()
        if check is not None and not toggle and project == 'UIF' and not args and not kwargs:
            if check(manager, guarded) is not True:
                raise Hold('foo_isolation_resume_transition')
            return operation(manager, project)
        with _native_retirement_admission() as admitted:
            if admitted:
                return operation(manager, project, *args, **kwargs)
        if toggle:
            # Preserve an operator's pause during maintenance. A toggle of
            # an already paused project would reopen admission and must wait.
            if manager.is_paused(project):
                return True
            return operation(manager, project, *args, **kwargs)
        return False

    return guarded


def _install_native_retirement_admission(owner_type, *, guard_reconcile=False):
    original_dispatch = owner_type._dispatch
    original_claim_slot = getattr(owner_type, '_claim_slot', None)
    original_retry = getattr(owner_type, '_handle_retry', None)
    @wraps(original_dispatch)
    def dispatch(owner, issue, attempt_num=None):
        with _native_retirement_admission() as admitted:
            if admitted:
                return original_dispatch(owner, issue, attempt_num)
        # Core reserves synchronously before invoking this boundary. Release
        # only that provisional slot, never another task's existing custody.
        task = owner._tasks.get(issue.id)
        if issue.id not in owner.running and (task is None or task.done()):
            owner._release_slot(issue.id)
        return None

    owner_type._dispatch = dispatch
    if callable(original_claim_slot):
        @wraps(original_claim_slot)
        def claim_slot(owner, issue_id):
            with _native_retirement_admission() as admitted:
                return admitted and original_claim_slot(owner, issue_id)

        owner_type._claim_slot = claim_slot
    if callable(original_retry):
        @wraps(original_retry)
        async def handle_retry(owner, issue_id, expected=None):
            with _native_retirement_admission() as admitted:
                if admitted:
                    # Core can retire or replace the row before it requests
                    # a slot. Fence the read and its synchronous decision.
                    return await original_retry(owner, issue_id, expected)
            entry = owner.retry_attempts.get(issue_id)
            if entry is not None and (expected is None or expected is entry):
                # Match Core's delay for a temporarily unavailable read. Keep
                # the original retry's context, attempt and claim.
                loop = asyncio.get_running_loop()
                timer = owner._retry_timers.get(issue_id)
                if timer is not None:
                    timer.cancel()
                entry.due_at_ms = time.monotonic() * 1000 + 10_000
                owner._retry_timers[issue_id] = loop.call_later(
                    10, lambda: loop.create_task(owner._handle_retry(issue_id, entry)))
            return None

        owner_type._handle_retry = handle_retry

    effects = ('_resume_settlement', '_handle_gate_responses', '_evict_terminal_gates',
               '_rebuild_gates_from_linear', '_refresh_management_holds', '_enter_gate',
               '_resolve_current_state')
    if guard_reconcile:
        effects += ('_reconcile',)
    for name in effects:
        operation = getattr(owner_type, name, None)
        if iscoroutinefunction(operation):
            wait = name in ('_enter_gate', '_resolve_current_state')
            setattr(owner_type, name, _guard_native_effect(operation, held=False, wait=wait,
                          settlement=name == "_resume_settlement"))


_RECIPIENT_NATIVE_REVISIONS = {
    '59b063610dea19c18b736d3949607712f4c3ad0d8187c9956e5d6019b29d0352': {
        'dispatch': 'da63ce2fe67723fe9e362cd8eb9c4eed5d69b7267ffffc42e625228c2392cc29',
        'worker': '47a49c4930cf8a0faf670b6def7326f4f0982de7b8f9b548045899753a0c6482',
        'reconcile': 'd6b4da1c014f6442e8805b7f82834c356696697490a60908a7fbabccfbd7af2d',
        'workspace': '9ddb0ad8a1d5d43b54663aab14351fb70b07b13ffd6c76af99016fc6c7d28936',
        'runner': '2492210a8d43cae9b2e0ebae256f8d37298fc75c0f2c65c3fdbd66a925c6b351',
    },
    'c0cb850a62e91822ea5c4bca2904b3782b7b10b9e1ab81de41ed564e29e2f269': {
        'dispatch': '0885c5a562759eeffdb949b1c2eb9b38e9605abdf7096cfb40c90bbc56ef364f',
        'worker': 'b6c9c49653e93e2f8d326b614d4837bbf22893b3ee34ffc33c2a608212a41f97',
        'reconcile': '1c153aa2f8b1729e550ce0918e741f7a803f30e2c2fc13d06ea01c70a213ea1f',
        'workspace': '8db7d055654335ee3019298f9841cf36470d56d58dacb6f726f6744f3c6cfe48',
        'runner': '18d16b424192e5e6c8689c7909311fb6bb89197e3603021d981f4a7a5d19e3f7',
    },
}


def _recipient_native_prologue(orchestration, dispatch, worker, authority):
    """Qualify the native prologue and the reconciliation it relies on."""
    native = orchestration.Orchestrator
    reconcile = getattr(native, '_reconcile', None)
    terminal = getattr(native, '_observe_terminal', None)
    original_reconcile = getattr(reconcile, '__wrapped__', None)
    workspace = getattr(orchestration, 'ensure_workspace', None)
    globals_ = getattr(workspace, '__globals__', {})
    result = globals_.get('WorkspaceResult')
    reviewed = (
        (terminal, '7a4d04b5824ea78596adc52a2eb9ada05aa9b05c464fba47fc59c5ba642672e9'),
        (workspace, '647eacc835b9c1b2698c6990cc3168ef35db379a1263f969ea1f02192f80c6be'),
        (result, '336dbd12bfcdc495bf9e7840f6a738ba8a64f88a5a2008c229b2cff5e8fbf9b3'),
    )
    if any(getattr(value, '__globals__', None) is not vars(orchestration)
           for value in (dispatch, worker, original_reconcile, terminal)):
        return None
    try:
        # The same native file also guards retained workspaces at startup
        # and at terminal transitions, outside the running worker.
        source = Path(worker.__code__.co_filename)
        revision = _RECIPIENT_NATIVE_REVISIONS.get(sha256(source.read_bytes()).hexdigest())
        if source != Path(orchestration.__file__) or revision is None:
            return None
        workspace_source = Path(workspace.__code__.co_filename)
        if (workspace_source != source.with_name('workspace.py')
                or sha256(workspace_source.read_bytes()).hexdigest() != revision['workspace']
                or sha256(source.with_name('runner.py').read_bytes()).hexdigest() != revision['runner']):
            return None
        reviewed = ((dispatch, revision['dispatch']), (worker, revision['worker']),
                    (original_reconcile, revision['reconcile']), *reviewed)
        # getsource(function) unwraps decorators. Review the actual composition
        # shim and verify its closed-over native callable before unwrapping it.
        if (sha256(getsource(reconcile.__code__).encode()).hexdigest()
                != '2e3d003b006b5259e9ee6793c3815cfdaf665768003863e6060c64347d085ba3'
                or getclosurevars(reconcile).nonlocals != {
                    'composition': authority, 'orchestration': orchestration,
                    'original_reconcile': original_reconcile,
                }):
            return None
        if all(not hasattr(value, '__wrapped__') and sha256(getsource(value).encode()).hexdigest() == pin
               for value, pin in reviewed):
            return workspace, result, reconcile, terminal
    except (AttributeError, OSError, TypeError, ValueError):
        pass
    return None


def _idle_notify(message):
    address = os.environ.get('NOTIFY_SOCKET')
    if address:
        if address.startswith('@'):
            address = '\0' + address[1:]
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
                notify.settimeout(0.1)
                notify.sendto(message.encode(), address)
        except OSError:
            pass  # The same hold is also recorded in the service journal.


def wait_for_normal_authority(verify):
    """Keep the commissioned process online; retry only its read-only challenge."""
    reported = False
    while verify() is not True:
        if not reported:
            status = 'Stokowski blocked: authority_unavailable; admissions and effects closed'
            print(status, flush=True)
            _idle_notify(f'STATUS={status}')
            reported = True
        time.sleep(5)
    if reported:
        _idle_notify('STATUS=Stokowski authority reachable; checking normal admission')


def serve_supervised_idle(reason):
    """Keep the guarded service PID alive without constructing a scheduler."""
    if reason not in ('free_route_unavailable', 'free_quota_unavailable'):
        raise ValueError('Unknown stopped idle reason')
    return _serve_idle(f'Stokowski idle: {reason}; admissions and effects closed')


_COMMISSIONED_IDLE_POLL_SECONDS = 5


def no_route_provider_discovery():
    """Installed diagnostic descriptors only; never fabricate a sender/reader."""
    from ..codex_metadata_bridge import describe_codex_metadata
    from ..provider_discovery import MetadataAdapter
    from ..provider_candidates import join_candidate_diagnostics
    return NormalProviderDiscovery((), clock=time.time, interval=20, timeout=8,
        diagnostics=join_candidate_diagnostics((
            MetadataAdapter('codex-app-server', None, describe_codex_metadata),)))


def serve_commissioned_no_route_idle(verify, *, provider_discovery=None):
    """Supervise the mounted authority and diagnostic roster without dispatch."""
    discovery = no_route_provider_discovery() if provider_discovery is None else provider_discovery
    if type(discovery) is not NormalProviderDiscovery or discovery.adapters:
        raise ValueError('Expected installed diagnostic-only provider discovery')
    return _serve_idle('Stokowski commissioned idle: free_route_unavailable; '
                       'verified mounted route required; admissions and effects closed', verify=verify,
                       provider_discovery=discovery)


def _serve_idle(status, *, verify=None, provider_discovery=None):
    async def wait_for_stop():
        loop = asyncio.get_running_loop()
        stopped = asyncio.Event()
        signals = (signal.SIGTERM, signal.SIGINT)
        for sig in signals:
            loop.add_signal_handler(sig, stopped.set)
        last_roster = None
        def report_roster():
            nonlocal last_roster
            if provider_discovery is not None:
                # Bounded status only: do not log account observations or treat
                # a diagnostic projection as route admission.
                from ..provider_candidates import diagnostic_status
                roster = diagnostic_status(provider_discovery.roster())
                if roster != last_roster:
                    print(f'Stokowski provider roster: {roster}', flush=True)
                    last_roster = roster
        try:
            print(status, flush=True)
            report_roster()
            _idle_notify(f'READY=1\nSTATUS={status}')
            if verify is None:
                await stopped.wait()
            else:
                last_status = status
                while not stopped.is_set():
                    try:
                        await asyncio.wait_for(stopped.wait(), _COMMISSIONED_IDLE_POLL_SECONDS)
                    except TimeoutError:
                        report_roster()
                        mounted = await asyncio.to_thread(verify)
                        current = (status if mounted is True else
                                   'Stokowski blocked: authority_unavailable; admissions and effects closed')
                        if current != last_status and not stopped.is_set():
                            print(current, flush=True)
                            _idle_notify(f'STATUS={current}')
                            last_status = current
            _idle_notify('STOPPING=1\nSTATUS=Stokowski idle shutdown')
            print('Stokowski idle shutdown', flush=True)
        finally:
            for sig in signals:
                loop.remove_signal_handler(sig)

    async def supervise():
        if provider_discovery is None:
            return await wait_for_stop()
        return await provider_discovery.run(wait_for_stop)
    asyncio.run(supervise())


def _protected_json(path: Path):
    for part in (*path.parents, path):
        info = part.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or stat.S_ISLNK(info.st_mode):
            raise ValueError('Workers AI owner policy must be root-controlled')
    return json.loads(path.read_text())


def _codex_is_ready(attested_until, now):
    if not isinstance(attested_until, str) or not attested_until.endswith('Z'):
        return False
    try:
        expiry = datetime.fromisoformat(attested_until[:-1] + '+00:00')
    except ValueError:
        return False
    return expiry > now and shutil.which('codex') is not None


async def _start_with_shutdown(owner, start):
    """Connect service signals to native stop and await its drain."""
    loop = asyncio.get_running_loop()
    stop_requested = asyncio.Event()
    installed_signals = []
    tasks = []
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop_requested.set)
            installed_signals.append(sig)
        startup = asyncio.create_task(start(owner))
        tasks.append(startup)
        request = asyncio.create_task(stop_requested.wait())
        tasks.append(request)
        done, _ = await asyncio.wait((startup, request), return_when=asyncio.FIRST_COMPLETED)
        if request in done and not startup.done():
            await owner.stop()
        return await startup
    finally:
        try:
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            for sig in reversed(installed_signals):
                loop.remove_signal_handler(sig)


from ..provider_discovery import NormalProviderDiscovery


def native_project_configuration(scheduler, policy_projects):
    """Read the configured roster without starting or pausing any owner."""
    policy_projects = frozenset(policy_projects)
    if scheduler.config is None:
        return {'workflow': 'unavailable', 'projects': {}}
    workflow = {project.name: project for project in scheduler.config.projects}
    return {'workflow': 'loaded', 'projects': {
        name: ('workflow_unconfigured' if name not in workflow else
               'paused' if workflow[name].paused or scheduler.pool.is_paused(name) else
               'policy_disabled' if name not in policy_projects else 'configured')
        for name in sorted(workflow.keys() | policy_projects)
    }}


@dataclass(frozen=True)
class OrdinaryAdmissionCandidate:
    """A hint to the enrolled owner, not approval or workspace authority."""

    project: str
    issue_id: str
    scope_sha256: str

    def __post_init__(self):
        token(self.project)
        require(type(self.issue_id) is str and re.fullmatch(
            r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', self.issue_id),
            'authority_ordinary_candidate_identity')
        pinned_sha(self.scope_sha256)


def configure(runner, orchestration, publication, *, policy: Path, database: Path,
              read_account_recovery=None, read_account_usage=None,
              open_fenced_connection=None, allows_native_dispatch=None, authority_lifecycle=None,
              provider_discovery=None, ordinary_owner_admission=None, assess_only=False,
              author_admission=None, bind_author_dispatch=None, settle_author_dispatch=None,
              continue_author_dispatch=None, allow_assess_admission=False,
              normal_delivery_ready=None, fresh_issue_selection=None, publication_completed=None):
    """Bind existing native ports from the protected launch composition.

    The optional asynchronous ordinary-admission port selects the enrolled
    owner action out of process; it must honor its original journal and
    transport deadline. The worker has no owner credentials and consumes
    only the protected native admission record, never the port's response.
    In explicit Assess-only mode, Native still owns pause and capacity. New
    ordinary dispatch is masked and existing retry timers retain their rows.
    """
    if provider_discovery is not None and type(provider_discovery) is not NormalProviderDiscovery:
        raise ValueError('Expected installed normal provider discovery')
    if read_account_recovery is not None and not callable(read_account_recovery):
        raise ValueError('Expected a Workers AI account recovery reader')
    config = _protected_json(policy)
    mode = config.get('provider_mode', 'cloudflare')
    if mode not in {'cloudflare', 'codex', 'both'}:
        raise ValueError('Unknown Stokowski provider mode')
    managed_only = authority_lifecycle is not None and mode == 'codex'
    if (type(assess_only) is not bool or (assess_only and (
            not managed_only or not callable(getattr(authority_lifecycle, 'assess_only_admission', None))))):
        raise ValueError('Assess-only mode requires the protected Native admission reader')
    if (type(allow_assess_admission) is not bool or allow_assess_admission and (
            not managed_only or not callable(getattr(authority_lifecycle, 'assess_only_admission', None)))):
        raise ValueError('Normal Assess requires the protected Native admission reader')
    author_ports = (author_admission, bind_author_dispatch, settle_author_dispatch)
    protect_author_settlement = all(
        iscoroutinefunction(getattr(orchestration.Orchestrator, name, None))
        for name in ('_announce_state', '_publish_run_report', '_on_worker_exit', '_resume_settlement')
    ) and callable(getattr(orchestration.Orchestrator, '_save_settlement', None))
    if any(port is not None for port in author_ports):
        if (not managed_only or not all(callable(port) for port in author_ports)
                or not (iscoroutinefunction(settle_author_dispatch)
                        or iscoroutinefunction(getattr(settle_author_dispatch, '__call__', None)))):
            raise ValueError('Scoped Author dispatch requires the enrolled Native claim and settlement ports')
        from ..stokowski_writable_native_admission import WritableNativeAuthorAdmission
        if not protect_author_settlement:
            raise ValueError('Scoped Author dispatch requires Native durable worker and settlement hooks')
    if (continue_author_dispatch is not None and (
            not all(callable(port) for port in author_ports)
            or not (iscoroutinefunction(continue_author_dispatch)
                    or iscoroutinefunction(getattr(continue_author_dispatch, '__call__', None))))):
        raise ValueError('Normal Author delivery requires its enrolled asynchronous continuation')
    if normal_delivery_ready is not None and (
            not callable(normal_delivery_ready) or iscoroutinefunction(normal_delivery_ready)
            or iscoroutinefunction(getattr(normal_delivery_ready, '__call__', None))):
        raise ValueError('Normal delivery requires an enrolled read-only owner readiness observer')
    owner_admit_batch = getattr(ordinary_owner_admission, 'batch', None)
    if ordinary_owner_admission is not None:
        if (not managed_only
                or not (iscoroutinefunction(ordinary_owner_admission)
                        or iscoroutinefunction(getattr(ordinary_owner_admission, '__call__', None)))):
            raise ValueError('Expected a trusted async ordinary owner admission port for Native')
        if owner_admit_batch is not None and not iscoroutinefunction(owner_admit_batch):
            raise ValueError('Expected a trusted async ordinary owner batch admission port')
    accounts = config['accounts']
    projects = frozenset(config['projects'])
    if fresh_issue_selection is not None:
        from ..stokowski_foo_issue_selection import FooFreshIssueSelection
        if (type(fresh_issue_selection) is not FooFreshIssueSelection
                or fresh_issue_selection.project not in projects
                or ordinary_owner_admission is None
                or not all(callable(port) for port in author_ports)):
            raise ValueError('Fresh issue selection requires the enrolled writable owner ports')
    if (not projects or (not managed_only and (not projects <= PROJECTS or not projects <= accounts.keys()))):
        raise ValueError('Unknown native project in provider policy')
    credentials = Path(config['credentials']) if not managed_only else None
    if credentials is not None and not credentials.is_absolute():
        raise ValueError('Expected absolute Workers AI credentials directory')
    reverse = {account: project for project, account in accounts.items()}
    strict_config = config.get('workers_ai_strict_free_routes')
    strict_routes = None
    if 'workers_ai_strict_free_routes' in config:
        if (mode != 'cloudflare' or type(strict_config) is not dict or not strict_config
                or not strict_config.keys() <= PROJECTS
                or not strict_config.keys() <= accounts.keys()
                or any(type(epoch) is not str or not re.fullmatch(r'[a-f0-9]{64}', epoch)
                       for epoch in strict_config.values())):
            raise ValueError('Strict Workers AI requires Cloudflare Free routes and credential epochs')
        gateways = config.get('gateways') or {}
        strict_routes = {
            name: FreeRoute(accounts[name], config.get('model', MODEL),
                            gateways.get(accounts[name]), epoch)
            for name, epoch in strict_config.items()
        }

    def token(account):
        name = reverse[account]
        if name == PAID_ACCOUNT:
            current = _protected_json(policy)
            if (current.get('paid_workers_ai_exclusive') is not True
                    or current['accounts'].get(PAID_ACCOUNT) != account):
                raise ValueError('Paid Workers AI requires exclusive ledger usage')
            plan = 'paid'
        else:
            plan = 'free'
        record = _protected_json(credentials / (name + '.json'))
        if record['account_id'] != account or record['plan'] != plan:
            raise ValueError('Unverified Workers AI account')
        return record['token']

    eligible = set(strict_routes) if strict_routes is not None else set()
    if strict_routes is None and not managed_only:
        for project, account in accounts.items():
            try:
                if token(account):
                    eligible.add(project)
            except (OSError, ValueError, KeyError):
                continue
    # Keep visibility of already-started Workers AI originals in Codex-only mode.
    router = ProjectAccountRouter(database, accounts, eligible_projects=eligible,
                                  strict_routes=strict_routes)
    client = None
    if not managed_only:
        client = WorkersAIClient(router, token, gateways=config.get('gateways'),
                                 model=config.get('model', MODEL),
                                 read_account_usage=read_account_usage,
                                 open_fenced_connection=open_fenced_connection)

    if authority_lifecycle is not None:
        from .native_composition import NativeComposition
        if type(authority_lifecycle) is not NativeComposition or (not managed_only and projects != {'OffMenu'}):
            raise ValueError('Workers AI remote authority requires the protected OffMenu project')
        if managed_only:
            if (authority_lifecycle.remote.routes
                    or authority_lifecycle.managed_codex is None
                    and not all(callable(port) for port in author_ports)
                    and not allow_assess_admission):
                raise ValueError('Native authority requires an installed scoped sender binding')
        elif mode != 'cloudflare' or strict_routes != authority_lifecycle.remote.routes:
            raise ValueError('Remote authority requires the exact protected OffMenu route')

    if publication_completed is not None and (not managed_only or not callable(publication_completed)):
        raise ValueError('Publication completion suppression requires the managed Native owner')

    def native_allowed(owner, issue, *, selecting=False):
        if selecting and owner.project_name == 'UIF' and publication_completed is not None:
            try:
                if publication_completed(owner.project_name, issue.id, publication.scope(issue)) is not False:
                    return False
            except (OSError, ValueError, KeyError, RuntimeError):
                return False
        if managed_only:
            try:
                current = _protected_json(policy)
                return (current.get('provider_mode') == mode and current.get('accounts') == accounts
                        and current.get('projects') == config['projects']
                        and owner.project_name in projects
                        and 'workers_ai_strict_free_routes' not in current
                        and (selecting or authority_lifecycle.current(issue.id) is not None))
            except (OSError, ValueError, KeyError, RuntimeError):
                return False
        if strict_routes is None:
            return True
        if not client.strict_ports_ready or not callable(allows_native_dispatch):
            return False
        try:
            current = _protected_json(policy)
            if (current.get('workers_ai_strict_free_routes') != strict_config
                    or current.get('provider_mode', 'cloudflare') != mode
                    or current.get('accounts') != accounts
                    or owner.project_name not in (current.get('projects') or [])
                    or current.get('model', MODEL) != client.model
                    or (current.get('gateways') or {}) != dict(client.gateways)):
                return False
            if authority_lifecycle is not None:
                return selecting or authority_lifecycle.current(issue.id) is not None
            return allows_native_dispatch(owner.project_name, issue.id) is True
        except (OSError, ValueError):
            return False
        except Exception:
            # A broken trust adapter is a denial. Do not expose its detail or
            # let diagnostics prevent the revoked worker's local cleanup.
            try:
                logger.warning('Workers AI native authority check unavailable; holding dispatch')
            except Exception:
                pass
            return False

    context = ContextVar('native_workers_ai_owner')
    authorized = ContextVar('native_workers_ai_authorized', default=None)
    original_worker = orchestration.Orchestrator._run_worker
    original_dispatch = orchestration.Orchestrator._dispatch
    original_eligible = orchestration.Orchestrator._is_eligible
    original_start = orchestration.MultiOrchestrator.start
    logger = orchestration.logger
    recipient = ContextVar('native_recipient_dispatch', default=None)
    openrouter_selection = ContextVar('native_openrouter_selection', default=None)
    polling = ContextVar('ordinary_owner_candidate_poll', default=None)
    pickup_origin = ContextVar('scheduler_author_pickup', default=None)
    admin_assessment = ContextVar('native_admin_assessment', default=None)
    admin_author = ContextVar('native_admin_author', default=None)
    review_retry_dispatch = ContextVar('native_review_retry_dispatch', default=None)

    def scan_skip(owner, issue, check="wrapper"):
        scan = polling.get()
        if scan is None or scan[0] is not owner or scan[1] is not asyncio.current_task():
            return
        # This observes a branch already decided by the existing wrapper.  It
        # deliberately does not inspect owner state or re-run Core eligibility.
        record_skip(record_diagnostic, issue, check_id=check, started=time.monotonic())
    recipient_prologue = None
    if (authority_lifecycle is not None and not managed_only
            and 'prepare_turn_thread' in NativeTurnBinding.__dataclass_fields__
            and all(callable(getattr(authority_lifecycle, name, None)) for name in (
                'recipient_assignment', 'recipient_first_entry', 'recipient_workspace_for_prologue',
                'recipient_task_active', 'verify_recipient_workspace', 'prepare_recipient_turn_thread',
                'recipient_assessment_finisher',
            ))):
        recipient_prologue = _recipient_native_prologue(
            orchestration, original_dispatch, original_worker, authority_lifecycle)
    successor_worker_ready = (recipient_prologue is not None and mode == 'cloudflare'
        and strict_routes is not None and all(callable(getattr(authority_lifecycle, name, None)) for name in (
            'successor_assignment', 'successor_first_entry', 'successor_workspace_for_prologue',
            'successor_task_active', 'verify_successor_workspace', 'prepare_successor_turn_thread',
            'successor_investigation_finisher',
        )))
    if recipient_prologue is not None:
        original_workspace, workspace_result, _, _ = recipient_prologue

        async def existing_recipient_workspace(workspace_root, issue_identifier, hooks):
            selected = recipient.get()
            if selected is None:
                return await original_workspace(workspace_root, issue_identifier, hooks)
            if (selected.attempt is None or issue_identifier != selected.issue.identifier
                    or not selected_stage_allowed(selected.owner, selected.issue, selected.record, selected.stage)):
                raise ValueError('Recovered native workspace input changed')
            workspace_for_prologue = (authority_lifecycle.successor_workspace_for_prologue
                                      if selected.stage == 'investigate'
                                      else authority_lifecycle.recipient_workspace_for_prologue)
            path = workspace_for_prologue(
                selected.owner, selected.issue, selected.record['scope_sha256'], selected.attempt)
            if path != workspace_root / issue_identifier:
                raise ValueError('Recovered native workspace path changed')
            return workspace_result(path, issue_identifier, False)

        orchestration.ensure_workspace = existing_recipient_workspace

    def explicit_admissions(current, owner, issue):
        stages = current['admissions'].get(issue.id)
        if not stages:
            provisioned = getattr(authority_lifecycle, 'ordinary_admissions', None)
            if not (managed_only and owner.project_name in projects and callable(provisioned)):
                return {}
            return provisioned(owner.project_name, issue.id, publication.scope(issue))
        scope = publication.scope(issue)
        return {state: record for state, record in stages.items()
                if record.get('project') == owner.project_name and record.get('scope_sha256') == scope}

    def automatic_profile(current, owner, issue):
        if (mode != 'cloudflare' or current.get('provider_mode', 'cloudflare') != mode
                or owner.project_name not in current['projects']
                or explicit_admissions(current, owner, issue)):
            return None
        return intake_profile(current, owner.project_name, issue)

    def admissions(owner, issue):
        current = _protected_json(policy)
        explicit = explicit_admissions(current, owner, issue)
        if explicit:
            return explicit
        profile = automatic_profile(current, owner, issue)
        if profile is None:
            return {}
        return intake_stages(profile, owner.project_name, issue, publication.scope(issue),
                             owner._issue_state_runs.get(issue.id, 1))

    if mode == 'cloudflare' and config.get('project_intake'):
        original_entry = orchestration.Orchestrator._entry_state_for
        original_resolve = orchestration.Orchestrator._resolve_current_state
        original_enter_gate = orchestration.Orchestrator._enter_gate

        def entry(owner, issue):
            profile = automatic_profile(_protected_json(policy), owner, issue)
            if profile is not None and orchestration.state_key(issue.state) in READY_STATES:
                return 'assess'
            return original_entry(owner, issue)

        async def resolve(owner, issue, *, comments=None):
            profile = automatic_profile(_protected_json(policy), owner, issue)
            linear_state = orchestration.state_key(issue.state)
            if (profile is None or linear_state not in {'active', 'blocked', 'review'}
                    or issue.id in owner._issue_current_state or issue.id in owner.claimed):
                return await original_resolve(owner, issue, comments=comments)
            if comments is None:
                comments = await owner._publication_comments(issue.id)
            unclaimed_checkout = not owner._settlement_path(issue).exists()
            state, run = await original_resolve(owner, issue, comments=comments)
            tracking = orchestration.parse_latest_tracking(comments)
            if (state == 'assess' and tracking and tracking.get('type') == 'state'
                    and tracking.get('state') == state and tracking.get('run') == run
                    and restore_completed_successor(owner, issue, run) is True):
                return 'investigate', run
            if (linear_state == 'active' and unclaimed_checkout and tracking is None):
                owner._issue_current_state[issue.id] = 'assess'
                return 'assess', run
            if (linear_state in {'blocked', 'review'} and state == 'assess' and tracking
                    and tracking.get('type') == 'state' and tracking.get('state') == 'assess'
                    and tracking.get('run') == run):
                owner._announced_states.add((issue.id, state, run))
            return state, run

        async def enter_gate(owner, issue, state, **kwargs):
            if (owner.project_name in config['project_intake']
                    and kwargs.get('assessed_context') is None):
                # Native reread drops the projection when the gate carries no
                # assessed snapshot. Hash the same inputs at gate creation.
                owner._dependency_observations.pop(issue.id, None)
            return await original_enter_gate(owner, issue, state, **kwargs)

        orchestration.Orchestrator._entry_state_for = entry
        orchestration.Orchestrator._resolve_current_state = resolve
        orchestration.Orchestrator._enter_gate = enter_gate

    def scoped_workspace(owner, issue):
        base = owner.cfg.workspace.resolved_root().resolve()
        workspace = base / issue.identifier
        if workspace.parent != base or workspace.resolve(strict=True) != workspace:
            raise ValueError('Workers AI worktree is outside native custody')
        return workspace

    def checkout_source(workspace, record):
        def git(*args):
            return subprocess.check_output(['git', '-C', str(workspace), *args],
                                           timeout=10, text=True).strip()

        if (git('remote', 'get-url', 'origin') != record['project_intake']['origin']
                or git('status', '--porcelain', '--untracked-files=all', '--', '.', ':!.stokowski')):
            raise ValueError('Project intake requires a clean native checkout of the approved origin')
        approved = set(record['read_paths'])
        roots = tuple(record.get('read_roots', ()))
        if roots:
            for name in git('ls-files', '-z').split('\0'):
                if (not any(name.startswith(root + '/') for root in roots)
                        or any(part.startswith('.') for part in name.split('/'))):
                    continue
                path = workspace / name
                if (path.suffix in {'.py', '.js', '.mjs', '.ts', '.tsx', '.html', '.css', '.md'}
                        and not path.is_symlink() and path.is_file() and path.stat().st_size <= 24_000):
                    approved.add(name)
        return dict(record, source_head=git('rev-parse', 'HEAD'), branch=git('branch', '--show-current'),
                    read_paths=sorted(approved))

    def author_source(workspace, author, *, establish=False):
        if not author.get('write_roots'):
            return checkout_source(workspace, author)
        path = Path('.stokowski') / 'workers-ai-source' / (author['attempt'] + '.json')
        contract = sha256(json.dumps(author, sort_keys=True).encode()).hexdigest()
        if establish:
            current = checkout_source(workspace, author)
            source = {key: current[key] for key in ('source_head', 'branch', 'read_paths')}
            if not (workspace / path).exists():
                publication.save(workspace, path, dict(source, contract=contract))
        bound = publication.read(workspace, path)
        if bound.pop('contract', None) != contract:
            raise ValueError('Original Workers AI author source binding changed')
        if establish and bound != source:
            raise ValueError('Original Workers AI source has moved')
        return dict(author, **{key: bound[key] for key in ('source_head', 'branch', 'read_paths')})

    def marked_review_grant(owner, issue, author):
        if authority_lifecycle is None or owner.project_name != 'OffMenu' or not author:
            return None
        grant = authority_lifecycle.assignment('OffMenu', issue.id, publication.scope(issue))
        if grant is not None and grant.first_intent_sha256 is not None:
            require(author['attempt'] == grant.attempts[0].removesuffix('-assess') + '-investigate',
                    'authority_review_original_author')
            return grant
        return None

    def review_original_id(fence, reviewer):
        return digest({'kind': 'uif.native-review-bind/1', 'fence': asdict(fence),
                       'review_attempt_id': reviewer})

    def source_free_review(owner, issue, author, grant, run):
        workspace = authority_lifecycle.verify_workspace(owner, issue, grant)
        reviewer = author['attempt'] + '-auto-review'
        item = authority_lifecycle.installation()['assignments'][issue.id]
        require(item.get('review_of', {}).get(reviewer) == author['attempt']
                and reviewer in grant.attempts and authority_lifecycle.attempt_account(grant, reviewer) == 'UIF'
                and not author.get('write_roots') and not item.get('source_overlays')
                and publication.source_free_clean(workspace), 'authority_source_free_review_scope')
        source = author_source(workspace, author) if 'project_intake' in author else author
        record = prepare_review(workspace, issue, run, source, 'UIF', publication)
        require(record['attempt'] == reviewer and record['source_head'] == grant.source.head
                and record['branch'] == grant.source.branch and not record.get('candidate_tree'),
                'authority_source_free_review_source')
        return workspace, dict(record, automatic_author=author)

    def authorized_marked_review(owner, issue, author, grant, run):
        from .native_composition import _handoff_directory, _retained_handoff_bytes

        workspace, record = source_free_review(owner, issue, author, grant, run)
        current = authority_lifecycle.remote.read_claim('OffMenu', issue.id, False)
        require(current is not None and current.attempt_id in (author['attempt'], record['attempt'])
                and current.lease.fence.scope == grant.scope and current.lease.fence.source == grant.source
                and current.lease.fence.coordinator_epoch == grant.expected_coordinator_epoch
                and authority_lifecycle.remote.clock().timestamp() < current.lease.expires_at,
                'authority_review_preparation_current')
        original_id = review_original_id(current.lease.fence, record['attempt'])
        with _handoff_directory(workspace / '.git/uif-original-effects') as fd:
            original = _retained_handoff_bytes(fd, original_id + '.review-bind', 64_000)
            checkpoint = _retained_handoff_bytes(fd, original_id + '.review-checkpoint', 8192)
        prepared = decode(original, limit=64_000)
        proof = authority_lifecycle.remote.transport.request('/v1/review/read', {
            'current': asdict(current.lease), 'author_attempt_id': author['attempt'],
            'review_attempt_id': record['attempt']})
        require(proof['fence'] == asdict(current.lease.fence) == prepared['current']['fence']
                and proof['candidate_sha256'] == digest(proof['candidate'])
                and all(proof.get(key) == prepared.get(key) for key in (
                    'candidate', 'author_operation', 'author_receipt_sha256', 'checkpoint_kind',
                    'checkpoint_receipt_sha256', 'send_prompt_sha256')),
                'authority_review_preparation_unbound')
        prompt = _native_source_prompt(record['prompt'], grant.source.head, grant.source.branch, decode(checkpoint))
        expected = prepare_review_binding(record=record, current=prepared['current'],
                author_operation=proof['author_operation'], author_receipt_sha256=proof['author_receipt_sha256'],
                checkpoint_bytes=checkpoint, final_prompt=prompt)
        require(expected.request_bytes == original and expected.request_id == original_id,
                'authority_review_preparation_changed')
        return record

    async def prepare_marked_reviews(owner):
        if (owner.project_name != 'OffMenu' or owner.pool is None or owner.pool.is_paused('OffMenu')):
            return
        from .assessment_readiness import parse_assessment_report
        from .native_composition import _retain_handoff_original

        for issue_id, issue in tuple(owner._last_issues.items()):
            stage = owner._states_for(issue).get('independent-review')
            active = owner._tasks.get(issue_id)
            if (owner._issue_current_state.get(issue_id) != 'independent-review' or issue_id in owner.running
                    or issue_id in owner.completed or issue_id in owner._pending_gates
                    or active is not None and not active.done()
                    or not stage or stage.type != 'agent' or stage.permission_mode != 'plan'
                    or not stage.publication or stage.publication.get('role') != 'review'):
                continue
            try:
                author = admissions(owner, issue).get('investigate')
                grant = marked_review_grant(owner, issue, author)
                if grant is None:
                    continue
                claim = authority_lifecycle.remote.read_claim('OffMenu', issue_id, False)
                if claim is None or claim.attempt_id != author['attempt']:
                    continue
                run = owner._issue_state_runs.get(issue_id, 1)
                workspace, record = source_free_review(owner, issue, author, grant, run)
                settlement_path = workspace / '.stokowski/settlement.json'
                original_id = review_original_id(claim.lease.fence, record['attempt'])
                directory = workspace / '.git/uif-original-effects'
                if (directory / (original_id + '.review-bind')).is_file():
                    continue  # Dispatch authenticates and rereads the retained pair.
                with settlement_path.open('rb') as stream:
                    settlement_bytes = stream.read(64_001)
                settlement = decode(settlement_bytes, limit=64_000)
                raw, report, operation, receipt = await asyncio.to_thread(
                    authority_lifecycle._successor_report_original, claim.lease.fence, author['attempt'],
                    issue, run, grant.scope_sha256, workspace, include_original=True)
                require(settlement.get('report') == parse_assessment_report(raw)
                        and await asyncio.to_thread(authority_lifecycle.observe_stage_report,
                            claim.lease.fence, author['attempt'], report) is not None,
                        'authority_review_preparation_report')
                comments = await owner._publication_comments(issue_id)
                await owner._publication_current_issue(issue)
                # This authenticated read checks the live grant, current owner,
                # coordinator epoch and stopped state together at the authority.
                observed = authority_lifecycle.remote.read_claim('OffMenu', issue_id, False)
                active = owner._tasks.get(issue_id)
                with settlement_path.open('rb') as stream:
                    current_settlement = stream.read(64_001)
                require(observed == claim and claim.lease.fence.scope == grant.scope
                        and claim.lease.fence.source == grant.source
                        and claim.lease.fence.coordinator_epoch == grant.expected_coordinator_epoch
                        and authority_lifecycle.remote.clock().timestamp() < claim.lease.expires_at
                        and owner._issue_current_state.get(issue_id) == 'independent-review'
                        and owner._issue_state_runs.get(issue_id, 1) == run
                        and issue_id not in owner.running and issue_id not in owner.completed
                        and issue_id not in owner._pending_gates and (active is None or active.done())
                        and owner.pool is not None and not owner.pool.is_paused('OffMenu')
                        and marked_review_grant(owner, issue, admissions(owner, issue).get('investigate')) == grant
                        and source_free_review(owner, issue, author, grant, run) == (workspace, record)
                        and settlement_path.resolve(strict=True) == settlement_path
                        and current_settlement == settlement_bytes,
                        'authority_review_preparation_changed')
                human = publication.human_context(comments)
                invocation = digest({'request_id': original_id, 'settlement': sha256(settlement_bytes).hexdigest(),
                                     'human_context': human})[:32]
                checkpoint = {'issue': issue.identifier, 'issue_id': issue_id, 'state': 'independent-review',
                              'run': run, 'scope_sha256': grant.scope_sha256, 'kind': 'source-free',
                              'candidate': issue_id, 'invocation': invocation, 'human_context_sha256': human}
                checkpoint_bytes = (json.dumps(checkpoint, sort_keys=True, indent=2) + '\n').encode()
                final_prompt = _native_source_prompt(record['prompt'], grant.source.head, grant.source.branch,
                                                     decode(checkpoint_bytes))
                prepared = prepare_review_binding(record=record, current=asdict(claim.lease),
                        author_operation=asdict(operation), author_receipt_sha256=receipt,
                        checkpoint_bytes=checkpoint_bytes, final_prompt=final_prompt)
                require(prepared.request_id == original_id, 'authority_review_preparation_original')
                _retain_handoff_original(directory, original_id + '.review-checkpoint', checkpoint_bytes, 8192)
                _retain_handoff_original(directory, original_id + '.review-bind', prepared.request_bytes, 64_000)
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
                logger.warning('Original review preparation held for %s (%s)', issue.identifier, type(error).__name__)

    if authority_lifecycle is not None:
        authority_lifecycle._prepare_marked_reviews = prepare_marked_reviews

    def automatic_stage_allowed(owner, issue, state, record, stages):
        if state == 'assess':
            linear_state = orchestration.state_key(issue.state)
            if any(not blocker.state or orchestration.state_key(blocker.state) not in {
                    orchestration.state_key(name) for name in owner.cfg.terminal_linear_states()
            } for blocker in getattr(issue, 'blocked_by', ())):
                return False
            return (linear_state in READY_STATES or linear_state == 'active'
                    or linear_state in {'blocked', 'review'} and (
                        issue.id, state, owner._issue_state_runs.get(issue.id, 1)
                    ) in owner._announced_states)
        try:
            workspace = scoped_workspace(owner, issue)
            run = owner._issue_state_runs.get(issue.id, 1)
            if state == 'investigate':
                if (authority_lifecycle is not None and record.get('write_roots')
                        and not authority_lifecycle.supports_source(issue.id, record)):
                    return False
                prior = publication.read(workspace, Path('.stokowski/settlement.json'))
                return (prior.get('issue_id') == issue.id and prior.get('run') == run
                        and prior.get('scope_sha256') == record['scope_sha256']
                        and prior.get('state') == 'assess' and prior.get('phase') == 'complete'
                        and prior.get('event') == 'complete' and prior.get('target') == state
                        and prior.get('session_id') == stages['assess']['attempt'])
            if state == 'publish':
                prior = publication.read(workspace, publication.RECORD)
                binding = prior['binding']
                return (binding['issue_id'] == issue.id and binding['run'] == run
                        and binding['scope_sha256'] == record['scope_sha256']
                        and binding['kind'] == 'source-free'
                        and publication.full_accept(prior.get('accepted_review'), binding))
        except (OSError, ValueError, KeyError):
            return False
        return False

    def restore_completed_successor(owner, issue, run):
        """Return true if restored, false for a held marked edge, or None if unrelated."""
        def still_assess():
            return (owner.project_name == 'OffMenu' and orchestration.state_key(issue.state) == 'active'
                    and owner._issue_current_state.get(issue.id) == 'assess'
                    and owner._issue_state_runs.get(issue.id) == run
                    and all(issue.id not in records for records in (
                        owner.running, owner._tasks, owner.claimed, owner.retry_attempts, owner._pending_gates)))

        assignment = getattr(authority_lifecycle, 'assignment', None)
        if not callable(assignment) or type(run) is not int or run < 1 or not still_assess():
            return None
        stages = admissions(owner, issue)
        investigate = stages.get('investigate')
        if not investigate or not automatic_stage_allowed(owner, issue, 'investigate', investigate, stages):
            return None
        try:
            grant = assignment(owner.project_name, issue.id, investigate['scope_sha256'])
            if type(getattr(grant, 'first_intent_sha256', None)) is not str:
                return None
            if successor_worker_ready:
                claim = authority_lifecycle.successor_assignment(
                    owner, issue, investigate['scope_sha256'], 'investigate', run)
                if (getattr(claim, 'attempt_id', None) == investigate['attempt']
                        and publication.scope(issue) == investigate['scope_sha256']
                        and assignment(owner.project_name, issue.id, investigate['scope_sha256']) == grant
                        and current_admission(owner, issue, 'investigate', investigate) and still_assess()):
                    # Only memory changes. Native dispatch rechecks the same
                    # protected workspace and consumed unentered successor.
                    owner._issue_current_state[issue.id] = 'investigate'
                    return True
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
            pass
        return False

    def codex_available(_):
        current = _protected_json(policy)
        readiness = current.get('codex_ready_until', {})
        return (current.get('provider_mode') == 'both'
                and isinstance(readiness, dict)
                and _codex_is_ready(readiness.get(context.get().project_name),
                                    datetime.now(timezone.utc)))

    def available_projects(owner):
        return {name for name in projects if owner.pool is not None and not owner.pool.is_paused(name)}

    def current_admission(owner, issue, state, record):
        stages = admissions(owner, issue)
        author = record.get('automatic_author')
        if author is not None:
            return (state == 'independent-review' and state not in stages
                    and stages.get('investigate') == author)
        return stages.get(state) == record

    def dispatch_stage(owner, issue):
        state = owner._issue_current_state.get(issue.id) or owner._entry_state_for(issue)
        stage = owner._states_for(issue).get(state)
        if (orchestration.state_key(issue.state) in {'backlog', 'review', 'blocked'}
                and stage and stage.type == 'agent' and not stage.admission_review):
            state = owner._entry_state_for(issue)
            stage = owner._states_for(issue).get(state)
        return state, stage

    def recipient_stage_allowed(owner, issue, record):
        stage = owner._states_for(issue).get('assess')
        return (recipient_prologue is not None
                and getattr(getattr(owner, '_reconcile', None), '__func__', None) is recipient_prologue[2]
                and getattr(getattr(owner, '_observe_terminal', None), '__func__', None) is recipient_prologue[3]
                and owner.project_name == 'OffMenu' and owner._issue_current_state.get(issue.id) == 'assess'
                and record and 'project_intake' in record and not record['read_paths'] and not record['write_roots']
                and stage is not None and stage.type == 'agent' and stage.admission_review is True
                and not stage.publication and stage.session == 'fresh' and stage.permission_mode == 'plan'
                and stage.runner in {'codex', 'cloudflare'} and not getattr(stage.hooks, 'on_stage_enter', None))

    def successor_stage_qualification(owner, issue, run):
        try:
            stage = owner._states_for(issue).get('investigate')
            record = admissions(owner, issue).get('investigate')
            if (not successor_worker_ready
                    or getattr(getattr(owner, '_reconcile', None), '__func__', None) is not recipient_prologue[2]
                    or getattr(getattr(owner, '_observe_terminal', None), '__func__', None) is not recipient_prologue[3]
                    or owner.project_name != 'OffMenu' or orchestration.state_key(issue.state) != 'active'
                    or owner.pool is None or owner.pool.is_paused(owner.project_name)
                    or not native_allowed(owner, issue, selecting=True)
                    or type(run) is not int or run < 1 or owner._issue_state_runs.get(issue.id, 1) != run
                    or not record or 'project_intake' not in record
                    or record.get('read_paths') or record.get('read_roots') or record.get('write_roots')
                    or stage is None or stage.type != 'agent' or stage.admission_review
                    or stage.publication or stage.session != 'fresh' or stage.permission_mode != 'plan'
                    or stage.runner not in {'codex', 'cloudflare'} or getattr(stage.hooks, 'on_stage_enter', None)):
                return False
            workspace = scoped_workspace(owner, issue)
            # The pinned native worker always checks both inputs before the
            # turn. This bounded route admits no Git repoint or npm bootstrap.
            return (not os.path.lexists(workspace / publication.WORKING_SOURCE)
                    and not (os.path.lexists(workspace / '.node-version')
                             and os.path.lexists(workspace / 'package.json')))
        except (OSError, ValueError, KeyError, AttributeError):
            return False

    if authority_lifecycle is not None:
        authority_lifecycle._successor_native_worker_qualified = successor_worker_ready
        authority_lifecycle._successor_stage_qualification = successor_stage_qualification

    def selected_stage_allowed(owner, issue, record, state):
        if state == 'investigate':
            return (owner._issue_current_state.get(issue.id) == state
                    and successor_stage_qualification(owner, issue, owner._issue_state_runs.get(issue.id, 1)))
        return recipient_stage_allowed(owner, issue, record)

    def select_native(owner, issue, state, stage, record, *, retry=None, attempt_num=None):
        if authority_lifecycle is None:
            return True, None
        try:
            scope = publication.scope(issue)
            if state == 'investigate':
                assignment = getattr(authority_lifecycle, 'assignment', None)
                grant = assignment(owner.project_name, issue.id, scope) if callable(assignment) else None
                if type(getattr(grant, 'first_intent_sha256', None)) is str:
                    current_retry = owner.retry_attempts.get(issue.id)
                    retry_attempt = getattr(retry, 'attempt', None)
                    if ((attempt_num is not None and (type(attempt_num) is not int or attempt_num != 0))
                            or retry is not current_retry
                            or (retry is not None and (type(retry_attempt) is not int or retry_attempt != 0))
                            or (issue.id in owner.claimed and retry is None)
                            or issue.id in owner.running or issue.id in owner._pending_gates
                            or asyncio.get_running_loop().get_task_factory() is not None
                            or not selected_stage_allowed(owner, issue, record, state)):
                        return False, None
                    claim = authority_lifecycle.successor_assignment(
                        owner, issue, scope, state, owner._issue_state_runs.get(issue.id, 1))
                    if claim is not None and claim.attempt_id == record['attempt']:
                        return True, _RecipientDispatch(owner, issue, record, claim, stage=state)
                    return False, None  # Never substitute the ordinary claim path for this original.
            if authority_lifecycle.selected(owner.project_name, issue, scope):
                return True, None
            if (recipient_prologue is None or state != 'assess' or stage is None
                    or issue.id in owner.retry_attempts or issue.id in owner.running
                    or issue.id in owner.claimed or issue.id in owner._pending_gates
                    or asyncio.get_running_loop().get_task_factory() is not None
                    or not recipient_stage_allowed(owner, issue, record)):
                return False, None
            claim = authority_lifecycle.recipient_assignment(
                owner, issue, scope, state, owner._issue_state_runs.get(issue.id, 1))
            if claim is not None and claim.attempt_id == record['attempt']:
                return True, _RecipientDispatch(owner, issue, record, claim)
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
            pass
        return False, None

    def select_admin_assessment(owner, issue):
        """Only the enrolled Native reader can choose an Assess-only original."""
        if (owner.project_name != 'UIF'
                or orchestration.state_key(issue.state) not in READY_STATES
                or issue.id in owner.retry_attempts or issue.id in owner._input_hold_repairs
                or owner._issue_state_runs.get(issue.id, 1) != 1
                or owner._issue_current_state.get(issue.id) not in (None, 'investigate', 'assess')
                or not original_eligible(owner, issue)):
            return None
        stage = owner._states_for(issue).get('assess')
        if (stage is None or stage.type != 'agent' or not stage.admission_review
                or stage.permission_mode != 'plan' or stage.session != 'fresh' or stage.publication
                or getattr(stage.hooks, 'on_stage_enter', None)
                or stage.runner not in {'codex', 'cloudflare'}):
            return None
        # Never consume a caller-supplied static admissions row here.
        scope = publication.scope(issue)
        try:
            record = authority_lifecycle.assess_only_admission(owner.project_name, issue.id, scope)
        except (OSError, ValueError, KeyError, RuntimeError):
            return None
        if (type(record) is not dict or set(record) != {
                'project', 'scope_sha256', 'attempt', 'read_paths', 'write_roots'}
                or record['project'] != owner.project_name or record['scope_sha256'] != scope
                or type(record['attempt']) is not str or not record['attempt']
                or record['read_paths'] != [] or record['write_roots'] != []):
            return None
        return record

    def select_admin_author(owner, issue):
        """Before taking a claim, re-read exact enrolled writable source."""
        if (author_admission is None or owner.project_name != 'UIF'
                or not assess_only and (continue_author_dispatch is None or normal_delivery_ready is None)
                or owner.pool is None or owner.pool.is_paused(owner.project_name)
                or orchestration.state_key(issue.state) not in (
                    {orchestration.state_key(owner.cfg.linear_states.active)} if assess_only else
                    {'todo', 'ready', orchestration.state_key(owner.cfg.linear_states.active)})
                or issue.id in owner.retry_attempts or issue.id in owner._input_hold_repairs
                or owner._issue_current_state.get(issue.id) not in (None, 'investigate')
                or not original_eligible(owner, issue)):
            return None
        terminal = {orchestration.state_key(state) for state in owner.cfg.terminal_linear_states()}
        if any(not blocker.state or orchestration.state_key(blocker.state) not in terminal
               for blocker in issue.blocked_by):
            return None
        stage = owner._states_for(issue).get('investigate')
        if (stage is None or stage.type != 'agent' or stage.permission_mode not in ('plan', 'workspace-write', 'auto')
                or stage.session != 'fresh' or stage.publication
                or getattr(stage, 'admission_review', False)
                or type(stage.runner) is not str or not stage.runner
                or getattr(stage.hooks, 'on_stage_enter', None) or getattr(owner.cfg.hooks, 'before_run', None)):
            return None
        scope = publication.scope(issue)
        try:
            if not assess_only and normal_delivery_ready(owner.project_name, issue.id, scope) is not True:
                return None
            admission = author_admission(owner.project_name, issue.id, scope)
            if (type(admission) is WritableNativeAuthorAdmission
                    and (admission.project, admission.issue_identifier, admission.assignment.scope.key.issue_id,
                         admission.assignment.scope_sha256, admission.workspace)
                    == (owner.project_name, issue.identifier, issue.id, scope,
                        owner.cfg.workspace.resolved_root().resolve() / issue.identifier)
                    and len(admission.assignment.attempts) == 1
                    and admission.approved_paths):
                return admission
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
            pass
        return None

    def eligible(owner, issue, **kwargs):
        if (not assess_only and kwargs.get('retry_entry') is None
                and owner.project_name in projects and native_allowed(owner, issue, selecting=True)
                and select_admin_author(owner, issue) is not None):
            return True
        if (not assess_only and allow_assess_admission and kwargs.get('retry_entry') is None
                and owner.project_name in projects and native_allowed(owner, issue, selecting=True)
                and select_admin_assessment(owner, issue) is not None):
            return True
        if assess_only:
            return (kwargs.get('retry_entry') is None and owner.project_name in projects
                    and native_allowed(owner, issue, selecting=True)
                    and (select_admin_assessment(owner, issue) is not None
                         or select_admin_author(owner, issue) is not None))
        scan = polling.get()
        if (scan is not None and scan[0] is owner and scan[1] is asyncio.current_task()
                and scan[3].get(issue.id) is issue):
            # This scan observed the exact retained original's historical hold.
            # It supplied no positive claim evidence or permission to dispatch.
            scan_skip(owner, issue, "reservation")
            return False
        if owner.project_name not in projects:
            scan_skip(owner, issue, "project")
            return False
        if not native_allowed(owner, issue, selecting=True):
            scan_skip(owner, issue, "native_unavailable")
            return False
        if not original_eligible(owner, issue, **kwargs):
            scan_skip(owner, issue, "core_ineligible")
            return False
        continuation = select_normal_delivery_stage(owner, issue)
        if continuation is not None:
            return True
        if restore_completed_successor(owner, issue, owner._issue_state_runs.get(issue.id)) is False:
            scan_skip(owner, issue, "reservation")
            return False
        stages = admissions(owner, issue)
        assess = stages.get('assess', {})
        if 'project_intake' in assess:
            state, stage = dispatch_stage(owner, issue)
            allowed, _ = select_native(owner, issue, state, stage, stages.get(state),
                                       retry=kwargs.get('retry_entry'))
            if not allowed:
                scan_skip(owner, issue, "stage")
                return False
            if state == 'independent-review':
                return True
            result = (state in stages
                      and automatic_stage_allowed(owner, issue, state, stages[state], stages))
            if not result:
                scan_skip(owner, issue, "stage")
            return result
        allowed, _ = select_native(owner, issue, None, None, None)
        result = allowed and any(record['project'] == owner.project_name
                                 and record['scope_sha256'] == publication.scope(issue)
                                 for record in stages.values())
        if not result:
            scan_skip(owner, issue, "stage")
        return result

    def codex_stage(state, stage, record, selected_recipient):
        return (managed_codex is not None and selected_recipient is None
                and state not in {'assess', 'independent-review'} and stage.runner == 'codex'
                and stage.permission_mode == 'plan' and not stage.publication
                and not any(key in record for key in ('project_intake', 'automatic_author',
                                                      'source_candidate_sha256', 'review_of'))
                and not record['write_roots'])

    def ordinary_text_stage(state, stage, record):
        return (stage is not None and stage.type == 'agent' and stage.permission_mode == 'plan'
                and stage.session == 'fresh' and not stage.publication
                and not getattr(stage.hooks, 'on_stage_enter', None)
                and state not in {'assess', 'independent-review', 'publish'}
                and not any(key in record for key in ('project_intake', 'automatic_author',
                                                      'source_candidate_sha256', 'review_of'))
                and not record['read_paths'] and not record['write_roots'])

    def select_normal_delivery_stage(owner, issue):
        reader = getattr(authority_lifecycle, 'normal_delivery_proof', None)
        if assess_only or not callable(reader):
            return None
        try:
            state, stage = dispatch_stage(owner, issue)
            role = {'independent-review': 'review', 'publish': 'publish'}.get(state)
            if (role is None or stage is None or stage.type != 'agent'
                    or stage.permission_mode != 'plan' or stage.session != 'fresh'
                    or not stage.publication or stage.publication.get('role') != role
                    or stage.admission_review or getattr(stage.hooks, 'on_stage_enter', None)):
                return None
            scope = publication.scope(issue)
            proof = reader(issue.id)
            if proof is None:
                restore = getattr(authority_lifecycle, 'request_normal_delivery_restore', None)
                if callable(restore):
                    restore(owner, issue, scope)
                return None
            if (proof.claim.project != owner.project_name or proof.assignment.scope_sha256 != scope
                    or state not in dict(proof.stage_attempts)):
                return None
            return proof, state, stage
        except (OSError, ValueError, KeyError, AttributeError, RuntimeError):
            return None

    def dispatch_admin_assessment(owner, issue, attempt_num):
        # A stale dispatch invocation must not release a different worker's slot.
        if issue.id in owner.running:
            return None
        if ((attempt_num is not None and (type(attempt_num) is not int or attempt_num != 0))
                or issue.id not in owner._slot_held):
            owner._release_slot(issue.id)
            return None
        task = owner._tasks.get(issue.id)
        if task is not None and not task.done():
            return None
        record = select_admin_assessment(owner, issue)
        if record is None:
            owner._release_slot(issue.id)
            return None
        previous_state = owner._issue_current_state.get(issue.id)
        selected = (owner, issue.id, record)
        marker = admin_assessment.set(selected)
        try:
            # Skip the legacy Codex/Workers AI capacity and reservations.
            # The installed mixed runner selects only its enrolled Assess
            # routes after Native binds the exact claim and workspace.
            with authority_lifecycle.bind_dispatch(
                    owner, issue, record['scope_sha256'], record, stage='assess'):
                owner._issue_current_state[issue.id] = 'assess'
                return original_dispatch(owner, issue, attempt_num)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            if issue.id in owner.running:
                raise
            logger.warning('Native Assess-only admission held for %s (%s)',
                           issue.identifier, type(error).__name__)
            return None
        finally:
            admin_assessment.reset(marker)
            if issue.id not in owner.running:
                if previous_state is None:
                    owner._issue_current_state.pop(issue.id, None)
                else:
                    owner._issue_current_state[issue.id] = previous_state
                owner._release_slot(issue.id)

    def dispatch_admin_author(owner, issue, attempt_num, admission):
        with diagnostic_scope(issue, admission, assignment=True):
            return dispatch_scoped_author(owner, issue, attempt_num, admission)

    def dispatch_scoped_author(owner, issue, attempt_num, admission):
        started = time.monotonic()
        if issue.id in owner.running:
            return None
        if ((attempt_num is not None and (type(attempt_num) is not int or attempt_num != 0))
                or issue.id not in owner._slot_held):
            owner._release_slot(issue.id)
            return None
        task = owner._tasks.get(issue.id)
        if task is not None and not task.done():
            return None
        previous = owner._issue_current_state.get(issue.id)
        marker = admin_author.set((owner, issue.id, admission))
        try:
            # Only the authority can accept a matching current claim and
            # workspace. The same bound original is inherited by this task.
            with bind_author_dispatch(owner, issue, admission):
                record_diagnostic("author", "author_admission", "authenticated", "author_opened", started)
                owner._issue_current_state[issue.id] = 'investigate'
                scan = polling.get()
                scheduled = (scan is not None and scan[0] is owner
                             and scan[1] is asyncio.current_task())
                token = pickup_origin.set((owner, issue, admission) if scheduled else None)
                try:
                    return original_dispatch(owner, issue, attempt_num)
                finally:
                    pickup_origin.reset(token)
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
            if issue.id in owner.running:
                raise
            reason = error.args[0] if isinstance(error, Hold) and len(error.args) == 1 else None
            if type(reason) is not str:
                reason = None
            if isinstance(error, (TimeoutError, subprocess.TimeoutExpired)) or reason == "ordinary_owner_transport_timeout":
                outcome, code = "timeout", "transport_deadline"
            elif reason == "invalid_json":
                outcome, code = "invalid_response", "invalid_json"
            elif isinstance(error, Hold):
                safe = {"writable_author_existing_native_original", "writable_author_claim_changed",
                        "writable_author_already_claimed", "writable_author_admission_changed",
                        "writable_author_retained_admission_exists", "writable_author_retained_decision_changed",
                        "foo_isolation_observer_response"}
                outcome, code = "hold", reason if reason in safe else "admission_refused"
            else:
                outcome, code = "unavailable", "admission_unavailable"
            record_diagnostic("author", "author_admission", outcome, code, started)
            logger.warning('Native scoped Author admission held for %s (%s)',
                           issue.identifier, type(error).__name__)
            return None
        finally:
            admin_author.reset(marker)
            if issue.id not in owner.running:
                if previous is None:
                    owner._issue_current_state.pop(issue.id, None)
                else:
                    owner._issue_current_state[issue.id] = previous
                owner._release_slot(issue.id)

    def normal_delivery_dispatch_eligible(owner, issue, state):
        # The original Core retry checks the exact object. Passing a number or
        # looking up a new retry at dispatch would authorize a replacement.
        selected = review_retry_dispatch.get()
        if (state != 'independent-review' or selected is None
                or selected[0] is not owner or selected[1] is not asyncio.current_task()
                or selected[2] != issue.id):
            return original_eligible(owner, issue)
        entry = selected[3]
        return (owner.retry_attempts.get(issue.id) is entry
                and original_eligible(owner, issue, retry_entry=entry))

    def dispatch(owner, issue, attempt_num=None):
        if assess_only and issue.id in owner.running:
            return None
        if (owner.project_name not in projects or owner.pool is None
                or owner.pool.is_paused(owner.project_name) or not native_allowed(owner, issue, selecting=True)):
            owner._release_slot(issue.id)
            return None
        admission = select_admin_author(owner, issue)
        if admission is not None:
            return dispatch_admin_author(owner, issue, attempt_num, admission)
        if assess_only or allow_assess_admission and select_admin_assessment(owner, issue) is not None:
            return dispatch_admin_assessment(owner, issue, attempt_num)
        stages = admissions(owner, issue)
        if not stages:
            owner._release_slot(issue.id)
            return None
        state, stage = dispatch_stage(owner, issue)
        record = stages.get(state)
        delivery = select_normal_delivery_stage(owner, issue)
        if delivery is not None:
            if (record is None or record['attempt'] != dict(delivery[0].stage_attempts)[state]
                    or record.get('write_roots') or issue.id in owner.running
                    or not normal_delivery_dispatch_eligible(owner, issue, state)):
                owner._release_slot(issue.id)
                return None
            try:
                with authority_lifecycle.bind_dispatch(owner, issue, record['scope_sha256'], record, stage=state):
                    result = original_dispatch(owner, issue, attempt_num)
                    selected = owner.running.get(issue.id)
                    if selected is not None:
                        selected.native_authority_attempt_id = record['attempt']
                    return result
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
                if issue.id in owner.running:
                    raise
                logger.warning('Normal delivery stage held for %s (%s)', issue.identifier, type(error).__name__)
                owner._release_slot(issue.id)
                return None
        retry = owner.retry_attempts.get(issue.id) if attempt_num == 0 else None
        allowed, selected_recipient = select_native(owner, issue, state, stage, record,
                                                    retry=retry, attempt_num=attempt_num)
        if (not allowed or record and 'project_intake' in record
                and not automatic_stage_allowed(owner, issue, state, record, stages)):
            owner._release_slot(issue.id)
            return None
        if not managed_only and read_account_recovery is not None and stage and stage.type == 'agent':
            try:
                router.refresh_holds(read_account_recovery)
            except (OSError, sqlite3.Error, ValueError) as error:
                # Existing durable holds still apply. A missed poll cannot
                # reopen them or suspend an unrelated account.
                logger.warning('Workers AI account recovery unavailable: %s', type(error).__name__)
        if managed_only and (record is None or stage is None or stage.type != 'agent'
                             or not codex_stage(state, stage, record, selected_recipient)):
            owner._release_slot(issue.id)
            return None
        if record is None and state == 'independent-review':
            author = stages.get('investigate')
            if (author and author.get('automatic_review') is True
                    and author['project'] == owner.project_name
                    and author['scope_sha256'] == publication.scope(issue)):
                try:
                    reviewer = router.independent_reviewer(
                        owner.project_name, author['attempt'], available_projects(owner),
                        client.request_maximum, **client.reservation_options(90 if authority_lifecycle is not None else 600))
                except (OSError, sqlite3.Error, BudgetRefused) as error:
                    logger.warning('Workers AI review budget unavailable: %s', type(error).__name__)
                    reviewer = None
                if reviewer is not None:
                    try:
                        grant = marked_review_grant(owner, issue, author)
                        run = owner._issue_state_runs.get(issue.id, 1)
                        if grant is not None:
                            require(reviewer == 'UIF' and stage and stage.publication
                                    and stage.publication.get('role') == 'review',
                                    'authority_source_free_review_scope')
                            record = authorized_marked_review(owner, issue, author, grant, run)
                        else:
                            review_identity = dict(attempt=author['attempt'] + '-auto-review',
                                                   review_of=author['attempt'], reviewer_project=reviewer)
                            prepare_binding = (authority_lifecycle.bind_dispatch(
                                owner, issue, author['scope_sha256'], review_identity)
                                if authority_lifecycle is not None else nullcontext())
                            # Other reviews may prepare a Git candidate in the
                            # already-bound private worktree.
                            with prepare_binding:
                                workspace = scoped_workspace(owner, issue)
                                source = author_source(workspace, author) if 'project_intake' in author else author
                                record = prepare_review(workspace, issue, run, source, reviewer, publication)
                                if authority_lifecycle is not None:
                                    record = authority_lifecycle.prepare_source_review(issue.id, author, record)
                                record['automatic_author'] = author
                    except (OSError, ValueError, subprocess.SubprocessError) as error:
                        logger.warning('Automatic Workers AI review held: %s (%s)',
                                       issue.identifier, type(error).__name__)
        if record is None:
            retry = owner.retry_attempts.get(issue.id)
            if retry is not None and any(
                    item['project'] == owner.project_name
                    and item['scope_sha256'] == publication.scope(issue) for item in stages.values()):
                owner._schedule_retry(issue, attempt_num=retry.attempt, delay_ms=30_000,
                                      error='Waiting for owner-approved Workers AI stage')
            owner._release_slot(issue.id)
            return None
        if (record['project'] != owner.project_name
                or record['scope_sha256'] != publication.scope(issue)
                or authority_lifecycle is not None and record.get('write_roots')
                   and not authority_lifecycle.supports_source(issue.id, record)):
            owner._release_slot(issue.id)
            return None
        selected_openrouter = None
        codex_eligible = False
        if stage and stage.type == 'agent':
            try:
                if authority_lifecycle is not None and authority_lifecycle.managed_codex_original_retained(
                        issue.id, record['attempt']):
                    _idle_notify('STATUS=Stokowski blocked: original_reconciliation_pending; no new agent claim')
                    owner._release_slot(issue.id)
                    return None
                started = router.has_started(record['attempt'])
                codex_eligible = not started and codex_stage(state, stage, record, selected_recipient)
                openrouter_eligible = (not started and authority_lifecycle is not None and selected_recipient is None
                                       and ordinary_text_stage(state, stage, record))
                if openrouter_eligible:
                    selected_openrouter = authority_lifecycle.select_openrouter_text(
                        issue.id, record, retained_only=codex_eligible)
                if managed_only and selected_openrouter is not None:
                    raise BudgetRefused('Original OpenRouter request requires reconciliation')
                has_capacity = started or selected_openrouter is not None or (managed_codex is None and mode != 'cloudflare')
                if codex_eligible:
                    ready, _, original_clear = managed_codex
                    if selected_openrouter is None:
                        turn_config, _ = orchestration.merge_state_config(stage, owner.cfg.claude, owner.cfg.hooks)
                        _, seconds = managed_turn_timeout(turn_config)
                        has_capacity = ready(seconds, model=turn_config.model)
                    if (selected_openrouter is not None or not has_capacity) and not original_clear(
                            issue.id, record['attempt']):
                        _idle_notify('STATUS=Stokowski blocked: original_reconciliation_pending; no new agent claim')
                        owner._release_slot(issue.id)
                        return None
                    if not has_capacity and openrouter_eligible and not managed_only:
                        selected_openrouter = authority_lifecycle.select_openrouter_text(issue.id, record)
                        has_capacity = selected_openrouter is not None
                if not has_capacity and not managed_only:
                    options = client.reservation_options(90 if authority_lifecycle is not None else 600)
                    if authority_lifecycle is not None:
                        name = record.get('reviewer_project') or owner.project_name
                        options['usage_snapshots'] = {k: v for k, v in options['usage_snapshots'].items() if k == name}
                    has_capacity = router.can_start(owner.project_name, available_projects(owner),
                        client.request_maximum, reviewer_project=record.get('reviewer_project'), **options)
            except (OSError, ValueError, KeyError, sqlite3.Error, BudgetRefused) as error:
                logger.warning('Native provider budget unavailable: %s', type(error).__name__)
                owner._release_slot(issue.id)
                return None
            if started:
                retry = owner.retry_attempts.get(issue.id)
                if retry is not None:
                    if retry.error != 'Original Workers AI request retained for reconciliation':
                        logger.warning('Workers AI retry held for reconciliation: %s', issue.identifier)
                    retry.error = 'Original Workers AI request retained for reconciliation'
            if started or not has_capacity:
                reason = 'original_reconciliation_pending' if started else 'free_route_or_quota_unavailable'
                _idle_notify(f'STATUS=Stokowski blocked: {reason}; no new agent claim')
                owner._release_slot(issue.id)
                return None
        stock_reservation = None
        # Reserve before `bind_dispatch` can acquire a shared claim.  A full
        # stock sender must never leave a freshly claimed issue with no worker
        # merely because the task has not run far enough to set `_busy` yet.
        if managed_only and codex_eligible:
            turn_config, _ = orchestration.merge_state_config(
                stage, owner.cfg.claude, owner.cfg.hooks)
            _, seconds = managed_turn_timeout(turn_config)
            stock_reservation = authority_lifecycle.reserve_managed_codex_dispatch(
                issue, record['attempt'], seconds, model=turn_config.model)
            if stock_reservation is None:
                _idle_notify('STATUS=Stokowski blocked: free_route_or_quota_unavailable; no new agent claim')
                owner._release_slot(issue.id)
                return None
        previous = owner.running.get(issue.id)
        binding = (authority_lifecycle.bind_dispatch(owner, issue, record['scope_sha256'], record, stage=state)
                   if authority_lifecycle is not None and selected_recipient is None else nullcontext())
        # Enter before native dispatch consumes the retry or acquires custody.
        # The task it creates inherits the bound original via contextvars.
        recipient_token = recipient.set(selected_recipient)
        text_token = openrouter_selection.set((issue.id, record['attempt'], selected_openrouter)
                                              if selected_openrouter is not None else None)
        try:
            with binding:
                if authority_lifecycle is not None and record.get('write_roots'):
                    source = authority_lifecycle.source_receiver(issue.id, record)
                    if source.list()['sealed']:
                        raise ValueError('Original source candidate already checkpointed')
                reservation_context = (
                    authority_lifecycle.managed_codex_dispatch_context(stock_reservation)
                    if stock_reservation is not None else nullcontext())
                with reservation_context:
                    result = original_dispatch(owner, issue, attempt_num)
                if stock_reservation is not None:
                    _handoff_stock_dispatch_reservation(
                        owner, issue.id, previous, stock_reservation,
                        authority_lifecycle.release_managed_codex_dispatch)
                    stock_reservation = None
                if selected_recipient is not None:
                    current = owner.running.get(issue.id)
                    task = owner._tasks.get(issue.id)
                    if current is not None and current is not previous and isinstance(task, asyncio.Task):
                        current._uif_retained_recipient = True
                        selected_recipient.attempt = current

                        def release_unentered(done):
                            if not selected_recipient.started:
                                retire_unentered_worker(owner, issue, current, done)

                        task.add_done_callback(release_unentered)
                elif authority_lifecycle is not None:
                    authority_lifecycle.attach_fresh_assessment_winner(owner, issue, previous)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            if authority_lifecycle is None or owner.running.get(issue.id) is not previous:
                raise
            _idle_notify('STATUS=Stokowski blocked: native_admission_unavailable; no new agent claim')
            logger.warning('Native authority admission held for %s (%s)', issue.identifier, type(error).__name__)
            owner._release_slot(issue.id)
            return None
        finally:
            if stock_reservation is not None:
                authority_lifecycle.release_managed_codex_dispatch(stock_reservation)
            openrouter_selection.reset(text_token)
            recipient.reset(recipient_token)
        current = owner.running.get(issue.id)
        if current is not None and current is not previous and record.get('automatic_author'):
            current.workers_ai_review = record
        return result

    async def worker(owner, issue, attempt):
        started = time.monotonic()
        selected = recipient.get()
        if selected is not None:
            bound = False
            try:
                if (selected.owner is not owner or selected.issue is not issue or selected.attempt is not attempt
                        or owner.running.get(issue.id) is not attempt or attempt.state_name != selected.stage
                        or owner._tasks.get(issue.id) is not asyncio.current_task()
                        or attempt.session_id is not None or not native_allowed(owner, issue, selecting=True)
                        or not selected_stage_allowed(owner, issue, selected.record, selected.stage)
                        or not current_admission(owner, issue, attempt.state_name, selected.record)):
                    raise ValueError('Recovered native task registration changed')
                attempt.session_id = selected.claim.attempt_id
                first_entry = (authority_lifecycle.successor_first_entry if selected.stage == 'investigate'
                               else authority_lifecycle.recipient_first_entry)
                with first_entry(
                        owner, issue, selected.record['scope_sha256'], attempt, expected=selected.claim):
                    bound = True
                    with diagnostic_scope(issue, attempt):
                        record_diagnostic("native", "handoff", "authenticated", "recipient_entry_verified", started)
                        return await run_native_worker(owner, issue, attempt)
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
                if bound:
                    raise
                logger.warning('Recovered native entry held for %s (%s)', issue.identifier, type(error).__name__)
                return None
        binding = (authority_lifecycle.fresh_assessment_worker(owner, issue, attempt)
                   if authority_lifecycle is not None else nullcontext())
        with binding:
            return await run_native_worker(owner, issue, attempt)

    def retire_unentered_worker(owner, issue, attempt, task):
        issue_id = issue.id
        if (owner.running.get(issue_id) is attempt and owner._tasks.get(issue_id) is task
                and not getattr(attempt, 'settlement_record', None)):
            owner.running.pop(issue_id)
            owner._tasks.pop(issue_id)
            owner._release_slot(issue_id)
            if issue_id not in owner.retry_attempts and issue_id not in owner._pending_gates:
                owner.claimed.discard(issue_id)

    worker_clock = ContextVar("native_worker_clock", default=None)

    async def run_native_worker(owner, issue, attempt):
        worker_started = time.monotonic()
        if not native_allowed(owner, issue):
            # Native dispatch already registered this task and acquired its
            # local slot. It installs no independent done/cleanup callback.
            # The native worker/exit path can publish or retry; do not enter
            # it under revoked authority or discard an unresolved original.
            retire_unentered_worker(owner, issue, attempt, asyncio.current_task())
            return None
        context_token = context.set(owner)
        authorization_token = authorized.set(None)
        try:
            selected = recipient.get()
            if selected is not None:
                selected.started = True
            if selected is None:
                _observe_scheduler_pickup(owner, issue, attempt, pickup_origin.get(), worker_started)
            # Worker entry is distinct from admission, a provider send and its outcome.
            record_diagnostic("native", "handoff", "observed", "worker_entered", worker_started)
            clock = worker_clock.set(worker_started)
            try:
                return await original_worker(owner, issue, attempt)
            finally:
                worker_clock.reset(clock)
        finally:
            authorized.reset(authorization_token)
            context.reset(context_token)

    def active_projects():
        owner = context.get()
        binding = authorized.get()
        if binding is not None:
            issue, stage, attempt, record = binding
            issue_id = issue.id
            if (owner.running.get(issue_id) is not attempt or issue_id not in owner.claimed
                    or not native_allowed(owner, issue) or not current_admission(owner, issue, stage, record)):
                return set()
        return available_projects(owner)

    def authorize(issue, attempt, workspace):
        owner = context.get()
        if admin_author.get() is not None:
            raise BudgetRefused('Scoped Author dispatch requires an enrolled Author roster sender')
        if admin_assessment.get() is not None:
            # An unavailable or missing mixed roster must not send this
            # request through the generic configured Codex/Workers AI path.
            raise BudgetRefused('Assess-only dispatch requires the enrolled Assess roster')
        if not native_allowed(owner, issue):
            raise BudgetRefused('Exclusive native Workers AI dispatch is unavailable')
        stages = admissions(owner, issue)
        record = getattr(attempt, 'workers_ai_review', None)
        if record is None:
            record = stages.get(attempt.state_name)
        if record is None or record['project'] != owner.project_name:
            raise ValueError('Workers AI stage has no approved native binding')
        if not current_admission(owner, issue, attempt.state_name, record):
            raise ValueError('Workers AI stage authorization has changed')
        if (owner.running.get(issue.id) is not attempt
                or owner._tasks.get(issue.id) is not asyncio.current_task()
                or issue.id not in owner.claimed):
            raise ValueError('Original native task or attempt no longer holds custody')
        if owner.project_name not in active_projects():
            raise ValueError('Workers AI project is paused')
        if record['scope_sha256'] != publication.scope(issue):
            raise ValueError('Workers AI issue scope has changed since approval')
        workspace = workspace.resolve(strict=True)
        if workspace != owner.cfg.workspace.resolved_root().resolve() / issue.identifier:
            raise ValueError('Workers AI workspace is outside native custody')
        selected_recipient = recipient.get()
        successor = selected_recipient is not None and selected_recipient.stage == 'investigate'
        if selected_recipient is not None:
            task_active = (authority_lifecycle.successor_task_active if successor
                           else authority_lifecycle.recipient_task_active)
            verify_workspace = (authority_lifecycle.verify_successor_workspace if successor
                                else authority_lifecycle.verify_recipient_workspace)
            if (record != selected_recipient.record or attempt is not selected_recipient.attempt
                    or attempt.state_name != selected_recipient.stage
                    or not selected_stage_allowed(owner, issue, record, selected_recipient.stage)
                    or not task_active(issue.id, record['attempt'])
                    or verify_workspace(
                        owner, issue, record['scope_sha256'], record['attempt']) != workspace):
                raise ValueError('Original authority recipient workspace is unavailable')
        selected = record
        if 'project_intake' in record and attempt.state_name != 'independent-review':
            if not automatic_stage_allowed(owner, issue, attempt.state_name, record, stages):
                raise ValueError('Project intake continuation no longer has native authority')
            if successor:
                source = selected_recipient.claim.lease.fence.source
                selected = dict(record, source_head=source.head, branch=source.branch)
            else:
                selected = (author_source(workspace, record, establish=True) if attempt.state_name == 'investigate'
                            else checkout_source(workspace, record))

        if (managed_only and selected_recipient is None and attempt.state_name == 'investigate'
                and record.keys() == {'project', 'scope_sha256', 'attempt', 'read_paths', 'write_roots'}):
            grant = authority_lifecycle.assignment(owner.project_name, issue.id, record['scope_sha256'])
            require(getattr(grant, 'expected_grant_sha256', None) is not None
                    and record == {'project': owner.project_name, 'scope_sha256': grant.scope_sha256,
                                   'attempt': grant.attempts[0], 'read_paths': [], 'write_roots': []}
                    and authority_lifecycle.verify_workspace(owner, issue, grant) == workspace,
                    'authority_protected_ordinary_turn_binding')
            # The canonical provision record authorizes the exact issue scope,
            # never a free-form owner prompt or a second source pin.
            selected = dict(record, source_head=grant.source.head, branch=grant.source.branch,
                prompt=('Investigate this exact approved issue in the verified checkout. '
                        'This is read-only: do not change files, external state or publish. '
                        'Report findings with evidence and identify any unresolved prerequisites.\n'
                        + json.dumps({'title': issue.title, 'description': issue.description},
                                     ensure_ascii=False)))

        def git(*args):
            return subprocess.check_output(['git', '-C', str(workspace), *args], timeout=10, text=True)

        head = git('rev-parse', 'HEAD').strip()
        branch = git('branch', '--show-current').strip()
        review_binding = None
        if attempt.state_name == 'independent-review':
            review_binding = publication.read(workspace, publication.BINDING)
            run = owner._issue_state_runs.get(issue.id, 1)
            if (review_binding['issue_id'] != issue.id or review_binding['run'] != run
                    or review_binding['state'] != attempt.state_name
                    or review_binding['scope_sha256'] != record['scope_sha256']):
                raise ValueError('Native review checkpoint does not bind the admitted issue and run')
        if review_binding and review_binding['kind'] == 'git':
            if (head != review_binding['candidate'] or branch != review_binding['branch']
                    or git('show', '-s', '--format=%P', 'HEAD').strip() != record['source_head']
                    or git('rev-parse', 'HEAD^{tree}').strip() != record['candidate_tree']):
                raise ValueError('Native review checkpoint differs from the admitted candidate tree')
        elif (head != selected['source_head'] or branch != selected['branch']
              or review_binding and (review_binding['kind'] != 'source-free'
                                     or review_binding['candidate'] != issue.id)):
            raise ValueError('Workers AI attempt source has moved')
        if (review_binding is not None
                and git('status', '--porcelain', '--untracked-files=all',
                        '--', '.', ':!.stokowski').strip()):
            raise ValueError('Workers AI review requires a clean candidate worktree')
        tracked = set(filter(None, git('ls-files', '-z').split('\0')))
        paths = tuple(selected['read_paths'])
        if not set(paths) <= tracked:
            raise ValueError('Workers AI read scope includes an untracked file')
        prompt = _native_source_prompt(selected['prompt'], head, branch, review_binding)
        if attempt.state_name == 'assess':
            routing = {
                'issue': issue.identifier, 'state': attempt.state_name,
                'run': owner._issue_state_runs.get(issue.id, 1),
            }
            prompt += (
                '\nAssess readiness to start the bounded work. The owner instructions above '
                'form the authorized scope. An exclusion is not a missing input unless it '
                'prevents the bounded work itself. Do not claim implementation, tool use or '
                'tests at assessment. Use this final fenced JSON shape when approval is supported:\n'
                + json.dumps({
                    'summary': 'Explain why the bounded work can start.',
                    'verdict': 'approve',
                    'data_sources': [{'name': 'Owner-approved task scope',
                                      'how_verified': 'Describe the scope and its actual limits.'}],
                    'claims': [],
                    'verification': [],
                    'routing': dict(routing, actionable=True, ownership_clear=True,
                                    deferred=False, owner_pause=False, uncertain_effects=False,
                                    missing_inputs=[]),
                })
                + '\nFor a genuine dependency or unresolved outcome use verdict blocked or '
                'deferred, explain it, and retain the exact issue, state, and run in routing.'
            )
        if successor:
            prompt += ('\nThis bounded investigation uses the approved issue statement. '
                       'No source tools or test runner are available. Report any additional evidence '
                       'needed to deliver the requested result.\n')
        if 'project_intake' in record and attempt.state_name == 'publish':
            acceptance = publication.read(workspace, publication.RECORD)
            prompt += '\nAccepted source-free native report: ' + json.dumps(acceptance['accepted_review'])
        if authority_lifecycle is not None:
            if review_binding is not None:
                authority_lifecycle.review_candidate(issue.id, record, prompt)
            elif selected_recipient is None:
                grant = authority_lifecycle.assignment(owner.project_name, issue.id, record['scope_sha256'])
                if grant is None:
                    raise ValueError('Original authority source assignment is unavailable')
                authority_lifecycle.verify_workspace(owner, issue, grant)
        roots = tuple(record['write_roots'])
        remote_tools = None
        if authority_lifecycle is not None and roots:
            remote_tools = authority_lifecycle.source_receiver(issue.id, record).tools
        if any(not re.fullmatch(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', root)
               or any(part in {'.', '..', '.git', '.stokowski'} for part in root.split('/'))
               for root in roots):
            raise ValueError('Invalid Workers AI write scope')
        fresh_finisher = (authority_lifecycle.fresh_assessment_finisher(
            issue, record, owner._issue_state_runs.get(issue.id, 1))
            if authority_lifecycle is not None and selected_recipient is None
            and attempt.state_name == 'assess' else None)
        finish_original = fresh_finisher
        if selected_recipient is not None:
            finisher = (authority_lifecycle.successor_investigation_finisher if successor
                        else authority_lifecycle.recipient_assessment_finisher)
            finish_original = finisher(issue, record, owner._issue_state_runs.get(issue.id, 1))
            if not callable(finish_original):
                raise ValueError('Original authority recipient stage evidence is unavailable')
        if remote_tools is not None:
            finish_original = authority_lifecycle.retain_source_checkpoint(issue.id, record)
        elif authority_lifecycle is not None and record.get('source_candidate_sha256'):
            finish_original = authority_lifecycle.retain_final_review
        authorized.set((issue, attempt.state_name, attempt, record))
        thread_binding = {}
        if selected_recipient is not None:
            thread_binding['prepare_turn_thread'] = (authority_lifecycle.prepare_successor_turn_thread if successor
                                                     else authority_lifecycle.prepare_recipient_turn_thread)
        text = openrouter_selection.get()
        if text is not None:
            require(text[:2] == (issue.id, record['attempt']) and ordinary_text_stage(
                attempt.state_name, owner._states_for(issue).get(attempt.state_name), record),
                'authority_openrouter_selection_changed')
            route = text[2]
            thread_binding.update(
                openrouter_text_turn=lambda: authority_lifecycle.openrouter_result_text(
                    issue.id, route=route, prompt=prompt),
                openrouter_model=route['model'],
            )
        turn_stage = owner._states_for(issue).get(attempt.state_name) if managed_codex is not None else None
        return NativeTurnBinding(issue.id, workspace,
            Attempt(owner.project_name, record['attempt'], record.get('review_of'),
                    record.get('reviewer_project')), paths, roots, prompt,
            structured_report='project_intake' in record or 'automatic_author' in record,
            remote_tools=remote_tools, finish_original=finish_original,
            one_shot_report=selected_recipient is not None or fresh_finisher is not None,
            allow_managed_codex=bool(turn_stage and codex_stage(
                attempt.state_name, turn_stage, record, selected_recipient)), **thread_binding)

    managed_codex = None
    if authority_lifecycle is not None and authority_lifecycle.managed_codex is not None:
        managed_codex = (authority_lifecycle.managed_codex_ready, authority_lifecycle.dispatch_managed_codex,
                         authority_lifecycle.managed_codex_original_clear)
    install_native_runner(runner, orchestration, mode=mode, client=client,
                          authorize_turn=authorize, codex_available=codex_available,
                          active_projects=active_projects, managed_codex=managed_codex)
    orchestration.Orchestrator._dispatch = dispatch
    orchestration.Orchestrator._is_eligible = eligible
    orchestration.Orchestrator._run_worker = worker

    if protect_author_settlement:
        owner_type = orchestration.Orchestrator
        native_announce = owner_type._announce_state
        native_report = owner_type._publish_run_report
        native_exit = owner_type._on_worker_exit
        native_save = owner_type._save_settlement
        native_resume = owner_type._resume_settlement
        delivery_resuming = ContextVar('normal_delivery_native_resume', default=None)

        def selected_author(owner, issue):
            resumed = delivery_resuming.get()
            if resumed is not None and resumed[:2] == (owner, issue):
                return False
            selection = admin_author.get()
            return selection is not None and selection[0] is owner and selection[1] == issue.id

        def marked_author(attempt):
            resumed = delivery_resuming.get()
            if resumed is not None and resumed[2] is attempt:
                return False
            record = getattr(attempt, 'settlement_record', None)
            return type(record) is dict and 'scoped_author_original' in record

        async def resume_native_delivery(owner, issue, attempt, proof):
            require(owner.running.get(issue.id) is attempt
                    and owner._tasks.get(issue.id) is asyncio.current_task()
                    and attempt.state_name == 'investigate'
                    and owner._issue_current_state.get(issue.id) == 'investigate',
                    'normal_delivery_native_owner_changed')
            from ..stokowski_normal_candidate_checkpoint import _joined_read

            current = await _joined_read(lambda: authority_lifecycle.install_normal_delivery(
                owner, issue, attempt, proof))
            require(owner.running.get(issue.id) is attempt
                    and owner._tasks.get(issue.id) is asyncio.current_task(),
                    'normal_delivery_native_owner_changed')
            pair = authority_lifecycle._running.set((proof.assignment, current))
            checkpoint = authority_lifecycle._review_checkpoint_context.set((owner, issue,
                admissions(owner, issue)['investigate']))
            resumed = delivery_resuming.set((owner, issue, attempt))
            try:
                # Rejoin the installed Core report and transition functions.
                # The authenticated expanded grant now owns those effects;
                # a model/transport acknowledgement cannot reach this branch.
                await native_report(owner, issue, attempt, proof.workspace, 'investigate')
                if not getattr(attempt, 'report_posted', False):
                    return False
                require(attempt.status in {'succeeded', 'settling'},
                        'normal_delivery_author_terminal_changed')
                attempt.status = 'succeeded'
                await native_exit(owner, issue, attempt)
                return (owner.running.get(issue.id) is not attempt
                        and owner._issue_current_state.get(issue.id) == 'independent-review')
            finally:
                delivery_resuming.reset(resumed)
                authority_lifecycle._review_checkpoint_context.reset(checkpoint)
                authority_lifecycle._running.reset(pair)

        async def settle_scoped_author(owner, issue, attempt, admission):
            scope = (diagnostic_scope(issue, admission, assignment=True) if admission is not None
                     else diagnostic_scope(issue, attempt, retained=True))
            with scope:
                return await settle_original(owner, issue, attempt, admission)

        async def settle_original(owner, issue, attempt, admission):
            started = time.monotonic()
            record = getattr(attempt, 'settlement_record', None)
            delivery = type(record) is dict and record.get('scoped_author_delivery') is True
            reason = "author_continuation_entered" if delivery else "author_terminal_entered"
            if delivery and record.get("original_status") == "failed":
                record_diagnostic("author", "settlement", "hold", "author_original_failed", started)
            if delivery:
                # During a cold read only an existing protected no-start terminal
                # can prove the outcome. A failed settlement is just a lookup key.
                live = getattr(attempt, "native_author_no_start", None)
                lookup = admission is None and (
                    record.get("original_status") == "failed"
                    or record.get("provider_outcome") == "not-invoked"
                    or "scoped_author_no_start" in record)
                if lookup or live in ("no-route", "confirmed-not-invoked"):
                    from ..stokowski_writable_author_runtime import no_start_lookup
                    if not no_start_lookup(record, attempt):
                        record_diagnostic("author", "settlement", "hold", "author_no_start_routing_invalid", started)
                        return False
                    delivery = False
                    reason = "author_no_start_observation"
            settle = continue_author_dispatch if delivery else settle_author_dispatch
            if settle is None:
                record_diagnostic("author", "settlement", "hold", "author_settlement_not_bound", started)
                return False
            record_diagnostic("author", "settlement", "observed", reason, started)
            try:
                settled = (await settle(owner, issue, attempt, admission, resume_native_delivery)
                           if delivery else await settle(owner, issue, attempt, admission))
            except asyncio.CancelledError:
                record_diagnostic("author", "settlement", "cancelled", "author_settlement_cancelled", started)
                raise
            except Exception as error:
                record_diagnostic("author", "settlement", "unavailable", "author_settlement_exception",
                                  started, error=error)
                raise
            if settled is True:
                record_diagnostic("author", "settlement", "observed", "author_settlement_returned", started)
            else:
                record_diagnostic("author", "settlement", "hold", "author_settlement_pending", started)
            record = getattr(attempt, 'settlement_record', None)
            release_key = 'scoped_delivery_release_sha256' if delivery else 'scoped_author_release_sha256'
            request = getattr(owner, '_uif_request_refill', None)
            if (settled is True and type(record) is dict and record.get('phase') == 'complete'
                    and type(record.get(release_key)) is str
                    and re.fullmatch(r'[a-f0-9]{64}', record[release_key])
                    and owner.running.get(issue.id) is not attempt and callable(request)):
                # The enrolled callback has retained the exact release and
                # completed Native bookkeeping. Wake the existing intake;
                # never derive refill permission from a transport reply.
                request()
                record_diagnostic("author", "refill", "observed", "author_release_wake", started,
                                  operation=record[release_key])
            return settled

        def save_author_settlement(owner, issue, record):
            if selected_author(owner, issue):
                selection = admin_author.get()[2]
                marker = {'attempt_id': selection.assignment.attempts[0],
                          'scope_sha256': selection.assignment.scope_sha256,
                          'workspace_sha256': selection.placement_sha256}
                require(type(record) is dict and record.get('state') == 'investigate'
                        and record.get('issue_id') == issue.id
                        and record.get('scope_sha256') == marker['scope_sha256']
                        and record.get('scoped_author_original', marker) == marker,
                        'scoped_author_settlement_binding_changed')
                record['scoped_author_original'] = marker
                if not assess_only:
                    require(record.get('scoped_author_delivery', True) is True,
                            'scoped_author_delivery_changed')
                    record['scoped_author_delivery'] = True
                if record.get('provider_outcome') == 'not-invoked' and not record.get('scoped_author_release_sha256'):
                    # Confirmed no-start still owes exact scoped Control settlement.
                    record['phase'] = 'report-unknown'
            proof_reader = getattr(authority_lifecycle, 'normal_delivery_proof', None)
            if callable(proof_reader):
                proof = proof_reader(issue.id)
                if proof is not None:
                    record['normal_delivery_control_request_id'] = proof.control_request_id
                    record['normal_delivery_receipt_sha256'] = proof.receipt_sha256
                    selected = dict(proof.stage_attempts).get(record.get('state'))
                    if selected is not None:
                        record['normal_delivery_authority_attempt_id'] = selected
            return native_save(owner, issue, record)

        async def resume_author_settlement(owner, issue, attempt):
            record = getattr(attempt, 'settlement_record', None)
            if (type(record) is dict and record.get('normal_delivery_control_request_id')
                    and not marked_author(attempt)):
                try:
                    proof = authority_lifecycle.normal_delivery_proof(issue.id)
                    if proof is None:
                        authority_lifecycle.request_normal_delivery_restore(owner, issue, record['scope_sha256'])
                        return False
                except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                    return False
            if marked_author(attempt):
                # Recover only the marked Native/Control original, never the ordinary path.
                return await settle_scoped_author(owner, issue, attempt, None)
            return await native_resume(owner, issue, attempt)

        async def announce_state(owner, issue, state, run, *args, **kwargs):
            if selected_author(owner, issue):
                return None
            return await native_announce(owner, issue, state, run, *args, **kwargs)

        async def publish_run_report(owner, issue, attempt, workspace, state, *args, **kwargs):
            if selected_author(owner, issue) or marked_author(attempt):
                return None  # Result is retained by the exact scoped exit port.
            return await native_report(owner, issue, attempt, workspace, state, *args, **kwargs)

        async def on_worker_exit(owner, issue, attempt):
            if not selected_author(owner, issue):
                if marked_author(attempt):
                    return False
                return await native_exit(owner, issue, attempt)
            if (owner.running.get(issue.id) is not attempt
                    or owner._tasks.get(issue.id) is not asyncio.current_task()
                    or attempt.state_name != 'investigate'):
                return None
            _observe_author_exit(attempt, worker_clock.get() or time.monotonic())
            if (getattr(attempt, 'native_author_no_start', None) == 'no-route'
                    and getattr(attempt, 'settlement_record', None) is None):
                record = owner._new_settlement(issue, attempt)
                record['phase'] = 'report-unknown'
                owner._save_settlement(issue, record)
            # Never let a scoped Author terminal enter normal Review/Publish
            # transitions or the unbounded retry handler. The protected
            # settlement port owns terminal/no-start custody and reconciliation.
            return await settle_scoped_author(owner, issue, attempt, admin_author.get()[2])

        owner_type._announce_state = announce_state
        owner_type._publish_run_report = publish_run_report
        owner_type._on_worker_exit = on_worker_exit
        owner_type._save_settlement = save_author_settlement
        owner_type._resume_settlement = resume_author_settlement

    if assess_only:
        original_retry = orchestration.Orchestrator._handle_retry

        async def handle_retry(owner, issue_id, expected=None):
            if owner.project_name == 'UIF':
                # The original handler reads Linear and can retire/replace a
                # retry before it checks pool pause or dispatch eligibility.
                # Assess-only admits fresh originals, not existing retries.
                return None
            return await original_retry(owner, issue_id, expected)

        orchestration.Orchestrator._handle_retry = handle_retry
    elif continue_author_dispatch is not None and normal_delivery_ready is not None:
        original_retry = orchestration.Orchestrator._handle_retry

        async def handle_review_retry(owner, issue_id, expected=None):
            entry = owner.retry_attempts.get(issue_id)
            if (owner.project_name != 'UIF' or entry is None
                    or expected is not None and expected is not entry):
                return await original_retry(owner, issue_id, expected)
            marker = review_retry_dispatch.set((owner, asyncio.current_task(), issue_id, entry))
            try:
                return await original_retry(owner, issue_id, expected)
            finally:
                review_retry_dispatch.reset(marker)

        orchestration.Orchestrator._handle_retry = handle_review_retry

    admission_entries = {}
    if ordinary_owner_admission is not None:
        from .ordinary_owner_transport import ADMISSION_BATCH_LIMIT

        owner_type = orchestration.Orchestrator
        original_refresh = owner_type._refresh_management_holds
        original_tick = owner_type._tick
        original_stop = owner_type.stop
        if not all(map(iscoroutinefunction, (original_refresh, original_tick))):
            raise ValueError('Expected the installed native polling and hold readers')
        prepare_retained_hold = getattr(authority_lifecycle, 'retained_ordinary_claim_hold_probe', None)
        # The owner port is advisory and may wait on a paced external reader
        # for up to its transport deadline. Keep notifications outside the
        # intake tick, but use one shared FIFO drain so the two project scans
        # never create a fleet of slow owner calls.
        admission_queue = OrderedDict()
        admission_drain_task = None
        stopping_owners = set()
        tick_locks = {}
        refill_tasks = {}
        refill_requested = set()
        admission_capacity = 64

        def observe_capacity(owner):
            nonlocal admission_capacity
            configured = getattr(getattr(getattr(owner, 'cfg', None), 'agent', None),
                                 'max_concurrent_agents', None)
            if type(configured) is int and configured > 0:
                admission_capacity = min(admission_capacity, configured)

        def select_owner_notifications():
            batch_size = 1 if owner_admit_batch is None else ADMISSION_BATCH_LIMIT
            batch = []
            seen = set()
            while admission_queue and len(batch) < batch_size:
                key = next(iter(admission_queue))
                if key[:2] in seen:
                    break
                owner, issue, hint, finished = admission_queue.pop(key)
                # Recheck local eligibility immediately before the
                # protected notification. Only the owner can act.
                try:
                    if owner not in stopping_owners and fresh_ordinary_candidate(owner, issue):
                        batch.append((key, issue, hint, finished))
                        seen.add(key[:2])
                        continue
                except Exception as error:
                    logger.warning('Ordinary owner admission held for %s (%s)',
                                   issue.identifier, type(error).__name__)
                admission_entries.pop(key, None)
                finished.set()
            return batch

        async def drain_owner_notifications():
            nonlocal admission_drain_task
            try:
                while admission_queue:
                    with _native_retirement_admission() as admitted:
                        if admitted:
                            batch = select_owner_notifications()
                    if not admitted:
                        # Retain the selected hints in their existing order.
                        # The receiving Control action fences its own writes.
                        await asyncio.sleep(0.1)
                        continue
                    if not batch:
                        continue
                    try:
                        if owner_admit_batch is None:
                            await ordinary_owner_admission(batch[0][2])
                        else:
                            await owner_admit_batch(tuple(hint for _, _, hint, _ in batch))
                    except asyncio.CancelledError:
                        raise
                    except Exception as error:
                        for _, issue, _, _ in batch:
                            logger.warning('Ordinary owner admission held for %s (%s)',
                                           issue.identifier, type(error).__name__)
                    finally:
                        for key, _, _, finished in batch:
                            entry = admission_entries.pop(key, None)
                            finished.set()
                            if entry is None:
                                continue
                            owner, issue, _, _ = entry
                            try:
                                # A transport ACK (or lost ACK) is not admission.
                                # Only the existing protected assignment reader
                                # can make this issue eligible for the next tick.
                                # Re-observe after either outcome so a committed
                                # owner publication need not await a timer poll.
                                if owner not in stopping_owners and admissions(owner, issue):
                                    request_refill(owner)
                            except (OSError, ValueError, KeyError, RuntimeError) as error:
                                logger.warning('Ordinary admission readback deferred for %s (%s)',
                                               issue.identifier, type(error).__name__)
            finally:
                admission_drain_task = None

        def schedule_owner_notification(owner, issue, hint):
            nonlocal admission_drain_task
            observe_capacity(owner)
            key = (hint.project, hint.issue_id, hint.scope_sha256)
            if key in admission_entries:
                return
            if len(admission_entries) >= admission_capacity:
                logger.warning('Ordinary owner admission queue full; holding %s', issue.identifier)
                return
            finished = asyncio.Event()
            admission_entries[key] = (owner, issue, hint, finished)
            admission_queue[key] = admission_entries[key]
            if admission_drain_task is None or admission_drain_task.done():
                admission_drain_task = asyncio.create_task(drain_owner_notifications())

        async def stop(owner):
            stopping_owners.add(owner)
            refill_requested.discard(owner)
            refill = refill_tasks.pop(owner, None)
            if refill is not None:
                refill.cancel()
                await asyncio.gather(refill, return_exceptions=True)
            # Drop unsent hints for this owner. Let its bounded in-flight
            # transport finish before stopping the Native readers it can use.
            for key, (bound_owner, _, _, finished) in tuple(admission_queue.items()):
                if bound_owner is owner:
                    admission_queue.pop(key, None)
                    admission_entries.pop(key, None)
                    finished.set()
            for bound_owner, _, _, finished in tuple(admission_entries.values()):
                if bound_owner is owner:
                    await finished.wait()
            await original_stop(owner)
            tick_locks.pop(owner, None)

        def fresh_ordinary_candidate(owner, issue):
            if (assess_only or owner.project_name not in projects or owner.pool is None
                    or owner.pool.is_paused(owner.project_name)
                    or not owner._has_slot()[0] or not native_allowed(owner, issue, selecting=True)
                    or not original_eligible(owner, issue)
                    or issue.id in owner._input_hold_repairs
                    or owner._issue_state_runs.get(issue.id, 1) != 1
                    or owner._entry_state_for(issue) != 'investigate' or admissions(owner, issue)):
                return False
            state, stage = dispatch_stage(owner, issue)
            if fresh_issue_selection is not None and owner.project_name == fresh_issue_selection.project:
                return (state == 'investigate'
                        and fresh_issue_selection.allows_status(owner, issue, state_key=orchestration.state_key)
                        and fresh_issue_selection.allows_stage(stage))
            if orchestration.state_key(issue.state) not in {'todo', 'ready', 'active', 'inprogress'}:
                return False
            return (state == 'investigate' and stage is not None and stage.type == 'agent'
                    and stage.session == 'fresh' and not stage.admission_review
                    and not getattr(stage.hooks, 'on_stage_enter', None)
                    and codex_stage(state, stage, {'write_roots': []}, None))

        def flush_tick_admissions(owner, pending):
            """Move one scan's locally eligible hints into the shared drain."""
            for issue, hint in pending.values():
                schedule_owner_notification(owner, issue, hint)
            pending.clear()

        async def tick(owner):
            lock = tick_locks.setdefault(owner, asyncio.Lock())
            async with lock:
                if owner in stopping_owners:
                    return None
                # Discover every candidate in this one native scan before
                # starting the owner notification drain.  The underlying
                # scanner yields while reading each issue, so starting the
                # drain from ``refresh`` would otherwise turn the optional
                # batch transport back into one authority read per issue.
                # This is a scan-completion boundary, not a timer or a cached
                # authority decision: the drain still rechecks each local
                # candidate immediately before its fresh owner observation.
                pending = {}
                saved = polling.set((owner, asyncio.current_task(), set(), {}, pending))
                try:
                    return await original_tick(owner)
                finally:
                    polling.reset(saved)
                    flush_tick_admissions(owner, pending)

        def request_refill(owner):
            if (owner in stopping_owners or owner.pool is None
                    or owner.pool.is_paused(owner.project_name)):
                return False
            # A second release/publication can arrive while a tick is reading
            # Linear. Retain that wake until a scan beginning after it runs;
            # dropping it here can strand an admitted successor until polling.
            refill_requested.add(owner)
            if owner in refill_tasks:
                return True

            async def refill():
                try:
                    while owner in refill_requested:
                        refill_requested.discard(owner)
                        if (owner in stopping_owners or owner.pool is None
                                or owner.pool.is_paused(owner.project_name)):
                            return
                        await tick(owner)
                except (OSError, ValueError, RuntimeError) as error:
                    logger.warning('Ordinary refill deferred for %s (%s)',
                                   owner.project_name, type(error).__name__)
                finally:
                    refill_tasks.pop(owner, None)

            refill_tasks[owner] = asyncio.create_task(refill())
            return True

        async def refresh(owner, candidates, *, snapshots=None):
            await original_refresh(owner, candidates, snapshots=snapshots)
            bound = polling.get()
            if (bound is None or bound[0] is not owner or bound[1] is not asyncio.current_task()
                    or len(candidates) != 1 or owner in stopping_owners):
                return
            issue = candidates[0]
            if (callable(prepare_retained_hold) and owner.project_name in projects
                    and owner.pool is not None and not owner.pool.is_paused(owner.project_name)
                    and original_eligible(owner, issue)):
                try:
                    probe = prepare_retained_hold(owner.project_name, issue.id, publication.scope(issue))
                    if probe is not None:
                        # A historical recovery read can block the remainder
                        # of this scan. Preserve the existing non-starvation
                        # behavior for fresh candidates already observed;
                        # ordinary scans still coalesce at their completion.
                        flush_tick_admissions(owner, bound[4])
                        if await asyncio.to_thread(probe) is True:
                            bound[3][issue.id] = issue
                            logger.info('Retained ordinary claim held for historical recovery: %s', issue.identifier)
                            return
                except (OSError, ValueError, KeyError, RuntimeError):
                    # The ordinary path still validates every effect itself.
                    # An inconclusive observation cannot choose a recovery path.
                    pass
            if not snapshots:
                return
            snapshot = snapshots.get(issue.id)
            if snapshot is None or snapshot[0] is not issue or issue.id in bound[2]:
                return
            try:
                # A Backlog observation can cache the assessment entry without
                # starting a run. Use the current Todo snapshot to replace only
                # that provisional state. Keep every tracked or retained run.
                configured_fresh = (fresh_issue_selection is not None
                                    and owner.project_name == fresh_issue_selection.project)
                if (managed_only and not assess_only
                        and (fresh_issue_selection.allows_status(
                            owner, issue, state_key=orchestration.state_key, include_active=False)
                             if configured_fresh else orchestration.state_key(issue.state) in {'todo', 'ready'})
                        and owner._intake_snapshot_custody(issue.id)
                            == (None, None, False, None, 'assess', 1, None)
                        and issue.id not in owner.retry_attempts
                        and original_eligible(owner, issue)
                        and owner._entry_state_for(issue) == 'investigate'
                        and not admissions(owner, issue)
                        and orchestration.parse_latest_tracking(snapshot[1]) is None
                        and not os.path.lexists(owner._settlement_path(issue))):
                    owner._issue_current_state[issue.id] = 'investigate'
                if not fresh_ordinary_candidate(owner, issue):
                    return
                hint = OrdinaryAdmissionCandidate(owner.project_name, issue.id, publication.scope(issue))
                bound[2].add(issue.id)
                # This is a request to independently verify/observe the
                # owner's original. It is not a claim or an inline owner role.
                # Queue it only after this native scan has completed so the
                # existing bounded transport can carry an actual batch.
                if owner_admit_batch is None:
                    schedule_owner_notification(owner, issue, hint)
                else:
                    bound[4][issue.id] = (issue, hint)
            except (OSError, ValueError, KeyError, RuntimeError) as error:
                logger.warning('Ordinary owner admission held for %s (%s)',
                               issue.identifier, type(error).__name__)

        owner_type._refresh_management_holds = refresh
        owner_type._tick = tick
        owner_type.stop = stop
        owner_type._uif_fresh_ordinary_candidate = fresh_ordinary_candidate
        owner_type._uif_request_refill = request_refill

    if FILE_ENV in os.environ or PIN_ENV in os.environ:
        owner_type = orchestration.Orchestrator
        _install_native_retirement_admission(owner_type, guard_reconcile=managed_only)
        original_snapshot = getattr(owner_type, 'get_state_snapshot', None)
        if managed_only and callable(original_snapshot):
            @wraps(original_snapshot)
            def state_snapshot(owner):
                state = original_snapshot(owner)
                # These callbacks are registered in the enrolled adapters
                # on the same owner loop as Core's tracked tasks.
                restores = authority_lifecycle._normal_delivery_restore_tasks
                broker = authority_lifecycle._ordinary_native_broker
                notices = broker._settlement_events if broker is not None else ()
                state['counts']['tracked_tasks'] += (
                    sum(bound is owner for bound, _, _ in restores)
                    + sum(bound is owner for bound, _, _, _ in admission_entries.values())
                    + sum(project == owner.project_name for project, _, _ in notices))
                return state

            owner_type.get_state_snapshot = state_snapshot
        manager_type = orchestration.MultiOrchestrator
        # RestartPause owns and checks its enrolled method identities. It
        # composes the guards itself when mounted.
        if not hasattr(manager_type, '_uif_pause_guard'):
            for name in ('resume', 'toggle'):
                operation = getattr(manager_type, name, None)
                if callable(operation):
                    setattr(manager_type, name, _guard_native_resume(operation, toggle=name == 'toggle'))

    async def start(owner):
        if managed_only and hasattr(owner, 'config') and hasattr(owner, 'pool'):
            logger.info('Stokowski native project configuration: %s',
                        native_project_configuration(owner, projects))
        if provider_discovery is None:
            return await _start_with_shutdown(owner, original_start)
        # The advisory hook exists only in this configured service lifecycle.
        runtime = orchestration.MultiOrchestrator
        hooks = {
            'uif_select_provider': staticmethod(provider_discovery.select),
            'uif_provider_roster': staticmethod(provider_discovery.roster),
        }
        if authority_lifecycle is not None:
            hooks['uif_send_openrouter_original'] = staticmethod(authority_lifecycle.send_openrouter)
            hooks['uif_openrouter_text_turn'] = staticmethod(authority_lifecycle.openrouter_text_turn)
        if any(name in vars(runtime) for name in hooks):
            raise RuntimeError('Provider discovery launcher already installed')
        for name, hook in hooks.items():
            setattr(runtime, name, hook)
        try:
            roster = provider_discovery.roster()
            from ..provider_candidates import diagnostic_status
            logger.info('Stokowski provider candidate status: %s', diagnostic_status(roster))
            logger.info('Stokowski provider roster configured: %s',
                        tuple(route_id for route_id, _ in roster['route_readers'])
                        + tuple(item['route_id'] for item in roster['metadata_candidates']))
            return await _start_with_shutdown(
                owner, lambda _: provider_discovery.run(lambda: original_start(owner)))
        finally:
            for name, hook in hooks.items():
                if vars(runtime).get(name) is hook:
                    delattr(runtime, name)

    orchestration.MultiOrchestrator.start = start
