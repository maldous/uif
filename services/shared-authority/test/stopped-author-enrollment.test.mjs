import assert from 'node:assert/strict';
import test from 'node:test';
import { bindStoppedAuthorEnrollment } from '../stopped-author-enrollment.mjs';

const pin = c => c.repeat(64);
function fixture() {
  const binding = {installation_sha256:pin('1'), control_session:'c', fence:{owner_session:'n'},
    scope_sha256:pin('2'), admission_original_sha256:pin('3'), workspace_observer:{session_id:'w'}};
  const m = {schema:'uif.foo-stopped-author-enrollment/1', binding,
    evidence:{control:pin('4'), native:pin('5'), workspace:pin('6')},
    read_sha256:pin('7'), attest_sha256:pin('8')};
  const files = new Map([['stopped-author-enrollment.json', [pin('0'), m]]]);
  for (const [role, session_id] of Object.entries({control:'c', native:'n', workspace:'w'})) {
    files.set('stopped-author-' + role + '.json', [m.evidence[role], {
      schema:'uif.foo-stopped-author-observation/1', role, session_id, installation_sha256:pin('1'),
      admission_original_sha256:pin('3'), payload:{subject:role},
    }]);
  }
  const read = (path, expected) => {
    const row = files.get(path.split('/').at(-1));
    assert.equal(row?.[0], expected, 'pin');
    return structuredClone(row[1]);
  };
  return {m, files, read};
}

test('absent enrollment performs no filesystem reads', () => {
  assert.equal(bindStoppedAuthorEnrollment('/private', undefined, () => assert.fail()), null);
});

test('three separate originals are read under pins on every observation', () => {
  const {read, files} = fixture();
  const ports = bindStoppedAuthorEnrollment('/private', pin('0'), read);
  assert.equal(ports.readControl().subject, 'control');
  assert.equal(ports.readNative().subject, 'native');
  assert.equal(ports.readWorkspace().subject, 'workspace');
  files.get('stopped-author-native.json')[0] = pin('9');
  assert.throws(ports.readNative, /pin/);
});

test('cross-role and post-enrollment changes are rejected', () => {
  const {read, m, files} = fixture();
  const ports = bindStoppedAuthorEnrollment('/private', pin('0'), read);
  files.get('stopped-author-workspace.json')[1].session_id = 'n';
  assert.throws(ports.readWorkspace, /observer_binding/);
  m.binding.control_session = 'replacement';
  assert.throws(ports.readControl, /enrollment_changed/);
  m.binding.control_session = 'n';
  assert.throws(() => bindStoppedAuthorEnrollment('/private', pin('0'), read), /enrollment_roles/);
});
