"""Uninstalled, typed Foo sibling. No CLI, default ports, SSH, paths from callers,
data-body I/O, deployments, ambient credentials, queues or permission changes.
A host-owned integration MUST supply the attested, cross-process ports described
in the adjoining profile. A mock or ordinary neutral route is not that integration.
"""
from dataclasses import dataclass, fields
from hashlib import sha256
import json
import os
import re
import time

from .offmenu_stat_asset import ExpectedFile, compare_open_file

PROFILE = 'offmenu-provider-stat/1'
WAVE_SHA = 'cd711ab61f9c6dda84429256bab074f03d10c39427d8bd2712dba495b98b0991'
# Worker, overhead processes, CPU millis, RAM bytes, I/O slots, PID maximum,
# result bytes, read B/s, write B/s, read IOPS, write IOPS, deadline seconds.
# Concrete proposed per-lane ceilings, not entitlements. Block devices and
# cgroup enforcement are resolved by the protected authority before admission.
LIMITS = (1, 1, 250, 67108864, 1, 4, 4096, 1048576, 65536, 16, 8, 30)
OLD_PROBE = 'om-provider-audit-preflight-20261119v1'
OUTCOMES = frozenset({'metadata-match-only','metadata-mismatch','worker-identity-refused',
                      'binding-refused','readable-handle-refused','handle-unavailable','type-owner-or-alias-refused'})
HOLD = {'status':'held','bodyReadApproved':False}
UNKNOWN = {'status':'uncertain','bodyReadApproved':False}


def require(value):
    if value is not True:
        raise ValueError('scope-refused')


def pin(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}',value) is not None


def digest(parts):
    return sha256(json.dumps(parts, ensure_ascii=True, sort_keys=True,
                             separators=(',',':'), allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class Registration:
    descriptor: str
    policy: str
    authority: str
    worker: str
    prior_index: str
    sandbox: str


@dataclass(frozen=True)
class Scope:
    issue: str
    provider: str
    dataset: str
    edition: str
    asset: str
    original_sha: str
    original_size: int

    @property
    def domain(self):
        # No transient job ID, path alias, digest, rights revision, or descriptor
        # epoch can generate a different key for the SAME historical observation.
        return digest(('OffMenu',self.provider,self.dataset,self.edition,'primary-retained-original','stat-one-retained-original'))


@dataclass(frozen=True)
class Claim:
    domain: str
    generation: int
    rights: str
    lineage: str
    source: str
    frozen_snapshot: str
    host_boot: str
    exact_file: ExpectedFile
    valid_from_ns: int
    valid_until_ns: int


@dataclass(frozen=True)
class Receipt:
    domain: str
    request: str
    binding: str
    reference: str
    outcome: str


@dataclass(frozen=True)
class PriorObservation:
    # Only returned by a trusted broker after lookup against the attested
    # complete historical ledger; never a client-supplied alias/receipt.
    domain: str
    prior_index: str
    original_request: str
    original_binding: str
    reference: str


@dataclass(frozen=True)
class Reservation:
    domain: str
    request: str
    binding: str
    resources: tuple
    reference: str
    deadline_ns: int


@dataclass(frozen=True)
class Observation:
    binding: str
    reservation: str
    status: str
    exit_attestation: str


def check_clock(clock):
    now=clock()
    require(type(now) is int and now>=0)
    return now


def qualified_worker(fd, expected):
    """Entry for the externally fenced, sandboxed, exact normal-user child only.
    The issuer separately enforces group/capability, namespace, no-network and
    no-path-reopen policies and attests it, not just these UID/GID observations.
    """
    if not hasattr(os,'getresuid') or os.getresuid()!=(1000,1000,1000) or os.getresgid()!=(1000,1000,1000):
        return 'worker-identity-refused'
    if any(type(g) is not int or g!=1000 for g in os.getgroups()):
        return 'worker-identity-refused'
    return compare_open_file(fd,expected)


class Adapter:
    def __init__(self, wave_bytes, registration, authority, clock=time.monotonic_ns):
        require(type(wave_bytes) is bytes and sha256(wave_bytes).hexdigest()==WAVE_SHA
                and type(registration) is Registration and authority is not None)
        require(all(pin(getattr(registration,f.name)) for f in fields(registration)))
        self.reg=registration
        self.authority=authority
        self.clock=clock
        self.scopes={}
        for v in json.loads(wave_bytes)['units']:
            s=Scope(v['issue'],v['provider'],v['dataset'],v['edition'],
                    v['relativeFile'],v['originalSha256'],v['originalBytes'])
            self.scopes[s.issue]=s

    def identity(self, issue):
        s=self.scopes[issue]
        job='om-stat-'+s.domain[:32]
        # Fully specified stable protocol identity; no user-supplied command.
        request=digest((PROFILE,'foo',job,s.domain,WAVE_SHA,self.reg.descriptor))
        return job,request

    def _response(self,r,s,req,binding):
        require(type(r) is Receipt and r.domain==s.domain and r.request==req
                and r.binding==binding and pin(r.reference) and r.outcome in OUTCOMES)
        if r.outcome in ('metadata-match-only','metadata-mismatch'):
            status='observed'
        elif r.outcome=='handle-unavailable':
            status='terminal-unavailable'
        else:
            status='terminal-refused'
        return {'status':status,'bodyReadApproved':False,'result':r.outcome,'receipt':r.reference}

    def _prior(self,r,s):
        require(type(r) is PriorObservation and r.domain==s.domain and r.prior_index==self.reg.prior_index
                and all(pin(x) for x in (r.original_request,r.original_binding,r.reference)))
        # Written across a previous claim/boot/descriptor: reference only, never
        # called a verified observation of this current file or authority stamp.
        return {'status':'prior-terminal-reference','bodyReadApproved':False,'receipt':r.reference}

    def handle(self, trusted_context, request):
        """The context is opaque issuer-authenticated runtime state, never request JSON.
        All external I/O must go through the protected same-pool authority; a loss
        of reply after begin is uncertain. This function never self-retries.
        """
        try:
            require(type(request) is dict and set(request)=={'action','issue','job_id','request_sha256','descriptor_sha256'}
                    and request['action'] in ('observe','start') and request['issue'] in self.scopes)
            s=self.scopes[request['issue']]
            job,req=self.identity(s.issue)
            require(request['job_id']==job and job!=OLD_PROBE and request['request_sha256']==req
                    and request['descriptor_sha256']==self.reg.descriptor)
            a=self.authority
            # Verifies actual caller, Foo instance, normal-user MCP, source grants,
            # installed exact registration and stamp. No caller-supplied permission.
            claim=a.authorize(trusted_context,self.reg,s,request['action'])
            require(type(claim) is Claim and claim.domain==s.domain and type(claim.generation) is int and claim.generation>0
                    and all(pin(v) for v in (claim.rights,claim.lineage,claim.source,claim.frozen_snapshot,claim.host_boot))
                    and type(claim.exact_file) is ExpectedFile and claim.exact_file.size==s.original_size
                    and all(type(getattr(claim.exact_file,f.name)) is int and getattr(claim.exact_file,f.name)>=0
                            for f in fields(claim.exact_file)) and claim.exact_file.inode>0
                    and type(claim.valid_from_ns) is int and type(claim.valid_until_ns) is int
                    and 0<=claim.valid_from_ns<=check_clock(self.clock)<claim.valid_until_ns)
            binding=digest((s.domain,req,job,WAVE_SHA,tuple(vars(self.reg).values()),s.original_sha,
                            claim.generation,claim.rights,claim.lineage,claim.source,claim.frozen_snapshot,claim.host_boot,
                            tuple(vars(claim.exact_file).values()),claim.valid_from_ns,claim.valid_until_ns,LIMITS))
        except Exception:
            return dict(HOLD)
        try:
            def disclose(projection):
                # Last boundary after potentially delayed disk/issuer operations.
                # The protected authority must serialize scope/actor revocation
                # with this projection; a caller boolean or recomputed tag is not
                # authorization. Never send an old receipt on changed scope.
                denied={'status':'scope-unavailable','bodyReadApproved':False}
                try:
                    if not claim.valid_from_ns<=check_clock(self.clock)<claim.valid_until_ns:
                        return denied
                    ok=a.authorize_disclosure(trusted_context,self.reg,s,req,binding,claim,
                                              dict(projection))
                    if ok is not True or not claim.valid_from_ns<=check_clock(self.clock)<claim.valid_until_ns:
                        return denied
                    return projection
                except Exception:
                    return denied
            if request['action']=='observe':
                # Read-only. Absence, wrong epoch, disallowed receipt, or a stale
                # lookup never grants a new start nor produces 'not_found'.
                r=a.observe_only(self.reg,s.domain,job,req,binding,claim)
                if type(r) is PriorObservation:
                    return disclose(self._prior(r,s))
                return disclose(self._response(r,s,req,binding)) if r is not None else dict(UNKNOWN)
            # begin atomically reserves host-wide capacity AND domain/old-ID fence
            # across all existing routes, or returns a non-fresh state. A lease
            # is per effect, not a global mutex held while independent lanes work.
            def originate():
                with a.begin(self.reg,s.domain,job,req,binding,claim,LIMITS) as held:
                    if held.state=='historical':
                        return self._prior(held.receipt(),s)
                    if held.state=='terminal':
                        return self._response(held.receipt(),s,req,binding)
                    if held.state=='uncertain':
                        return dict(UNKNOWN)
                    if held.state in ('busy','prior-reserved','running'):
                        return {'status':{'busy':'capacity-busy','prior-reserved':'prior-reserved','running':'in-flight'}[held.state],
                                         'bodyReadApproved':False}
                    if held.state!='fresh':
                        return dict(HOLD)
                    r=held.reservation()
                    require(type(r) is Reservation and (r.domain,r.request,r.binding)==(s.domain,req,binding)
                            and type(r.resources) is tuple and len(r.resources)==len(LIMITS)
                            and all(type(x) is int for x in r.resources) and r.resources==LIMITS and pin(r.reference)
                            and type(r.deadline_ns) is int and r.deadline_ns<=claim.valid_until_ns)
                    now=check_clock(self.clock)
                    require(now<r.deadline_ns<=now+LIMITS[-1]*1_000_000_000)
                    def current(stage):
                        require(check_clock(self.clock)<r.deadline_ns and held.assert_fenced(stage,r,claim) is True
                                and check_clock(self.clock)<r.deadline_ns)
                    current('before-worker')
                    # Typed operation in a distinct confined normal-user child. No
                    # provider bytes, path, command, stdout, UID or user data returned.
                    o=held.run_confined_stat(s,claim,r)
                    require(type(o) is Observation and o.binding==binding and o.reservation==r.reference
                            and o.status in OUTCOMES and pin(o.exit_attestation))
                    current('before-commit')
                    # Owner atomically verifies exited cgroup, zero body/network,
                    # applied limits & authenticated worker evidence, generation,
                    # current deadline and exactly-once commit. Only then discharge.
                    final=held.commit_if_current(r,claim,o)
                    require(type(final) is Receipt and final.outcome==o.status)
                    return self._response(final,s,req,binding)
                return dict(UNKNOWN)  # a malformed context manager suppressed an exception
            # Exit the potentially blocking broker reservation first. Even a
            # committed result may NOT be disclosed under the pre-exit grant.
            decision=originate()
            return decision if decision in (HOLD, UNKNOWN) else disclose(decision)
        except Exception:
            # Do not emit diagnostics or relabel/replay an ambiguous operation.
            return dict(UNKNOWN)
