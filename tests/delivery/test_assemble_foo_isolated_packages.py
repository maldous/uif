from hashlib import sha256
import importlib.util
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import json
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[2]
from uif.handoff_store import digest, wire
SPEC = importlib.util.spec_from_file_location(
    'isolated_packages', ROOT / 'tools/delivery/assemble_foo_isolated_packages.py'
)
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


def pinned(raw):
    return raw, sha256(raw).hexdigest()


class AssembleIsolatedPackagesTests(TestCase):
    def setUp(self):
        prior = {name: pinned(b'# predecessor ' + name.encode()) for name in M.BOOTSTRAP}
        candidate = {name: pinned((ROOT / 'src' / name).read_bytes()) for name in M.BOOTSTRAP}
        launcher = (
            b'def start(owner):\n'
            b'    from uif.stokowski_cloudflare.retained_retry_holds import bind_retained_startup\n'
            b'    _restore_retained_startup = bind_retained_startup("/opt/prior", "' + b'a' * 64 + b'")\n'
            b'    _restore_retained_startup(owner)\n'
            b'if __name__ == "__main__":\n'
            b'    if _GuardedHash.sha256(_GuardedPath(_GuardedAdmission.__file__).read_bytes()).hexdigest() != "'
            + prior[M.ADMISSION][1].encode() + b'": raise SystemExit(78)\n'
            b'    for _Name, _Pin in (("native_composition", "' + prior[M.COMPOSITION][1].encode()
            + b'"), ("launcher", "' + prior[M.ADMISSION][1].encode() + b'")):\n'
            b'        pass\n'
            b'    _StartupSys.path.insert(0, str(_Site))\n'
        )
        payloads = {name: (ROOT / 'src' / name).read_bytes()
                    for name in M._RENDER.ISOLATED_MEMBERS}
        payloads[M._RENDER.ISOLATED_STARTUP] = b'pass\n'
        owners = {name: (ROOT / name).read_bytes() for name in M.OWNER_MEMBERS}
        self.options = dict(
            forward_bootstrap=candidate, inverse_bootstrap=prior,
            owner_payloads=owners, owner_pins={name: sha256(raw).hexdigest() for name,raw in owners.items()},
            forward=pinned(launcher + b'# forward\n'), inverse=pinned(launcher),
            previous={'path': '/opt/prior', 'sha256': 'a' * 64},
            module_payloads=payloads,
            module_pins={name: sha256(raw).hexdigest() for name, raw in payloads.items()},
            source_commit='1' * 40,
            original_operation='offline-assembly',
        )
        failed = dict(issue_id='4d77dd5b-3953-471f-aecc-a0ba78deeef1', issue_identifier='UIF-1',
            state_name='investigate', status='failed', session_id=None,
            **{name: value * 64 for name, value in zip(
                ('claim_sha256', 'fence_sha256', 'journal_sha256', 'replay_fence_sha256',
                 'owner_sha256', 'workspace_sha256', 'original_sha256'), '1234567')})
        retry = dict(issue_id='5d77dd5b-3953-471f-aecc-a0ba78deeef1', issue_identifier='UIF-2',
            attempt=1, error='paused', status=None, state_name=None, session_id=None)
        settlement = dict(project='UIF', issue_id='00000000-0000-4000-8000-000000000001',
            issue_identifier='UIF-3', state_name='publish', attempt=1, session_id='attempt-1',
            status='settling', settlement_sha256='8'*64, workspace_sha256='9'*64)
        original = dict(issue_id=settlement['issue_id'], attempt_id=settlement['session_id'],
            fence_sha256='a'*64, claim_sha256='b'*64, journals_sha256='c'*64,
            replay_fence_sha256='d'*64)
        custody = dict(
            failed=failed, global_cap=64, projects=['UIF'], retrying=[{
                key: retry[key] for key in ('issue_id', 'issue_identifier', 'attempt', 'error')}],
            settling=[dict(issue_id=settlement['issue_id'], issue_identifier=settlement['issue_identifier'],
                           status='settling', session_sha256=digest(settlement['session_id']))], uif_cap=64,
            unavailable=['attempt', 'error'],
        )
        reservations = [dict(fence_sha256=original['fence_sha256'], claim_sha256=original['claim_sha256'],
                             journals_sha256=original['journals_sha256'],
                             replay_fence_sha256=original['replay_fence_sha256']),
                        dict(fence_sha256=failed['fence_sha256'], claim_sha256=failed['claim_sha256'],
                             journals_sha256=failed['journal_sha256'],
                             replay_fence_sha256=failed['replay_fence_sha256'])]

        reservations.sort(key=lambda row: row['fence_sha256'])

        def pair(direction):
            failed_row = dict(failed, direction=direction,
                attempt={'unavailable': 'attempt'}, error={'unavailable': 'error'})
            checkpoint = dict(schema='uif.foo-held-startup-checkpoint/2',
                operation_sha256=sha256(b'offline-assembly').hexdigest(), native_unit='native.service', native_uid=1000,
                installer_unit='installer.service', socket=f'/run/{direction}.sock', project='UIF',
                predecessor_invocation='a'*32,
                failed_sha256=digest([failed_row]), retrying_sha256=digest([retry]),
                settlements_sha256=digest([settlement]), settlements=[settlement],
                settlement_originals=[original])
            checkpoint_raw = wire(checkpoint)
            profile = dict(schema='uif.native-isolated-startup/1', project='UIF',
                checkpoint_sha256=digest(checkpoint), paused_projects=['UIF'], direction=direction,
                failed=[failed_row], retrying=[retry])
            return wire(profile), checkpoint_raw

        forward_profile, forward_checkpoint = pair('forward')
        inverse_profile, inverse_checkpoint = pair('rollback')
        self.options.update(
            custody=custody, custody_sha256=digest(custody), reservations=reservations,
            forward_profile={'path': '/opt/forward-profile', 'sha256': digest(json.loads(forward_profile))},
            forward_checkpoint={'path': '/opt/forward-checkpoint', 'sha256': digest(json.loads(forward_checkpoint))},
            inverse_profile={'path': '/opt/inverse-profile', 'sha256': digest(json.loads(inverse_profile))},
            inverse_checkpoint={'path': '/opt/inverse-checkpoint', 'sha256': digest(json.loads(inverse_checkpoint))},
            forward_profile_payload=forward_profile, forward_checkpoint_payload=forward_checkpoint,
            inverse_profile_payload=inverse_profile, inverse_checkpoint_payload=inverse_checkpoint,
            operation_sha256=sha256(b'offline-assembly').hexdigest(),
            reservation_custody_sha256=digest(dict(projects=('UIF',), reservations=reservations)),
        )

    def test_returns_two_directional_launchers_and_complete_pinned_closure(self):
        files, manifest = M.assemble(**self.options)
        self.assertEqual(manifest['forward']['profile'], self.options['forward_profile'])
        self.assertEqual(manifest['inverse']['checkpoint'], self.options['inverse_checkpoint'])
        self.assertEqual(manifest['custody_sha256'], self.options['custody_sha256'])
        self.assertIn(b"direction='forward'", files['forward/launch.py'])
        self.assertIn(b"direction='rollback'", files['inverse/launch.py'])
        self.assertEqual(set(files), set(manifest['files']))
        self.assertIn('owners/tools/delivery/run_foo_probe_owner.py', files)
        self.assertIn('owners/src/uif/stokowski_foo_isolation_roles.py', files)
        self.assertEqual(manifest['payload_sha256'], digest(manifest['files']))
        self.assertNotIn('source_commit', manifest)
        self.assertEqual(manifest['files']['forward/launch.py'], sha256(files['forward/launch.py']).hexdigest())
        self.assertEqual(files['forward/profile.json'], self.options['forward_profile_payload'])
        self.assertEqual(files['inverse/checkpoint.json'], self.options['inverse_checkpoint_payload'])
        self.assertIn('venv/lib/python3.12/site-packages/uif/stokowski_foo_isolated_startup.py', files)

    def test_bootstrap_direction_and_original_pin_are_mandatory(self):
        files, _ = M.assemble(**self.options)
        for direction, other in (('forward', 'inverse'), ('inverse', 'forward')):
            launch = files[direction + '/launch.py']
            for name in M.BOOTSTRAP:
                raw, pin = self.options[direction + '_bootstrap'][name]
                self.assertIn(pin.encode(), launch)
                self.assertNotIn(self.options[other + '_bootstrap'][name][1].encode(), launch)
                self.assertEqual(files[direction + '/venv/lib/python3.12/site-packages/' + name], raw)
        for name, value in (('inverse_bootstrap', self.options['forward_bootstrap']),
                            ('forward_bootstrap', {}),
                            ('forward_bootstrap', self.options['forward_bootstrap'] |
                             {M.WRITABLE: (b'pass', '0'*64)})):
            with self.subTest(name=name), self.assertRaises(ValueError):
                M.assemble(**(self.options | {name: value}))

    def test_both_admission_guards_must_match_the_supplied_inverse(self):
        raw, _ = self.options['forward']
        prior = self.options['inverse_bootstrap'][M.ADMISSION][1].encode()
        self.assertEqual(raw.count(prior), 2)
        for bad in (raw.replace(prior, b'a'*64, 1), raw.replace(b'"launcher"', b'"another"'),
                    raw + b'other = "' + prior + b'"\n'):
            with self.assertRaises(ValueError):
                M.assemble(**(self.options | {'forward': pinned(bad)}))

    def test_rejects_unpinned_closure_and_invalid_operation_identity(self):
        with self.assertRaises(ValueError):
            M.assemble(**(self.options | {'module_pins': {}}))
        with self.assertRaises(ValueError):
            M.assemble(**(self.options | {'original_operation': '../not-an-operation'}))
        with self.assertRaises(ValueError):
            M.assemble(**(self.options | {'custody_sha256': '0' * 64}))

    def test_uses_the_readable_338_launcher_preimage_when_present(self):
        core = os.environ.get('UIF_FULL_NATIVE_CORE')
        if not core or len(Path(core).parents) < 4:
            self.skipTest('requires offline Foo launcher input')
        stage = Path(core).parents[3]
        launcher = stage / 'launch.py'
        if not launcher.is_file():
            self.skipTest('requires readable #338 launcher')
        raw = launcher.read_bytes()
        if sha256(raw).hexdigest() != 'e66fbbf5a5825b77cc71cd68f2a91dddcdeeb28a62ac863d5541a9e6482f3f25':
            self.skipTest('different predecessor')
        payloads = {name: (ROOT / 'src' / name).read_bytes()
                    for name in M._RENDER.ISOLATED_MEMBERS}
        options = self.options | dict(
            forward=pinned(raw), inverse=pinned(raw),
            inverse_bootstrap={name: pinned((Path(core) / name).read_bytes()) for name in M.BOOTSTRAP},
            previous={'path': str(stage / 'retained-startup.json'),
                      'sha256': 'b755fdf96bb11e2c182f843c721a2a108c743fb8f95f043ba8e1a923bbec277b'},
            module_payloads=payloads,
            module_pins={name: sha256(value).hexdigest() for name, value in payloads.items()},
            source_commit='1b4b45190d08926b12cb0910625fbabdfb6108cf',
        )
        files, manifest = M.assemble(**options)
        self.assertEqual(manifest['forward']['launcher_sha256'], sha256(files['forward/launch.py']).hexdigest())

        # Use only the actual packaged Python sources over the installed base.
        # Executing an entry point or reading a production profile is out of scope.
        check = """
import importlib, importlib.abc, importlib.util, json, pathlib, sys
sys.path.insert(0, sys.argv[1])
root = pathlib.Path(sys.argv[2])
sources = json.loads((root / 'sources.json').read_text())
class Overlay(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname in sources:
            return importlib.util.spec_from_file_location(fullname, root / sources[fullname])
sys.meta_path.insert(0, Overlay())
for name, path in sorted(sources.items()):
    assert pathlib.Path(importlib.import_module(name).__file__) == root / path
"""
        for direction in ('forward', 'inverse'):
            with self.subTest(direction=direction), TemporaryDirectory() as td:
                sources = {}
                site = 'venv/lib/python3.12/site-packages/'
                for name, raw in files.items():
                    for prefix in ('owners/src/', site, direction + '/' + site):
                        if name.startswith(prefix):
                            key = name[len(prefix):-3].replace('/', '.')
                            self.assertNotIn(key, sources)
                            sources[key] = name
                            path = Path(td) / name
                            path.parent.mkdir(parents=True, exist_ok=True)
                            path.write_bytes(raw)
                (Path(td) / 'sources.json').write_text(json.dumps(sources))
                subprocess.run([sys.executable, '-I', '-B', '-S', '-c', check, core, td],
                               check=True, timeout=30, cwd=td)

    def test_rejects_rebound_operation_and_incomplete_or_reordered_members(self):
        for change in (dict(original_operation='other-operation'), dict(owner_pins={}),
                       dict(reservations=self.options['reservations'][:1]),
                       dict(reservations=self.options['reservations'][::-1]),
                       dict(forward_profile_payload=self.options['forward_profile_payload'] + b' ')):
            with self.subTest(change=tuple(change)), self.assertRaises(ValueError):
                M.assemble(**(self.options | change))

    def test_both_directions_pin_real_entry_wrappers_and_refuse_role_drift(self):
        from uif.stokowski_foo_isolation_site import ROLES, role_enrollment
        sites = {}
        profiles = {}
        groups = ['A','B','C','D','E','UIF']
        operation = self.options['original_operation']
        root = Path('/protected')/operation
        raw, pin = pinned(b'def build_author_ports(**kwargs): pass\n')
        for key, d in (('forward','forward'),('inverse','rollback')):
            old, _ = self.options[key]
            self.options[key] = pinned(old + (
                "    _author_site_pin = " + repr(pin) + "\n"
                "    _module_bytes('ordinary_author_runtime_site.normal-v1.py', _author_site_pin)\n").encode())
            payload = key+'_profile_payload'
            profile = json.loads(self.options[payload])
            profile['paused_projects'] = groups
            self.options[payload] = wire(profile)
            self.options[key+'_profile']['sha256'] = digest(profile)
            profiles[key] = dict(path=str(root/key/'launcher.json'),sha256=digest(key))
            sites[key] = {role:role_enrollment(role=role, role_unit=role+'.service',
                role_uid=1000 if role=='native' else 0, installer_unit='installer.service',
                observer_socket='/run/installer/'+role+'.sock', operation_sha256=self.options['operation_sha256'],
                installation_sha256='9'*64, direction=d, projects=groups,
                custody_issue_id=profile['failed'][0]['issue_id'], handoff_path=str(root/key/'handoff.json'))
                for role in ROLES}
        self.options['custody']['projects'] = groups
        self.options['custody_sha256'] = digest(self.options['custody'])
        self.options['reservation_custody_sha256'] = digest(dict(projects=groups,
            reservations=self.options['reservations']))
        files, manifest = M.assemble(**self.options)
        kwargs = dict(original_author_site=(raw,pin),site_enrollments=sites,native_profiles=profiles,
                      install_root=root)
        linked, record = M.attach_isolated_sites(files, manifest, **kwargs)
        for key in sites:
            self.assertIn(record[key]['author_site_sha256'].encode(),linked[key+'/launch.py'])
            self.assertNotIn(pin.encode(),linked[key+'/launch.py'])
            for role in ROLES:
                self.assertIn(digest(sites[key][role]).encode(),linked[key+'/roles/'+role+'.py'])
        self.assertNotEqual(record['forward']['author_site_sha256'],record['inverse']['author_site_sha256'])
        sites['inverse']['control']['role_uid'] = 998
        with self.assertRaisesRegex(ValueError,'Inverse role'):
            M.attach_isolated_sites(files,manifest,**kwargs)
