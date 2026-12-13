"""Foo-local receiver candidate: kernel-checked role sockets, single SQLite writer, no provider egress."""
import base64, fcntl, hashlib, http.server, json, os, re, select, socket, socketserver
import stat, struct, subprocess, sys, threading, time
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from foo_normal_delivery_pins import ROLES as NORMAL_DELIVERY_ROLES, pinned_normal_delivery_original, normal_delivery_standing

os.umask(0o077)

def strict_dir(value, mode):
    p = Path(value)
    if not p.is_absolute() or p.resolve(strict=True) != p:
        raise ValueError('receiver path must be absolute and canonical')
    for part in (p,*p.parents):
        st=part.lstat()
        if st.st_uid!=0 or not stat.S_ISDIR(st.st_mode) or st.st_mode & 0o022:
            raise ValueError('receiver directory custody')
    if stat.S_IMODE(p.stat().st_mode)!=mode:
        raise ValueError('receiver directory mode')
    return p

class RetirementFenceBusy(Exception):
    pass

def retirement_identity(meta):
    return (meta.st_dev, meta.st_ino, meta.st_uid, meta.st_gid, meta.st_mode, meta.st_nlink,
            meta.st_size, meta.st_ctime_ns, meta.st_mtime_ns)

class RetirementFence:
    def __init__(self, path, fd, meta, installation):
        self.path = path
        self.fd = fd
        self.identity = retirement_identity(meta)
        self.installation = installation

    @classmethod
    def from_environment(cls, environment):
        value = environment.get('UIF_FOO_RETIREMENT_FENCE')
        expected = environment.get('UIF_FOO_RETIREMENT_FENCE_SHA256')
        if value is None and expected is None:
            return None
        if not value or not expected or re.fullmatch('[a-f0-9]{64}', expected) is None:
            raise ValueError('retirement fence enrollment')
        path = Path(value)
        if not path.is_absolute() or str(path) != value or path.resolve(strict=True) != path:
            raise ValueError('retirement fence path')
        for parent in path.parents:
            meta = parent.lstat()
            if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != 0 or meta.st_mode & 0o022:
                raise ValueError('retirement fence directory custody')
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            meta = os.fstat(fd)
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_gid == 0
                    or stat.S_IMODE(meta.st_mode) != 0o440 or meta.st_nlink != 1):
                raise ValueError('retirement fence file custody')
            raw = os.pread(fd, 257, 0)
            if len(raw) > 256 or hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError('retirement fence digest')
            manifest = json.loads(raw)
            if (type(manifest) is not dict
                    or set(manifest) != {'schema', 'installation_sha256', 'release_sha256'}
                    or manifest['schema'] != 'uif.foo-retirement-fence/1'
                    or any(type(manifest[key]) is not str or re.fullmatch('[a-f0-9]{64}', manifest[key]) is None
                           for key in ('installation_sha256', 'release_sha256'))
                    or raw != json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()):
                raise ValueError('retirement fence manifest')
            fence = cls(path, fd, meta, manifest['installation_sha256'])
            fence.verify()
            return fence
        except BaseException:
            os.close(fd)
            raise

    def verify(self):
        if self.fd is None or retirement_identity(self.path.lstat()) != self.identity:
            raise ValueError('retirement fence changed')

    @contextmanager
    def shared(self):
        fd = self.fd
        if fd is None:
            raise ValueError('retirement fence unavailable')
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RetirementFenceBusy from error
        try:
            self.verify()
            yield
        finally:
            if self.fd == fd:
                fcntl.flock(fd, fcntl.LOCK_UN)

    def abandon(self):
        # The engine inherits the same open file description. Closing our
        # descriptor without LOCK_UN leaves any outstanding lock with it.
        fd, self.fd = self.fd, None
        if fd is not None:
            os.close(fd)

def engine_reply(child, timeout, limit):
    deadline = time.monotonic() + timeout
    fd = child.stdout.fileno()
    os.set_blocking(fd, False)
    line = bytearray()
    while len(line) < limit:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise TimeoutError('local engine response timed out')
        try:
            chunk = os.read(fd, min(65536, limit - len(line)))
        except BlockingIOError:
            continue
        if not chunk:
            raise ValueError('local engine response incomplete')
        line.extend(chunk)
        newline = chunk.find(b'\n')
        if newline >= 0:
            # The receiver serializes calls and never queues a second reply.
            if newline != len(chunk) - 1:
                raise ValueError('local engine sent unexpected data')
            return json.loads(line)
    raise ValueError('local engine response exceeds limit')

def start_engine(binary, state_dir, cfg, fence):
    args = [binary, str(Path(__file__).with_name('engine-bridge.mjs')),
            str(state_dir / 'authority.sqlite'), str(cfg)]
    pass_fds = ()
    child = None
    with fence.shared() if fence is not None else nullcontext():
        if fence is not None:
            pass_fds = (fence.fd,)
            args.extend((str(fence.fd), fence.installation))
        try:
            child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                     pass_fds=pass_fds)
            if engine_reply(child, 5, 4096) != {'ready':True}:
                raise RuntimeError('local engine did not start')
        except BaseException:
            if fence is not None:
                fence.abandon()
            if child is not None:
                child.kill()
            raise
    return child

class UnixReceiver(socketserver.ThreadingMixIn,socketserver.UnixStreamServer):
    daemon_threads=True
    verify_request=lambda self,request,peer: struct.unpack('3i',request.getsockopt(
        socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1] == self.caller_uid

ISSUER_ORIGINALS = Path('/var/lib/uif-local-authority-candidate/engineering-issuer-originals.json')
ISSUER_ROLES = {
    '/v1/grant': 983,
    '/v1/transition/original': 983,
    '/v1/claim': 1000,
    '/v1/claim/observe': 1000,
}
UIF_ISSUE_ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
def uif_issue_id(value):
    return type(value) is str and UIF_ISSUE_ID.fullmatch(value) is not None

def pinned_engineering_original(path, uid, data):
    if uid != ISSUER_ROLES.get(path, 1000):
        return False
    try:
        request = json.loads(data)
        issue = None
        if path in ISSUER_ROLES and path != '/v1/transition/original':
            proposal = request.get('grant') if path == '/v1/grant' else request
            scope = proposal['scope']
            source = proposal['source']
            issue = scope['key']['issue_id']
            if (scope['repository_id'] != '1447590493'
                    or not uif_issue_id(issue)
                    or scope['key']['project_id'] != 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
                    or source['repository'] != 'maldous/uif'):
                return False
        fd = os.open(ISSUER_ORIGINALS, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as f:
            meta = os.fstat(f.fileno())
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0
                    or stat.S_IMODE(meta.st_mode) != 0o600 or not 0 < meta.st_size <= 4096):
                return False
            packet = json.loads(f.read(4097))
        if (type(packet) is not dict
                or set(packet) != {'schema', 'issue', 'original_sha256'}
                or packet['schema'] != 'uif.foo-exact-engineering-issuer/1'
                or not uif_issue_id(packet['issue'])
                or issue is not None and issue != packet['issue']
                or type(packet['original_sha256']) is not dict
                or set(packet['original_sha256']) != set(ISSUER_ROLES) | {'/v1/claim/read'}):
            return False
        return hashlib.sha256(data).hexdigest() == packet['original_sha256'].get(path)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False

RENEWAL_BINDING = ISSUER_ORIGINALS.with_name('engineering-renewal-binding.json')

def pinned_atomic_renewal(data, caller_uid):
    if caller_uid != 1000:
        return False
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('duplicate renewal key')
        return obj
    def wire(value):
        return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    try:
        req = json.loads(data, object_pairs_hook=unique)
        if type(req) is not dict or set(req) != {'request_id', 'current', 'attempt_id'}:
            return False
        if type(req['current']) is not dict or set(req['current']) != {'fence', 'expires_at'}:
            return False
        fd = os.open(RENEWAL_BINDING, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            meta = os.fstat(stream.fileno())
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0
                    or stat.S_IMODE(meta.st_mode) != 0o600 or not 0 < meta.st_size <= 4096):
                return False
            bind = json.loads(stream.read(4097), object_pairs_hook=unique)
        if (type(bind) is not dict or set(bind) != {'schema', 'attempt_id', 'fence'}
                or bind['schema'] != 'uif.foo-engineering-renewal-binding/1'
                or req['attempt_id'] != bind['attempt_id']):
            return False
        fence = req['current']['fence']
        scope = fence['scope']
        return (wire(fence) == wire(bind['fence'])
                and scope['repository_id'] == '1447590493'
                and scope['key']['project_id'] == 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
                and uif_issue_id(scope['key']['issue_id'])
                and fence['source']['repository'] == 'maldous/uif'
                and type(req['current']['expires_at']) is int and 0 < req['current']['expires_at'] <= 9007199254740991
                and req['request_id'] == hashlib.sha256(wire({
                    'renew': req['current'], 'attempt': req['attempt_id']})).hexdigest())
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False

SETTLEMENT_BINDING = ISSUER_ORIGINALS.with_name('engineering-settlement-binding.json')
from foo_author_settlement_pins import ATTEST as AUTHOR_ATTEST, REGISTER as AUTHOR_REGISTER
from foo_author_settlement_pins import SCHEMA as AUTHOR_SETTLEMENT
ASSESS_REGISTER = '/v1/completion/assess-only/register'
ASSESS_ATTEST = '/v1/completion/assess-only/attest'
ASSESS_SETTLEMENT = 'uif.foo-engineering-settlement-binding/2'
SETTLEMENT_REALM = '8538891cdea55a2f58524d858ff1416d3ea3e8f4a9607de88ff3d650e5ec0543'

def settlement_wire(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()

def settlement_json(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('duplicate settlement key')
        return obj
    return json.loads(raw, object_pairs_hook=unique)

def pinned_settlement(path, uid, data, role_session=None):
    if uid not in (983, 1000):
        return None
    try:
        fd = os.open(SETTLEMENT_BINDING, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            st = os.fstat(stream.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != 0
                    or stat.S_IMODE(st.st_mode) != 0o600 or not 0 < st.st_size <= 8192):
                return None
            raw = stream.read(8193)
            after = os.fstat(stream.fileno())
        if len(raw) != st.st_size or st.st_nlink != 1 or (st.st_mtime_ns, st.st_ctime_ns, st.st_size) != (
                after.st_mtime_ns, after.st_ctime_ns, after.st_size):
            return None
        packet = settlement_json(raw)
        if type(packet) is not dict:
            return None
        schema = packet.get('schema')
        v1 = schema == 'uif.foo-engineering-settlement-binding/1'
        v2 = schema == ASSESS_SETTLEMENT
        keys = {'schema', 'lease', 'completion'}
        if v2:
            keys |= {'attestation', 'attestation_sha256'}
        if not (v1 or v2) or set(packet) != keys:
            return None
        lease, completion = packet['lease'], packet['completion']
        if (type(lease) is not dict or set(lease) != {'fence', 'expires_at'}
                or type(completion) is not dict or set(completion) != {'fence', 'accepted', 'receipt_sha256'}
                or settlement_wire(lease['fence']) != settlement_wire(completion['fence'])
                or completion['accepted'] is not True
                or not re.fullmatch(r'[0-9a-f]{64}', completion['receipt_sha256'])):
            return None
        fence = lease['fence']
        scope = fence['scope']
        if (scope['repository_id'] != '1447590493'
                or not uif_issue_id(scope['key']['issue_id'])
                or scope['key']['project_id'] != 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
                or fence['source']['repository'] != 'maldous/uif'):
            return None
        if v2:
            attestation = packet['attestation']
            if (fence['source']['branch'] != 'develop'
                    or type(lease['expires_at']) is not int or lease['expires_at'] <= 0
                    or type(attestation) is not dict or set(attestation) != {
                        'request_id', 'fence', 'attempt_id', 'claim_request_id', 'grant_sha256',
                        'run', 'intent_sha256', 'result_sha256'}
                    or settlement_wire(attestation['fence']) != settlement_wire(fence)
                    or type(attestation['run']) is not int or not 0 < attestation['run'] <= 9007199254740991
                    or any(type(attestation[field]) is not str
                           or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', attestation[field]) is None
                           for field in ('request_id', 'attempt_id', 'claim_request_id'))
                    or any(type(attestation[field]) is not str
                           or re.fullmatch(r'[0-9a-f]{64}', attestation[field]) is None
                           for field in ('grant_sha256', 'intent_sha256', 'result_sha256'))):
                return None
            raw_attestation = settlement_wire(attestation)
            if packet['attestation_sha256'] != hashlib.sha256(raw_attestation).hexdigest():
                return None
            preimage = {key: attestation[key] for key in
                        ('fence', 'attempt_id', 'run', 'intent_sha256', 'result_sha256')}
            preimage.update(schema='uif.assess-only-no-write-completion/1', report={'kind': 'suppressed'})
            if completion['receipt_sha256'] != hashlib.sha256(settlement_wire(preimage)).hexdigest():
                return None
            if uid == 983:
                if not role_session or role_session == fence['owner_session']:
                    return None
                if path == ASSESS_ATTEST:
                    return packet if data == raw_attestation else None
                if path == '/v1/transition/original':
                    expected = {'installation_sha256': SETTLEMENT_REALM, 'session_id': role_session,
                                'request_id': attestation['request_id']}
                    return packet if data == settlement_wire(expected) else None
                return None
        if uid != 1000:
            return None
        request_id = hashlib.sha256(settlement_wire({'release': completion})).hexdigest()
        expected = {
            '/v1/completion/read': {'current': lease},
            '/v1/transition/original': {'installation_sha256': SETTLEMENT_REALM,
                                        'session_id': fence['owner_session'], 'request_id': request_id},
            '/v1/release': {'request_id': request_id, 'completion': completion},
        }.get(path)
        return packet if expected is not None and data == settlement_wire(expected) else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None

def scoped_assess_authority_read(data, uid):
    # This read only projects the current no-write disposition. The engine
    # still compares the enrolled owner, complete fence, exact attempt and grant.
    if uid != 1000:
        return False
    try:
        request = settlement_json(data)
        if type(request) is not dict or set(request) != {'fence', 'attempt_id'}:
            return False
        attempt = request['attempt_id']
        if type(attempt) is not str or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', attempt) is None:
            return False
        fence = request['fence']
        scope = fence['scope']
        return (scope['repository_id'] == '1447590493'
                and scope['key']['project_id'] == 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
                and uif_issue_id(scope['key']['issue_id'])
                and fence['source']['repository'] == 'maldous/uif')
    except (KeyError, ValueError, TypeError):
        return False

def scoped_native_assignment_read(data, uid):
    """Expose the existing engine's read-only exact UIF assignment lookup."""
    if uid != 1000:
        return False
    try:
        record = settlement_json(data)
        if type(record) is not dict or set(record) != {
            "scope", "source", "attempt_id", "reconstruction_sha256", "expected_coordinator_epoch"
        }:
            return False
        scope, source = record["scope"], record["source"]
        key = scope["key"]
        return (scope["repository_id"] == "1447590493"
                and key["project_id"] == "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
                and uif_issue_id(key["issue_id"])
                and source["repository"] == "maldous/uif")
    except (KeyError, ValueError, TypeError):
        return False

def service_pid(unit):
    return int(subprocess.check_output(('/usr/bin/systemctl','show','-p','MainPID',
        '--value',unit),text=True,timeout=3).strip())

LOCAL_LINEAR_ROUTES = frozenset({'/v1/linear/comment', '/v1/linear/receipt', '/v1/original'})
# The installed recovery receiver can publish a stopped-release pin on
# /v1/transition/original, so it is deliberately outside this allowlist.
RETIREMENT_READS = frozenset({
    '/v1/status', '/v1/project/read', '/v1/startup/read', '/v1/claim/read',
    '/v1/claim/no-write', '/v1/native/assignment/read', '/v1/completion/read',
    '/v1/review/read', '/v1/linear/receipt', '/v1/original',
    '/v1/ordinary/delivery/read', '/v1/ordinary/delivery/current',
    '/v1/ordinary/delivery/original', '/v1/ordinary/delivery/initial-original',
})

def local_linear_bound(envelope):
    value = envelope.get('local_effects')
    return (type(value) is dict and set(value) == {'schema', 'linear_credential'}
            and value['schema'] == 'uif.foo-local-linear-comment-binding/1'
            and type(value['linear_credential']) is str
            and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', value['linear_credential']) is not None)

def normal_delivery_packet_required(path):
    # Shared legacy routes retain their independently pinned original path.
    return path in NORMAL_DELIVERY_ROLES and path not in ISSUER_ROLES

# Neither standing delivery nor a normal packet file selects these actions.
# An enrolled owner can supply the exact Control hint and retained intent.
STOPPED_AUTHOR_ROUTES = frozenset({
    '/v1/ordinary/delivery/stopped-author/read',
    '/v1/ordinary/delivery/stopped-author/attest',
})

STOPPED_AUTHOR_NATIVE_ROUTES = frozenset({
    '/v1/ordinary/delivery/stopped-author/release',
    '/v1/ordinary/delivery/stopped-author/release-original',
})
STOPPED_AUTHOR_ALL_ROUTES = STOPPED_AUTHOR_ROUTES | STOPPED_AUTHOR_NATIVE_ROUTES


def stopped_author_enrollment(state_dir, expected):
    """Load the fixed packet pins, not a caller-supplied enrollment or evidence."""
    if expected is None:
        return None
    if re.fullmatch('[a-f0-9]{64}', expected) is None:
        raise ValueError('stopped Author enrollment pin')
    def read():
        path = state_dir / 'stopped-author-enrollment.json'
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != 0 or before.st_nlink != 1
                    or stat.S_IMODE(before.st_mode) != 0o400 or not 0 < before.st_size <= 262144):
                raise ValueError('stopped Author enrollment custody')
            raw = stream.read(262145)
            after = os.fstat(stream.fileno())
            if (retirement_identity(before) != retirement_identity(after) or len(raw) != before.st_size
                    or hashlib.sha256(raw).hexdigest() != expected):
                raise ValueError('stopped Author enrollment digest')
        row = settlement_json(raw)
        required_pins = {'read_sha256', 'attest_sha256'}
        if type(row) is dict and 'native_release_sha256' in row:
            required_pins.add('native_release_sha256')
        if (type(row) is not dict or set(row) != {'schema', 'binding', 'evidence'} | required_pins
                or row['schema'] != 'uif.foo-stopped-author-enrollment/1' or settlement_wire(row) != raw
                or any(type(row[k]) is not str or re.fullmatch('[a-f0-9]{64}', row[k]) is None
                       for k in required_pins)):
            raise ValueError('stopped Author enrollment schema')
        return row
    original = read()
    selected = original['binding']
    def match(role_session, path, data):
        if path in STOPPED_AUTHOR_NATIVE_ROUTES:
            pin, session = 'native_release_sha256', selected.get('fence', {}).get('owner_session')
        elif path in STOPPED_AUTHOR_ROUTES:
            pin = 'read_sha256' if path.endswith('/read') else 'attest_sha256'
            session = selected['control_session']
        else:
            return False
        return (session is not None and role_session == session and read() == original
                and hashlib.sha256(data).hexdigest() == original.get(pin))
    return match


def stopped_author_packet(server, path, data):
    mount = getattr(server, 'stopped_author_mount', None)
    digest_mount = getattr(server, 'stopped_author_digest_mount', None)
    release = path in STOPPED_AUTHOR_NATIVE_ROUTES
    expected_uid = 1000 if release else ISSUER_ROLES['/v1/grant']
    if (path not in STOPPED_AUTHOR_ALL_ROUTES or callable(mount) == callable(digest_mount)
            or (release and not callable(digest_mount)) or server.caller_uid != expected_uid
            or not getattr(server, 'normal_delivery_bound', False)):
        return False
    try:
        if callable(digest_mount):
            accepted = digest_mount(server.role_session, path, data) is True
        else:
            expected = mount(server.role_session, path)
            accepted = type(expected) is bytes and data == expected
        return accepted and settlement_wire(settlement_json(data)) == data
    except (OSError, ValueError, TypeError, KeyError):
        return False

class Handler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(6); super().setup()
    def log_message(self,*args): pass
    def do_GET(self): self._serve()
    def do_POST(self): self._serve()
    def fail(self,status,reason):
        blob=json.dumps({'error':reason}).encode()
        self.send_response(status); self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(blob))); self.end_headers(); self.wfile.write(blob)
    def _serve(self):
        path=self.path
        if not re.fullmatch(r'/v1/[a-z/-]+',path) or (self.command=='GET')!=(path=='/v1/status'):
            return self.fail(404,'authority_route')
        linear_bound = getattr(self.server, 'linear_bound', False)
        if path in STOPPED_AUTHOR_ALL_ROUTES:
            if not any(callable(getattr(self.server, name, None)) for name in
                       ('stopped_author_mount', 'stopped_author_digest_mount')):
                return self.fail(503,'candidate_paused')
        elif path not in {'/v1/status','/v1/project/read','/v1/control','/v1/startup/read','/v1/transition/original','/v1/claim/read','/v1/claim/no-write','/v1/native/assignment/read','/v1/renew','/v1/completion/read','/v1/release',ASSESS_ATTEST,ASSESS_REGISTER,AUTHOR_ATTEST,AUTHOR_REGISTER} and path not in ISSUER_ROLES and path not in NORMAL_DELIVERY_ROLES and not (linear_bound and path in LOCAL_LINEAR_ROUTES):
            return self.fail(503,'candidate_paused')
        # Effects must bind actual sender/verifier ports, not the claim-only receiver.
        if path.startswith(('/v1/send','/v1/provider/','/v1/linear/')) and not (linear_bound and path in LOCAL_LINEAR_ROUTES):
            return self.fail(503,'physical_egress_unbound')
        body=None
        settlement=None
        prepared_pin=None
        if self.command=='POST':
            sizes=self.headers.get_all('Content-Length') or []
            if (self.headers.get('Transfer-Encoding') or len(sizes)!=1 or not sizes[0].isdigit()
                    or not self.headers.get('Content-Type','').lower().startswith('application/json')):
                return self.fail(400,'json_post_required')
            cap=768*1024 if path in ('/v1/source/bind','/v1/source/write') else 256*1024
            if int(sizes[0])>cap: return self.fail(413,'authority_body_limit')
            data=self.rfile.read(int(sizes[0]))
            if len(data)!=int(sizes[0]): return self.fail(400,'authority_incomplete_body')
            legacy_packet = (path in ISSUER_ROLES and pinned_engineering_original(path,self.server.caller_uid,data))
            normal_standing = (not legacy_packet and getattr(self.server,'normal_delivery_bound',False)
                and self.server.caller_uid in NORMAL_DELIVERY_ROLES.get(path,()))
            if path in STOPPED_AUTHOR_ALL_ROUTES:
                if not stopped_author_packet(self.server, path, data):
                    return self.fail(403,'stopped_author_unbound')
                normal_standing = True  # Keep the current owner PID and engine scope checks.
            normal_packet = pinned_normal_delivery_original(path, self.server.caller_uid, data) or normal_standing
            if normal_delivery_packet_required(path):
                if not normal_packet:
                    return self.fail(403,'normal_delivery_original_unbound')
            if normal_packet:
                try:
                    unit = ('uif1348-control.service' if self.server.caller_uid == 983
                            else 'stokowski-foo.service')
                    caller_pid = struct.unpack('3i',self.request.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[0]
                    if caller_pid != service_pid(unit):
                        return self.fail(403,'normal_delivery_owner_not_current')
                except (OSError,ValueError,subprocess.SubprocessError):
                    return self.fail(403,'normal_delivery_owner_not_current')
            if path in ISSUER_ROLES and path != '/v1/transition/original' and not pinned_engineering_original(path, self.server.caller_uid, data) and not normal_packet:
                return self.fail(403,'engineering_original_unbound')
            if path == '/v1/renew' and not pinned_atomic_renewal(data, self.server.caller_uid):
                return self.fail(403,'engineering_renewal_unbound')
            if path in (ASSESS_REGISTER,AUTHOR_REGISTER):
                if self.server.caller_uid != 983:
                    return self.fail(403,'assess_register_role')
                try:
                    caller_pid = struct.unpack('3i',self.request.getsockopt(
                        socket.SOL_SOCKET,socket.SO_PEERCRED,12))[0]
                    if caller_pid != service_pid('uif1348-control.service'):
                        return self.fail(403,'assess_register_peer')
                    pins = author_pins if path == AUTHOR_REGISTER else assess_pins
                    prepared_pin=pins.prepare(data,uid=self.server.caller_uid,
                                                     session=self.server.role_session)
                except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
                    return self.fail(403,'assess_register_original_unverified')
            if path in ('/v1/completion/read','/v1/release',ASSESS_ATTEST,AUTHOR_ATTEST):
                settlement=(pinned_settlement(path, self.server.caller_uid, data, self.server.role_session)
                            or assess_pins.lookup(path, self.server.caller_uid, data, self.server.role_session)
                            or author_pins.lookup(path, self.server.caller_uid, data, self.server.role_session))
                if settlement is None: return self.fail(403,'engineering_settlement_unbound')
            if path == '/v1/control':
                try: req=json.loads(data)
                except ValueError: return self.fail(400,'candidate_stop_body')
                exact_stop=(type(req) is dict and set(req)=={'request_id','expected_coordinator_epoch','stopped'} and req['stopped'] is True)
                exact_start=(self.server.caller_uid==983 and type(req) is dict and req.get('stopped') is False
                            and req==json.loads(Path('/var/lib/uif-local-authority-candidate/bootstrap-startup-original.json').read_bytes()))
                if not (exact_stop or exact_start):
                    return self.fail(409,'candidate_control_scope')
            if path == '/v1/transition/original':
                try: request=json.loads(data)
                except ValueError: return self.fail(400,'candidate_original_scope')
                control_read=(self.server.caller_uid==983 and type(request) is dict
                              and set(request)=={'installation_sha256','session_id','request_id'}
                              and (request['request_id'] in ('foo-local-candidate-park-20261208','foo-local-native-select-7d054c2-epoch4')
                                   or pinned_engineering_original(path, self.server.caller_uid, data)))
                if control_read:
                    normal_standing = False
                if not control_read and not normal_packet:
                    settlement=(pinned_settlement(path, self.server.caller_uid, data, self.server.role_session)
                            or assess_pins.lookup(path, self.server.caller_uid, data, self.server.role_session)
                            or author_pins.lookup(path, self.server.caller_uid, data, self.server.role_session))
                    if settlement is None:
                        return self.fail(403,'candidate_original_scope')
            if path == AUTHOR_ATTEST or (settlement is not None
                    and settlement.get('schema') == AUTHOR_SETTLEMENT and self.server.caller_uid == 983):
                try:
                    if (struct.unpack('3i',self.request.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[0]
                            != service_pid('uif1348-control.service')):
                        return self.fail(403,'author_settlement_peer')
                except (OSError,ValueError,subprocess.SubprocessError):
                    return self.fail(403,'author_settlement_peer')
            if path == '/v1/native/assignment/read' and not scoped_native_assignment_read(data, self.server.caller_uid):
                return self.fail(403,'scope_or_source_unbound')
            if path == '/v1/claim/no-write' and not scoped_assess_authority_read(data, self.server.caller_uid):
                return self.fail(403,'candidate_claim_no_write_scope')
            if path == '/v1/claim/read':
                try: request=json.loads(data)
                except ValueError: return self.fail(400,'candidate_claim_read_scope')
                if (self.server.caller_uid != 1000 or type(request) is not dict
                        or set(request) != {'project','identifier','by_attempt'}
                        or request['project'] != 'UIF' or type(request['by_attempt']) is not bool
                        or type(request['identifier']) is not str
                        or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', request['identifier']) is None):
                    return self.fail(403,'candidate_claim_read_scope')
            body=base64.b64encode(data).decode('ascii')
        fence = getattr(self.server, 'retirement_fence', None)
        read_only = fence is not None and path in RETIREMENT_READS
        with lock, ExitStack() as request_scope:
            try:
                if fence is not None and not read_only:
                    request_scope.enter_context(fence.shared())

                def call_engine(route, encoded, permit=None, *, peer=None, normal_only=False):
                    try:
                        child.stdin.write(json.dumps({'peer':self.server.role_peer if peer is None else peer,
                            'path':route,'body':encoded,'permit':permit,'normal_only':normal_only,
                            'read_only':read_only})+'\n')
                        child.stdin.flush()
                        result = engine_reply(child, 5, 24*1024*1024)
                        return result,base64.b64decode(result['body'],validate=True)
                    except BaseException:
                        # An uncertain reply cannot prove that the engine finished.
                        # Its inherited descriptor keeps the fence until it exits.
                        if fence is not None:
                            fence.abandon()
                        child.kill()
                        raise
                if path in (ASSESS_REGISTER,AUTHOR_REGISTER):
                    if prepared_pin is None or caller_pid != service_pid('uif1348-control.service'):
                        return self.fail(403,'assess_register_peer')
                    def native_read(route, inputs):
                        encoded=base64.b64encode(settlement_wire(inputs)).decode('ascii')
                        result, raw=call_engine(route, encoded, peer=roles['native']['peer'])
                        if result['status'] != 200:
                            raise ValueError('assess Native read unverified')
                        return settlement_json(raw)
                    observe_claim=lambda doc:native_read('/v1/claim/read',doc)
                    pin=(author_pins.publish(prepared_pin,observe_claim=observe_claim)
                         if path == AUTHOR_REGISTER else assess_pins.publish(prepared_pin,
                             observe_claim=observe_claim,
                             observe_no_write=lambda doc:native_read('/v1/claim/no-write',doc)))
                    blob=settlement_wire(pin)
                    self.send_response(200)
                    self.send_header('Content-Type','application/json')
                    self.send_header('Content-Length',str(len(blob)))
                    self.end_headers()
                    self.wfile.write(blob)
                    return
                if path == '/v1/release':
                    current=base64.b64encode(settlement_wire({'current':settlement['lease']})).decode('ascii')
                    verified,readback=call_engine('/v1/completion/read',current)
                    if (verified['status']!=200
                            or settlement_wire(settlement_json(readback))!=settlement_wire(settlement['completion'])):
                        return self.fail(409,'engineering_completion_unverified')
                if path in STOPPED_AUTHOR_NATIVE_ROUTES:
                    try:
                        if caller_pid != service_pid('stokowski-foo.service'):
                            return self.fail(403,'normal_delivery_owner_not_current')
                    except (OSError,ValueError,subprocess.SubprocessError):
                        return self.fail(403,'normal_delivery_owner_not_current')
                reply,blob=call_engine(path,body,self.headers.get('uif-dispatch-permit'),
                    normal_only=(self.command=='POST' and normal_standing))
                if (settlement is not None and settlement['schema'] in (ASSESS_SETTLEMENT, AUTHOR_SETTLEMENT)
                        and reply['status'] == 200):
                    if path == '/v1/completion/read':
                        expected = settlement['completion']
                    elif self.server.caller_uid == 983 and path in (ASSESS_ATTEST, AUTHOR_ATTEST, '/v1/transition/original'):
                        expected = {'completion': settlement['completion']}
                    else:
                        expected = None  # Native release replies have the release receipt, checked upstream.
                    if expected is not None and settlement_wire(settlement_json(blob)) != settlement_wire(expected):
                        return self.fail(409,'engineering_completion_unverified')
            except RetirementFenceBusy:
                return self.fail(503,'retirement_fence_busy')
            except (OSError,ValueError,KeyError):
                return self.fail(503,'local_authority_unavailable')
        self.send_response(reply['status'])
        for key,val in reply['headers'].items():
            if key.lower() in {'content-type','uif-receipt-sha256','retry-after'}:
                self.send_header(key,val)
        self.send_header('Content-Length',str(len(blob)));self.end_headers();self.wfile.write(blob)

if __name__=='__main__':
    socket_dir, state_dir=map(Path,sys.argv[1:3])
    socket_dir=strict_dir(socket_dir,0o755);state_dir=strict_dir(state_dir,0o700)
    cfg=state_dir/'receiver.json'
    st=cfg.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or stat.S_IMODE(st.st_mode)!=0o600:
        raise ValueError('receiver envelope custody')
    envelope=json.loads(cfg.read_bytes()); roles=envelope['socket_roles']
    retirement_fence = RetirementFence.from_environment(os.environ)
    stopped_mount = stopped_author_enrollment(
        state_dir, os.environ.get('UIF_FOO_STOPPED_AUTHOR_ENROLLMENT_SHA256'))
    if set(roles)!={'native','control'} or roles['native']['uid']==roles['control']['uid']:
        raise ValueError('receiver requires distinct native and control UIDs')
    for role,r in roles.items():
        if (set(r)!={'peer','uid','gid'} or type(r['uid']) is not int or r['uid']<=0
                or type(r['gid']) is not int or r['gid']<=0 or
                envelope['configuration']['peers'][r['peer']]['role']!=role):
            raise ValueError('receiver role pin')
    from foo_assess_settlement_pins import AssessSettlementPins, NativeRetainedAssess
    sys.path.append('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages')
    from uif.stokowski_cloudflare.assess_native_observer import bind_native_assess_client
    from uif.stokowski_cloudflare.assess_observer_lifecycle import BROKER_ENDPOINT
    read_assess=bind_native_assess_client(endpoint=BROKER_ENDPOINT,caller_uid=0,
        native_pid=lambda:service_pid('stokowski-foo.service'))
    def read_native_pin(attempt, claim):
        result=read_assess(attempt,claim)
        return None if result is None else NativeRetainedAssess(result.raw,result.original_sha256,result.lease)
    index=state_dir/'assess-original-pins'
    index.mkdir(mode=0o700,exist_ok=True)
    strict_dir(index,0o700)
    peers=envelope['configuration']['peers']
    assess_pins=AssessSettlementPins(index,native_uid=roles['native']['uid'],
        control_uid=roles['control']['uid'],native_session=peers[roles['native']['peer']]['session_id'],
        control_session=peers[roles['control']['peer']]['session_id'],realm=SETTLEMENT_REALM,
        read_retained_native=read_native_pin)
    from dataclasses import asdict
    from foo_author_settlement_pins import AuthorSettlementPins
    from uif.stokowski_cloudflare.author_terminal_transport import bind_native_author_observation_client
    author_index=state_dir/'author-original-pins'
    author_index.mkdir(mode=0o700,exist_ok=True)
    strict_dir(author_index,0o700)
    observe_author=bind_native_author_observation_client(
        endpoint=Path('/run/uif-1348-7cf1f8ae/native/author-original-root.sock'), caller_uid=0,
        native_pid=lambda:service_pid('stokowski-foo.service'), release_sha256='4f8391e0f79888112ca018ec0a04bf2dd4a157c73cda36c916a775e235d36491')
    def read_author_pin(attempt, original):
        evidence=observe_author(attempt, original)
        return None if evidence is None else asdict(evidence)
    author_pins=AuthorSettlementPins(author_index,native_uid=roles['native']['uid'],
        control_uid=roles['control']['uid'],native_session=peers[roles['native']['peer']]['session_id'],
        control_session=peers[roles['control']['peer']]['session_id'],realm=SETTLEMENT_REALM,
        read_retained_native=read_author_pin)
    lock_fd=os.open(state_dir/'receiver.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    fcntl.flock(lock_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    lock=threading.Lock()
    child = start_engine(sys.argv[3], state_dir, cfg, retirement_fence)
    servers=[]
    try:
        for role,r in roles.items():
            member=socket_dir/(role+'.sock')
            if os.path.lexists(member): raise RuntimeError('existing role socket')
            server=UnixReceiver(str(member),Handler)
            st=member.lstat(); os.chown(member,0,r['gid']);os.chmod(member,0o660)
            server.caller_uid=r['uid'];server.role_peer=r['peer']
            server.linear_bound=local_linear_bound(envelope)
            server.normal_delivery_bound=normal_delivery_standing(envelope)
            server.retirement_fence = retirement_fence
            if stopped_mount is not None:
                server.stopped_author_digest_mount = stopped_mount
            server.role_session=envelope['configuration']['peers'][r['peer']]['session_id']
            servers.append((server,member,st.st_ino))
            threading.Thread(target=server.serve_forever,daemon=True).start()
        notify = os.environ.get('NOTIFY_SOCKET')
        if notify:
            address = ('\x00' + notify[1:]) if notify.startswith('@') else notify
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
                control.sendto(b'READY=1', address)
        raise SystemExit(child.wait())
    finally:
        child.terminate()
        for server,member,ino in servers:
            server.server_close()
            if member.lstat().st_ino==ino: member.unlink()
