import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import test from 'node:test';
import {verifyOffmenuOwnerBinding} from './offmenu-owner-integration.mjs';

test('ordinary owner integration has no issue-id fallback table', async () => {
  const source = await readFile(new URL('./offmenu-owner-integration.mjs', import.meta.url), 'utf8');
  assert.equal(source.includes('const ISSUES ='), false);
  assert.match(source, /if\(p===undefined\) fail\('owner-source-projection'\)/);
  assert.match(source, /p\.issue_id.*p\.identifier.*p\.handoff_sha256/s);
});

test('ordinary binding refuses an issue without its owner projection', () => {
  assert.throws(
    () => verifyOffmenuOwnerBinding({}, {}),
    /offmenu-owner-binding-held: owner-source-projection/,
  );
});
