"""Render the selected release's apply and Control activation from reviewed predecessor inputs."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re

BASE = Path('/home/user/src/bugfix/uif1356-paired-retained-dfc5e8ba')
PACKAGE = Path('/home/user/src/bugfix/uif1348-paired-pool-6ea95720')


def render(source, target, replacements):
    code = source.read_text()
    for old, new in replacements:
        assert old in code, old
        code = code.replace(old, new)
    if target.name == 'apply_reconciled.py':
        code = add_terminal_cutover_checks(code)
    with target.open('xb') as stream:
        stream.write(code.encode())
    print(sha256(target.read_bytes()).hexdigest(), target)



def add_terminal_cutover_checks(code):
    updates = (
        ("    target = original.effective_original", """    target = original.effective_original
    # Verify the exact predecessor archive while the existing service is still available.
    import stage_commissioned_normal_runtime as staging
    previous = upgrade.decode_upgrade_original(
        read(ROOT / 'prior-selection-original.json', original.prior_original_sha256, 0o400),
        original.prior_original_sha256)
    prior_members = staging._members(
        read(ROOT / 'prior-bundle.tar', previous.staged.archive_sha256, 0o400), previous.staged)
    prior_receipt = staging.guard.encode({'schema': 'uif.foo-normal-runtime-staged/1', **vars(previous.staged)})
    prior_members[staging.RECEIPT] = (prior_receipt, 0o400)
    staging._verify_directory(Path(before.stage), prior_members)"""),
        ("import json, os, stat, subprocess, sys", "import json, os, sqlite3, stat, subprocess, sys"),
        ("    assert state['pool']['global_running'] == 0 and not state['retrying']",
         "    assert state['pool']['global_running'] == 0 and not state['retrying']"),
        ("(old['issue_id'],'settling',0)", "(old['issue_id'], 'settling', 0)"),
        ("def journals(retained):", """def review_pending():
    root = Path('/var/lib/uif-stokowski')
    effects = root / 'native-core-workspaces/uif/UIF-1358/.git/uif-original-effects'
    result = read(effects / '10b972637e872ba2e3a141f698120e9ffdf2d414b056eae23d6dce26709825f2.codex-result',
                  'f917145ac644688670de0f7eb49c4012f7fde8e8af95306fb6b20f0f6e2c33cb')
    assert json.loads(result)['status'] == 'succeeded'
    signal = read(effects / '529ac9f75a9b1a6aacb8e341685a9c88f07725a998cb2308f4b840de98b9414e.ordinary-completion-signal',
                  '3df954f73bc70b694b23c8ce48ef73fe6080815d067e1894b3a2c1ae665b33ed')
    digest = lambda value: pin(encode(value).removesuffix(b'\\n'))
    original = digest({'schema': 'uif.ordinary-review-run/1', 'signal': json.loads(signal)})
    assert original == 'bad0ef752bd26c887b736f11bea6f9452e110a9b6f7dd3cde4b8196b24152b35'
    verdict = digest({'schema': 'uif.ordinary-review-verdict/1', 'signal': json.loads(signal)})
    lease = 'ordinary-review-' + digest({'schema': 'uif.ordinary-pool-review-preparation/1', 'original_id': original})
    slot = digest({'schema': 'uif-role-slot/2', 'lease_id': lease})
    assert slot == '47f8c106a4a0fbf074afbb8b74682dc3ef85aa4b30ee6eeae59102ea55c7ccbe'
    with sqlite3.connect('file:' + str(root / 'runtime/pool/state.sqlite') + '?mode=ro', uri=True) as db:
        assert db.execute("SELECT COUNT(*) FROM leases WHERE status IN ('running','cancel_requested','uncertain') OR id=?",
                          (lease,)).fetchone() == (0,)
    pending = root / 'runtime/ordinary-review'
    assert not os.path.lexists(pending / 'records' / (original + '.json'))
    assert not os.path.lexists(root / 'ordinary-uif1348/reviewer' / (verdict + '.ordinary-review'))
    assert not os.path.lexists(Path('/var/lib/uif-role-attempts/review') / slot)
    slot_root = pending / slot
    assert slot_root.is_dir() and not slot_root.is_symlink()
    assert (slot_root / 'projection').is_dir()
    return {str(slot_root / file): pin((slot_root / file).read_bytes()) for file in
            ('admission.json', 'fence.json', 'intent.json', 'launch.json', 'request.json')}


def journals(retained):"""),
        ("    retained = json.loads(read(snapshot,WORK))", """    retained = json.loads(read(snapshot,WORK))
    retained['author_results'].append({
        'issue': 'UIF-1358', 'issue_id': '7358c805-934f-4fb6-81f7-ab0a0e93ccbc',
        'claim_request_id': '529ac9f75a9b1a6aacb8e341685a9c88f07725a998cb2308f4b840de98b9414e',
        'native_original_id': '10b972637e872ba2e3a141f698120e9ffdf2d414b056eae23d6dce26709825f2'})"""),
        ("    preserved = journals(retained)", "    preserved = journals(retained) | review_pending()"),
        ("assert journals(retained) == preserved", "assert (journals(retained) | review_pending()) == preserved"),
        ("'checked_original_effects':preserved,'active_pool':0,'paused':paused",
         "'checked_original_effects':preserved,'active_pool':0,'dashboard_settling':0,'paused':paused"),
    )
    for old, new in updates:
        assert old in code, old
        code = code.replace(old, new)
    compile(code, "apply_settlement.py", "exec")
    return code


def main():
    parser = ArgumentParser()
    for name in ('pair', 'preparation', 'original', 'stage_receipt'):
        parser.add_argument(name)
    args = parser.parse_args()
    assert all(re.fullmatch('[a-f0-9]{64}', value) for value in vars(args).values())
    artifact = json.loads((PACKAGE / 'artifact-receipt.json').read_bytes())
    assert artifact['source_head'] == '6ea957202e0042a8e53a386b1dd96cf263cfde88'
    render(BASE / 'apply_settlement.py', PACKAGE / 'apply_reconciled.py', (
        ('Apply the protected 7b3b38b6 pair', 'Apply the protected 6ea95720 pair'),
        ("PAIR = '6e4c935c3fcc8cfb6338bcb63f900c19729f283ed1ba3e77eb35d758f9f9a0d9'", f"PAIR = {args.pair!r}"),
        ('0a0d3b0132c382ec446c1da6083ca3cbf15b18696c8d4f402ce157b69cbae477', '6e4c935c3fcc8cfb6338bcb63f900c19729f283ed1ba3e77eb35d758f9f9a0d9'),
        ('0d85ccddb5302bd03fb9748f725a2bd51db83225fa9076bcf5e10ac2c0c61757', args.preparation),
        ('9b3c0d6e6fae282f67954b5eaa96725506866c946c68e77853137d626ca9f46e', args.original),
        ('c514249543cf17589620e6a388c5988438755e715d9cc246558ed20a62a6e24d', args.stage_receipt),
        ('d9c99b7f32ec96cb0423e28939f5b9413c79e2b8b73462adb821e2bd061a742e', artifact['role_member_pins_sha256']),
        ('d2ffe17a23db2defc0ba29c957bd216672824a29187f7a07d05ccb6bd231b97b', 'd9c99b7f32ec96cb0423e28939f5b9413c79e2b8b73462adb821e2bd061a742e'),
        ('2288bf1221c14eda8adcdf5ff3997cf7', '4a0766425e2e49828ec2584c4eac7b18'),
        (str(BASE), str(PACKAGE)),
    ))
    render(BASE / 'activate_settlement.py', PACKAGE / 'activate_reconciled.py', (
        ('dfc5e8ba', '6ea95720'),
        ('5b6de0fd', 'dfc5e8ba'),
        ('dea9d7a6df112604ddc6b0f292f2b0a9bcab062d613df3d353ab26dd5a456a6c', artifact['release_binding_sha256']),
        ('6e4c935c3fcc8cfb6338bcb63f900c19729f283ed1ba3e77eb35d758f9f9a0d9', args.pair),
    ))


if __name__ == '__main__':
    main()
