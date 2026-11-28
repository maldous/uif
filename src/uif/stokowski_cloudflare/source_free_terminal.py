"""Factual retirement of one verified published original, without a tracker writer."""
import asyncio
from dataclasses import asdict
from hashlib import sha256
from inspect import getsource
import os
from pathlib import Path
import stat

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, decode, digest, require, wire
from .intake import intake_identity


_LIMIT = 512 * 1024
_PINS = {
    '_adopt_workflow_from_tracking': '3d753602dd286bed8b92ec889a49607555e906a589796a0d13b18d240beb3c30',
    '_observe_terminal': '7a4d04b5824ea78596adc52a2eb9ada05aa9b05c464fba47fc59c5ba642672e9',
    '_save_settlement': '5d971ceb3f2aa0877f8fffbc036998afd90b3afdcbd0e6b63f7f095cba2dad7d',
    '_finish_worker_bookkeeping': '99cf84bf4e86208b799b6c938b97fe793de518ae8548d63c0715453febb18eb4',
}
_MUTABLE = frozenset({'phase', 'error', 'terminal_retired', 'terminal_readback'})


def _stable(record):
    return {key:value for key,value in record.items() if key not in _MUTABLE}


def _native_bytes(path, publication):
    require(path.resolve(strict=True) == path, 'authority_terminal_native_path')
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1
            and not info.st_mode & 0o002 and 0 < info.st_size <= _LIMIT,
            'authority_terminal_native_custody')
    raw = publication._read_regular_bytes(path, max_bytes=_LIMIT, expected_size=info.st_size)
    final = path.lstat()
    identity = lambda value:(value.st_dev,value.st_ino,value.st_mode,value.st_uid,value.st_nlink,
                             value.st_size,value.st_mtime_ns,value.st_ctime_ns)
    require(identity(info) == identity(final) and path.resolve(strict=True) == path,
            'authority_terminal_native_changed')
    return raw


class SourceFreeTerminalRecovery:
    def __init__(self, orchestration, composition):
        self.native, self.composition = orchestration, composition
        self.methods = {name:getattr(orchestration.Orchestrator, name, None) for name in _PINS}
        try:
            self.qualified = all(not hasattr(getattr(orchestration.Orchestrator, name), '__wrapped__')
                and sha256(getsource(getattr(orchestration.Orchestrator, name)).encode()).hexdigest() == pin
                for name,pin in _PINS.items())
        except (AttributeError, OSError, TypeError):
            self.qualified = False

    def _name(self, grant):
        return grant.claim(self.composition.remote.identity).request_id + '.source-free-terminal'

    def _route(self, owner, issue, record):
        if record.get('state') != 'publish' or getattr(owner, 'project_name', None) != 'OffMenu':
            return None
        item = self.composition.installation()['assignments'].get(issue.id)
        if type(item) is not dict or type(item.get('fresh_assessment')) is not dict:
            return None
        run = record.get('run')
        if type(run) is not int or run < 1:
            return None
        scope = record.get('scope_sha256')
        grant = self.composition.assignment('OffMenu', issue.id, scope)
        if grant is None:
            return None
        identity = intake_identity('OffMenu', issue.id, scope, run)
        author = f'cf-intake-{identity}-investigate'
        reviewer = author + '-auto-review'
        publisher = f'cf-intake-{identity}-publish'
        if (record.get('session_id') != publisher or publisher not in grant.attempts
                or author not in grant.attempts or reviewer not in grant.attempts
                or item['fresh_assessment'].get('attempt_id') != f'cf-intake-{identity}-assess'
                or item.get('review_of', {}).get(reviewer) != author or item.get('source_overlays')):
            return None
        if record.get('event') != 'complete':
            return None
        states = owner._states_for(issue)
        stage, target = states.get('publish'), states.get(record.get('target'))
        if target is None or target.type != 'terminal':
            return None
        require(self.qualified and stage is not None and type(stage.publication) is dict
                and stage.publication.get('role') == 'publish' and target is not None and target.type == 'terminal'
                and record.get('event') == 'complete' and stage.transitions.get('complete') == record.get('target'),
                'authority_terminal_native_route')
        return grant, item

    def _workspace(self, owner, issue, grant, item):
        path = Path(item['workspace_binding']['path'])
        require(self.composition.verify_workspace(owner, issue, grant) == path,
                'authority_terminal_workspace')
        return path

    def _current(self, owner, issue, grant, item, publisher):
        require(owner.pool is not None and not owner.pool.is_paused(owner.project_name),
                'authority_terminal_paused')
        status = self.composition.remote.status()
        require(not status['stopped'], 'authority_terminal_paused')
        current = self.composition.remote.read_claim('OffMenu', publisher, True)
        original = self.composition.remote.original_lease(grant)
        require(current is not None and current.lease.fence == original.fence
                and current.lease.fence.coordinator_epoch == grant.expected_coordinator_epoch == status['coordinator_epoch'] and current.attempt_id == publisher
                and current.lease.fence.scope == grant.scope and current.lease.fence.source == grant.source
                and current.lease.fence.owner_session == self.composition.remote.identity.session_id
                and self.composition.remote.clock().timestamp() < current.lease.expires_at,
                'authority_terminal_current_claim')
        return current

    def _publication(self, owner, issue, record, path):
        publication = self.native.publication_mod
        value = decode(_native_bytes(path / publication.RECORD, publication), limit=_LIMIT)
        binding = value.get('binding')
        require(type(binding) is dict and binding.get('kind') == 'source-free'
                and binding.get('issue_id') == issue.id and binding.get('issue') == issue.identifier
                and binding.get('candidate') == issue.id and binding.get('run') == record['run']
                and binding.get('scope_sha256') == record['scope_sha256'] == publication.scope(issue)
                and 'acceptance_kind' not in value and publication.source_free_clean(path)
                and publication.full_accept(value.get('accepted_review'), binding)
                and publication.full_accept(record.get('report'), binding),
                'authority_terminal_source_free_publication')
        receipt = {'binding':binding, 'kind':'source-free', 'native_issue_id':issue.id,
                   'accepted_review_readback':True}
        disposition = record.get('post_disposition')
        require(type(disposition) is dict and disposition.get('event') == 'complete'
                and disposition.get('target') == record['target'] and disposition.get('publication_event') == 'complete'
                and disposition.get('error') is None
                and wire(disposition.get('publication_receipt')) == wire(receipt)
                and wire(value.get('publication_receipt')) == wire(receipt)
                and wire(record['report'].get('publication_receipt')) == wire(receipt)
                and wire(disposition.get('report')) == wire(record['report'])
                and record.get('publication_event') == 'complete' and record.get('report_posted') is True
                and type(record.get('expected_report_body')) is str
                and value.get('source_free_report_body') == record['expected_report_body'],
                'authority_terminal_final_report')
        return value

    @staticmethod
    def _observation_matches(owner, issue_id, record):
        observed = getattr(owner, '_terminal_observed', {}).get(issue_id)
        return observed is None or (record.get('phase') == 'complete' and record.get('terminal_retired') is True
            and type(record.get('terminal_readback')) is dict and observed.get('run') == record.get('run')
            and observed.get('state') == record['terminal_readback'].get('state'))

    def _owner(self, owner, issue, attempt, record, task, run):
        require(self._observation_matches(owner, issue.id, record) and asyncio.current_task() is task and isinstance(task, asyncio.Task)
                and not task.done() and not task.cancelling() and owner._tasks.get(issue.id) is task
                and owner.running.get(issue.id) is attempt and attempt.settlement_record is record
                and attempt.session_id == record['session_id'] and attempt.state_name == 'publish'
                and owner._issue_state_runs.get(issue.id, 1) == run
                and owner._issue_current_state.get(issue.id) in ('publish', record['target'])
                and issue.id in owner.claimed and issue.id not in owner._pending_gates
                and issue.id not in owner.completed and owner.pool is not None
                and not owner.pool.is_paused(owner.project_name), 'authority_terminal_native_owner')

    async def resume(self, owner, issue, attempt):
        from .native_composition import (_handoff_directory, _retained_handoff_bytes,
            _retain_handoff_original, workspace_recovery_digest)
        record = getattr(attempt, 'settlement_record', None)
        if type(record) is not dict:
            return None
        selected = self._route(owner, issue, record)
        if selected is None:
            return None
        grant, item = selected
        item_sha, run, task = digest(item), record['run'], asyncio.current_task()
        self._owner(owner, issue, attempt, record, task, run)
        path = self._workspace(owner, issue, grant, item)
        current = await asyncio.to_thread(self._current, owner, issue, grant, item, record['session_id'])
        journal, name = path / '.git/uif-original-effects', self._name(grant)
        try:
            with _handoff_directory(journal) as fd:
                fact_raw = _retained_handoff_bytes(fd, name, _LIMIT)
        except FileNotFoundError:
            fact_raw = None
        if fact_raw is None:
            pair = self.composition._running.get()
            recovery_pin = item.get('recovered_tree_sha256')
            pinned = False
            if recovery_pin is not None:
                pinned_sha(recovery_pin)
                pinned = recovery_pin == workspace_recovery_digest(path)
            require((not record.get('attempted') and pair is not None and pair[0] == grant
                    and pair[1].attempt_id == current.attempt_id and pair[1].lease.fence == current.lease.fence) or pinned,
                    'authority_terminal_trusted_checkpoint_required')
            publication = self._publication(owner, issue, record, path)
            observed = await asyncio.to_thread(self.composition.observe_stage_report,
                current.lease.fence, record['session_id'], record['expected_report_body'])
            require(observed is not None, 'authority_terminal_report_unknown')
            self._owner(owner, issue, attempt, record, task, run)
            require(digest(self.composition.installation()['assignments'].get(issue.id)) == item_sha
                    and (await asyncio.to_thread(self._current, owner, issue, grant, item, record['session_id'])).lease.fence == current.lease.fence
                    and self._workspace(owner, issue, grant, item) == path
                    and decode(_native_bytes(path / '.stokowski/settlement.json', self.native.publication_mod), limit=_LIMIT) == record
                    and self._publication(owner, issue, record, path) == publication,
                    'authority_terminal_checkpoint_changed')
            snapshot = {key:getattr(issue, key) for key in ('id','identifier','title','description','state','labels')}
            require(type(snapshot['labels']) is list and all(type(label) is str for label in snapshot['labels']),
                    'authority_terminal_issue_snapshot')
            fact = {'schema':'uif.verified-source-free-terminal/1', 'fence':asdict(current.lease.fence),
                'assignment_sha256':item_sha, 'issue':snapshot, 'run':run,
                'workflow':owner._workflow_name_for(issue), 'settlement':_stable(record),
                'publication_sha256':digest(publication), 'posted_comment_id':observed[0],
                'posted_receipt_sha256':observed[1].receipt_sha256,
                'workspace_sha256':workspace_recovery_digest(path, exclude_native_settlement=True)}
            _retain_handoff_original(journal, name, wire(fact), _LIMIT)
            fact_raw = wire(fact)
        fact = decode(fact_raw, limit=_LIMIT)
        require(fact.get('schema') == 'uif.verified-source-free-terminal/1'
                and fact.get('fence') == asdict(current.lease.fence) and fact.get('assignment_sha256') == item_sha
                and fact.get('issue', {}).get('id') == issue.id and fact.get('issue', {}).get('identifier') == issue.identifier
                and self.native.publication_mod.scope(self.native.Issue(**fact['issue'])) == record['scope_sha256']
                and fact.get('run') == run and fact.get('workflow') == owner._workflow_name_for(issue)
                and wire(fact.get('settlement')) == wire(_stable(record))
                and record.get('phase') in ('transition', 'complete')
                and (record.get('phase') != 'complete' or record.get('terminal_retired') is True)
                and fact.get('workspace_sha256') == workspace_recovery_digest(path, exclude_native_settlement=True),
                'authority_terminal_checkpoint_changed')
        publication = self._publication(owner, issue, record, path)
        require(digest(publication) == fact['publication_sha256'], 'authority_terminal_publication_changed')
        observed = await asyncio.to_thread(self.composition.observe_stage_report,
            current.lease.fence, record['session_id'], record['expected_report_body'])
        require(observed is not None and observed[0] == fact['posted_comment_id']
                and observed[1].receipt_sha256 == fact['posted_receipt_sha256'], 'authority_terminal_report_unknown')
        self._owner(owner, issue, attempt, record, task, run)
        # One fresh native tracker read supplies both scope and factual terminal state.
        try:
            fresh = await owner._ensure_linear_client().fetch_issue(issue.id, owner.cfg.tracker.project_slug)
        except RuntimeError:
            raise Hold('authority_terminal_tracker_read_unavailable') from None
        self._owner(owner, issue, attempt, record, task, run)
        require(fresh is not None and fresh.id == issue.id
                and self.native.publication_mod.scope(fresh) == record['scope_sha256'],
                'authority_terminal_tracker_scope_changed')
        require(digest(self.composition.installation()['assignments'].get(issue.id)) == item_sha
                and (await asyncio.to_thread(self._current, owner, issue, grant, item, record['session_id'])).lease.fence == current.lease.fence
                and self._workspace(owner, issue, grant, item) == path
                and fact['workspace_sha256'] == workspace_recovery_digest(path, exclude_native_settlement=True)
                and decode(_native_bytes(path / '.stokowski/settlement.json', self.native.publication_mod), limit=_LIMIT) == record,
                'authority_terminal_checkpoint_changed')
        self._owner(owner, issue, attempt, record, task, run)
        terminal = {self.native.state_key(state) for state in owner.cfg.terminal_linear_states()}
        if self.native.state_key(fresh.state) not in terminal:
            attempt.error = 'Published original awaits factual terminal readback; no tracker writer or model replay'
            return False
        require(self.methods['_observe_terminal'](owner, issue, fresh, expected_attempt=attempt),
                'authority_terminal_retirement_changed')
        record.update(phase='complete', terminal_retired=True, terminal_readback={'id':fresh.id,'state':fresh.state})
        self.methods['_save_settlement'](owner, issue, record)
        attempt.status = 'controller-settled'
        self.methods['_finish_worker_bookkeeping'](owner, issue, attempt)
        # Local tracker retirement is not control completion. Existing release independently
        # reads that same-fence control fact and applies all original-effect checks.
        try:
            await asyncio.to_thread(self.composition.record_settled, grant, current, path)
        except (OSError, Hold, KeyError, TypeError, ValueError, RuntimeError):
            self.native.logger.warning('Native terminal retirement saved; original release remains pending for %s', issue.id)
        return True

    async def reconcile(self, owner):
        from .native_composition import _handoff_directory, _retained_handoff_bytes, workspace_recovery_digest
        if not self.qualified:
            return
        if owner.project_name != 'OffMenu' or owner.pool is None or owner.pool.is_paused(owner.project_name):
            return
        for issue_id,item in self.composition.installation()['assignments'].items():
            task = owner._tasks.get(issue_id)
            if (type(item.get('fresh_assessment')) is not dict or issue_id in owner.running
                    or task is not None and not task.done() or issue_id in owner.completed
                    or issue_id in owner._pending_gates or issue_id in owner.retry_attempts):
                continue
            try:
                grant = self.composition.assignment('OffMenu', issue_id, item['scope_sha256'])
                if grant is None:
                    continue
                path = Path(item['workspace_binding']['path'])
                binding = item['workspace_binding']
                info = path.lstat()
                require(path.resolve(strict=True) == path and stat.S_ISDIR(info.st_mode)
                        and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700
                        and (info.st_dev, info.st_ino) == (binding['device'], binding['inode']), 'authority_terminal_workspace')
                journal = path / '.git/uif-original-effects'
                key = grant.claim(self.composition.remote.identity).request_id
                if (journal / (key + '.settled')).exists() or (journal / (key + '.released')).exists():
                    continue
                try:
                    with _handoff_directory(journal) as fd:
                        fact = decode(_retained_handoff_bytes(fd, self._name(grant), _LIMIT), limit=_LIMIT)
                except FileNotFoundError:
                    recovery_pin = item.get('recovered_tree_sha256')
                    if not recovery_pin:
                        continue
                    pinned_sha(recovery_pin)
                    if recovery_pin != workspace_recovery_digest(path):
                        continue
                    fresh = await owner._ensure_linear_client().fetch_issue(issue_id, owner.cfg.tracker.project_slug)
                    require(fresh is not None and fresh.id == issue_id
                            and self.native.publication_mod.scope(fresh) == grant.scope_sha256,
                            'authority_terminal_tracker_scope_changed')
                    issue = fresh
                else:
                    require(fact.get('schema') == 'uif.verified-source-free-terminal/1'
                            and fact.get('assignment_sha256') == digest(item) and fact['issue']['id'] == issue_id,
                            'authority_terminal_checkpoint_changed')
                    issue = self.native.Issue(**fact['issue'])
                    require(self.native.publication_mod.scope(issue) == grant.scope_sha256
                            and fact.get('fence') == asdict(self.composition.remote.original_lease(grant).fence),
                            'authority_terminal_checkpoint_changed')
                    pinned_workflow = getattr(owner, '_issue_workflow', {}).get(issue_id)
                    workflow = fact.get('workflow')
                    require(pinned_workflow in (None, workflow), 'authority_terminal_workflow_changed')
                    require(self.qualified, 'authority_terminal_native_route')
                    self.methods['_adopt_workflow_from_tracking'](owner, issue, {'workflow':workflow})
                    require(owner._workflow_name_for(issue) == workflow, 'authority_terminal_workflow_changed')
                record = decode(_native_bytes(path / '.stokowski/settlement.json', self.native.publication_mod), limit=_LIMIT)
                if self._route(owner, issue, record) is None:
                    continue
                self._workspace(owner, issue, grant, item)
                await asyncio.to_thread(self._current, owner, issue, grant, item, record['session_id'])
                active = owner._tasks.get(issue_id)
                prior_issue = owner._last_issues.get(issue_id)
                require(issue_id not in owner.running and (active is None or active.done())
                        and issue_id not in owner._pending_gates and issue_id not in owner.completed
                        and issue_id not in owner.retry_attempts
                        and self._observation_matches(owner, issue_id, record)
                        and owner._issue_state_runs.get(issue_id, record['run']) == record['run']
                        and owner._issue_current_state.get(issue_id, 'publish') in ('publish', record['target'])
                        and (prior_issue is None or self.native.publication_mod.scope(prior_issue) == record['scope_sha256']),
                        'authority_terminal_native_owner')
                attempt = self.native.RunAttempt(issue_id=issue_id, issue_identifier=issue.identifier,
                    state_name='publish', attempt=record.get('attempt'), status='settling', report=record.get('report'),
                    result_text=record.get('result_text',''), report_posted=record.get('report_posted',False),
                    publication_event=record.get('publication_event'))
                attempt.session_id, attempt.settlement_record = record['session_id'], record
                for name,value in record.get('metrics', {}).items():
                    if name in {'input_tokens','output_tokens','cache_creation_tokens','cache_read_tokens','total_tokens','cost_usd','tool_call_count'}:
                        setattr(attempt, name, value)
                owner.running[issue_id] = attempt
                owner.claimed.add(issue_id)
                owner._last_issues[issue_id] = issue
                owner._issue_current_state[issue_id], owner._issue_state_runs[issue_id] = 'publish', record['run']
                owner._tasks[issue_id] = asyncio.create_task(owner._resume_settlement(issue, attempt))
            except (OSError, Hold, KeyError, TypeError, ValueError, RuntimeError):
                self.native.logger.warning('Verified source-free terminal original remains held for %s', issue_id)
