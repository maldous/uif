"""Direct evidence for an excluded legacy Native with a known feed gap.

The caller authenticates all runtime ports and supplies continuous exclusion.
This samples current activity only, never the outcome of historical requests.
"""
from dataclasses import asdict
from time import time

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_held_installer import _port_identity
from uif.stokowski_foo_held_settlements import verify_settlements
from uif.stokowski_foo_isolation_issuer import IsolationStopEvidence
from uif.stokowski_foo_isolation_service_owner import ServiceState
from tools.delivery.read_foo_bootstrap_author import FooBootstrapAuthorObservation
from tools.delivery.read_foo_bootstrap_receivers import ROLES
from tools.delivery.read_foo_bootstrap_support import BootstrapSupportObservation


def _tracker(state, projects, held, settlements, retries):
    lanes,pool = state['projects'],state['pool']
    require(type(lanes) is list and tuple(sorted(p['name'] for p in lanes)) == projects
            and all(p['paused'] is True and all(type(p['counts'][k]) is int and p['counts'][k] == 0
                    for k in ('queued','tracked_tasks')) for p in lanes)
            and state['queued'] == [] and type(pool['global_running']) is int
            and pool['global_running'] == 1 and len(pool['projects']) == len(projects)
            and sorted((p['name'],p['running']) for p in pool['projects']
                       if p['paused'] is True and type(p['running']) is int)
            == [(p,int(p=='UIF')) for p in projects], 'foo_bootstrap_stop_active')
    def projection(rows,fields):
        return wire(sorted([[row[k] for k in fields] for row in rows]))
    fields = ('issue_id','issue_identifier','state_name','status','session_id')
    retry_keys = ('issue_id','issue_identifier','attempt','error')
    require(all(r['project_name']=='UIF' for r in state['running']+state['retrying'])
            and projection(state['running'],fields) == projection([asdict(held),*settlements],fields)
            and projection(state['retrying'],retry_keys) == projection(retries,retry_keys),
            'foo_bootstrap_stop_originals')
    require(type(state['gates']) is list and all(r['gate_state'] in ('delivery-exception','deferred')
            for r in state['gates']), 'foo_bootstrap_stop_gates')
    return sum(p['counts']['tracked_tasks'] for p in lanes),digest(dict(
        projects=projects,held=asdict(held),settlements=settlements,retries=retries,gates=state['gates']))


def bind_bootstrap_pre_stop(*, intent, projects, capture_sha256, native_identity, holder_identity,
                            feed_unit, feed_invocation, read_feed, read_threads, read_support, read_authority_effects,
                            read_receivers, read_reports, read_author, read_native, read_participants,
                            read_original, read_settlements, retries, read_reservations,
                            verify_exclusion, read_rollback, clock=time):
    """Join the enrolled observations under one continuous paired lock holder."""
    ports = (read_feed,read_threads,read_support,read_authority_effects,read_receivers,read_reports,read_author,
             read_native,read_participants,read_original,read_settlements,read_reservations,
             verify_exclusion,read_rollback)
    require(type(intent) is HeldOverlayIntent and type(native_identity) is ControlProcessIdentity
            and native_identity.invocation == intent.predecessor_invocation
            and type(holder_identity) is ControlProcessIdentity and native_identity.pid != holder_identity.pid
            and type(projects) is tuple and len(projects) == 6 and 'UIF' in projects
            and projects == tuple(sorted(set(projects))) and type(retries) is tuple and retries
            and all(r['error']=='paused' for r in retries)
            and all(callable(p) for p in ports) and len({_port_identity(p) for p in ports}) == len(ports),
            'foo_bootstrap_stop_binding')
    capture = pinned_sha(capture_sha256)
    retry_pin = digest(retries)
    scope = (intent.operation_sha256,intent.predecessor_invocation)

    def guarded():
        require(verify_exclusion() is True and digest(retries) == retry_pin, 'foo_bootstrap_stop_scope')
        feed = read_feed()
        require(type(feed) is ServiceState and feed.unit == feed_unit and feed.invocation == feed_invocation
                and feed.invocation and (feed.active,feed.sub) == ('failed','failed') and feed.pid == 0
                and not feed.processes and feed.job in ('','0'), 'foo_bootstrap_stop_gap')
        return digest(asdict(feed))

    def read(direction):
        if direction == 'rollback':
            return read_rollback()
        require(direction == 'forward', 'foo_bootstrap_stop_direction')
        gap = guarded()
        reservations = read_reservations()
        require(type(reservations) is tuple and reservations and digest(dict(projects=projects,
                reservations=[asdict(r) for r in reservations])) == intent.custody_sha256,
                'foo_bootstrap_stop_custody')
        hold = read_original(*scope,'forward').reservation
        settlements,links = read_settlements(*scope)
        verify_settlements(settlements,links,reservations)
        participants = read_participants()
        require(set(participants) == {'candidate','standby','native','control','source','publisher'}
                and all(type(p) is ControlProcessIdentity for p in participants.values())
                and len({p.pid for p in participants.values()}) == 6 and participants['native'] == native_identity,
                'foo_bootstrap_stop_participants')
        workers,tracker = _tracker(read_native(),projects,hold,settlements,retries)
        threads = read_threads()
        require(threads['schema'] == 'uif.foo-bootstrap-native-threads/1'
                and threads['native'] == asdict(native_identity) and threads['samples'] == 2
                and threads['installation_sha256'] == intent.installation_sha256
                and threads['operation_sha256'] == intent.operation_sha256
                and 0 < threads['idle_executor_threads'] < threads['threads']
                and pinned_sha(threads['thread_stacks_sha256']) and pinned_sha(threads['idle_profile_sha256']),
                'foo_bootstrap_stop_threads')
        authority_effects = read_authority_effects()
        require(type(authority_effects) is int and authority_effects == 0, 'foo_bootstrap_stop_authority')
        support = read_support()
        require(type(support) is BootstrapSupportObservation
                and support.installation_sha256 == intent.installation_sha256
                and support.operation_sha256 == intent.operation_sha256, 'foo_bootstrap_stop_support')
        receivers = read_receivers()
        require(receivers['schema'] == 'uif.foo-bootstrap-receiver-coverage/1'
                and receivers['holder'] == asdict(holder_identity) and receivers['local_only'] is True
                and set(receivers['channels']) == set(ROLES) and len(receivers['roots']) == 8,
                'foo_bootstrap_stop_receivers')
        reports = read_reports()
        require(reports['schema']=='uif.foo-bootstrap-suppressed-reports/1'
                and reports['local_only'] is True and reports['capture_sha256'] == digest(settlements)
                and len(reports['rows']) == len(links) == len(settlements)
                and all(r['report_disposition']=='suppressed' and all(r[k]==link[k] for k in
                    ('issue_id','attempt_id','fence_sha256','claim_sha256'))
                    for r,link in zip(reports['rows'],links,strict=True)), 'foo_bootstrap_stop_reports')
        author = read_author()
        require(type(author) is FooBootstrapAuthorObservation
                and author.installation_sha256 == intent.installation_sha256
                and author.operation_sha256 == intent.operation_sha256
                and 0 <= clock()-author.observed_at <= 5, 'foo_bootstrap_stop_author')
        public = asdict(author)
        public.pop('observed_at')
        direct = digest(dict(holder=asdict(holder_identity),participants={k:asdict(v)
            for k,v in participants.items()},tracker=tracker,threads=threads,support=asdict(support),
            receivers=receivers,reports=reports,author=public,capture=capture,gap=gap,
            authority_effects=authority_effects))
        require(_tracker(read_native(),projects,hold,settlements,retries)==(workers,tracker)
                and read_authority_effects()==authority_effects and guarded()==gap and 0 <= clock()-author.observed_at <= 5,
                'foo_bootstrap_stop_changed')
        # Only certified idle executors and drained local inboxes reach this point.
        writes = authority_effects + support.workers_originals + support.linear_originals + len(author.loaded_threads)
        return IsolationStopEvidence(capture,intent.custody_sha256,intent.predecessor_invocation,
            int(clock()),projects,None,None,gap,direct,workers,writes,intent.predecessor_release_sha256)
    return read
