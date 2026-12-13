// Optional local Authority binding. Only the maintenance owner stages exact
// previously authenticated originals; this loader cannot create evidence.
import { constants, closeSync, fstatSync, lstatSync, openSync, readSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { createHash } from 'node:crypto';
import { canonical, fields, need, object, sha, token } from './protocol.mjs';

const limit = 262144;
const schema = 'uif.foo-stopped-author-enrollment/1';
const roles = ['control', 'native', 'workspace'];
const pin = raw => createHash('sha256').update(raw).digest('hex');

function readProtected(path, expected) {
  need(path === resolve(path) && path.startsWith('/') && sha(expected), 'stopped_author_enrollment_path');
  for (let p = dirname(path); ; p = dirname(p)) {
    const info = lstatSync(p);
    need(info.isDirectory() && info.uid === 0 && !(info.mode & 0o022), 'stopped_author_enrollment_custody');
    if (p === '/') break;
  }
  const fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const before = fstatSync(fd);
    need(before.isFile() && before.uid === 0 && before.nlink === 1 &&
      (before.mode & 0o777) === 0o400 && before.size > 0 && before.size <= limit,
      'stopped_author_enrollment_custody');
    const raw = Buffer.alloc(before.size + 1);
    let used = 0, count;
    while (used < raw.length && (count = readSync(fd, raw, used, raw.length - used, null))) used += count;
    const after = fstatSync(fd);
    need(used === before.size && before.mtimeMs === after.mtimeMs && before.ctimeMs === after.ctimeMs &&
      before.size === after.size && pin(raw.subarray(0, used)) === expected, 'stopped_author_enrollment_digest');
    const text = raw.subarray(0, used).toString('utf8');
    const value = JSON.parse(text);
    need(canonical(value) === text, 'stopped_author_enrollment_wire');
    return value;
  } finally { closeSync(fd); }
}

export function bindStoppedAuthorEnrollment(directory, expected, read = readProtected) {
  if (expected === undefined) return null;
  need(sha(expected) && typeof directory === 'string', 'stopped_author_enrollment_pin');
  const manifestPath = join(directory, 'stopped-author-enrollment.json');
  const checked = () => read(manifestPath, expected);
  const initial = checked();
  const releasePinned = Object.hasOwn(initial, 'native_release_sha256');
  fields(initial, 'schema', 'binding', 'evidence', 'read_sha256', 'attest_sha256',
    ...(releasePinned ? ['native_release_sha256'] : []));
  need(initial.schema === schema && sha(initial.read_sha256) && sha(initial.attest_sha256)
    && (!releasePinned || sha(initial.native_release_sha256)),
    'stopped_author_enrollment_schema');
  const {binding, evidence} = initial;
  fields(binding, 'installation_sha256', 'control_session', 'fence', 'scope_sha256',
    'admission_original_sha256', 'workspace_observer');
  fields(evidence, ...roles);
  const sessions = [binding.control_session, binding.fence?.owner_session, binding.workspace_observer?.session_id];
  need(sha(binding.installation_sha256) && sha(binding.scope_sha256) && sha(binding.admission_original_sha256)
    && sessions.every(token) && new Set(sessions).size === roles.length
    && roles.every(role => sha(evidence[role])) && new Set(Object.values(evidence)).size === roles.length,
    'stopped_author_enrollment_roles');
  const original = canonical(initial);
  function reader(role, index) {
    return () => {
      need(canonical(checked()) === original, 'stopped_author_enrollment_changed');
      const r = read(join(directory, 'stopped-author-' + role + '.json'), evidence[role]);
      fields(r, 'schema', 'role', 'session_id', 'installation_sha256', 'admission_original_sha256', 'payload');
      need(r.schema === 'uif.foo-stopped-author-observation/1' && r.role === role &&
        r.session_id === sessions[index] && r.installation_sha256 === binding.installation_sha256 &&
        r.admission_original_sha256 === binding.admission_original_sha256 && object(r.payload),
        'stopped_author_observer_binding');
      return r.payload;
    };
  }
  function permits(path, body) {
    if (canonical(checked()) !== original) return false;
    const expected = path === '/v1/ordinary/delivery/stopped-author/read' ? initial.read_sha256
      : path === '/v1/ordinary/delivery/stopped-author/attest' ? initial.attest_sha256 : ['/v1/ordinary/delivery/stopped-author/release', '/v1/ordinary/delivery/stopped-author/release-original'].includes(path)
        ? initial.native_release_sha256 ?? null : null;
    return expected !== null && pin(Buffer.from(canonical(body))) === expected;
  }
  return {binding, permits, readControl:reader('control', 0), readNative:reader('native', 1),
    readWorkspace:reader('workspace', 2)};
}
