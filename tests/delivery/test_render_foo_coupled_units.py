"""Offline systemd-shape tests for the coupled unit renderer."""
from hashlib import sha256
import importlib.util
from pathlib import Path
from unittest import TestCase

from uif.handoff_store import Hold
from uif.stokowski_foo_isolation_effective import _unit_digest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('coupled_units', ROOT / 'tools/delivery/render_foo_coupled_units.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class CoupledUnitRendererTests(TestCase):
    def setUp(self):
        self.show = (b'ExecStart={ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -I -B '
                     b'/opt/old/entry.py --profile normal-uif --configuration /etc/uif.json '
                     b'; ignore_errors=no ; start_time=[n/a] ; stop_time=[n/a] ; pid=0 ; '
                     b'code=(null) ; status=0/0 }\n'
                     b'DropInPaths=/etc/systemd/system/example.service.d/20-old.conf '
                     b'/etc/systemd/system/example.service.d/90-owner.conf\n')
        self.dropins = ('/etc/systemd/system/example.service.d/20-old.conf',
                        '/etc/systemd/system/example.service.d/90-owner.conf')

    def render(self, **overrides):
        options = dict(unit='example.service', direction='forward', predecessor_show=self.show,
            predecessor_show_sha256=sha256(self.show).hexdigest(), predecessor_dropins=self.dropins,
            measured_launcher='/opt/old/entry.py', replacement_launcher='/opt/new/entry.py',
            measured_profile='normal-uif', approved_profile='uif1348-forward')
        return M.render_coupled_unit_override(**(options | overrides))

    def test_sanitized_systemd_shape_changes_only_launcher_and_profile(self):
        row = self.render()
        self.assertEqual(row.content, b'[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B '
            b'/opt/new/entry.py --profile uif1348-forward --configuration /etc/uif.json\n')
        self.assertEqual(row.predecessor_dropins, self.dropins)
        self.assertEqual(M.effective_command_sha256(
            '{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -I -B /opt/new/entry.py '
            '--profile uif1348-forward --configuration /etc/uif.json ; ignore_errors=no ; '
            'pid=9 ; status=0/0 }'), row.effective_command_sha256)

    def test_rejects_extra_command_and_unpinned_dropins(self):
        bad = self.show.replace(b' ; ignore_errors=no', b' ; ignore_errors=no ; ExecStart=/bin/false')
        with self.assertRaisesRegex(Hold, 'execstart'):
            self.render(predecessor_show=bad, predecessor_show_sha256=sha256(bad).hexdigest())
        with self.assertRaisesRegex(Hold, 'dropins'):
            self.render(predecessor_dropins=())

    def test_rejects_profile_ambiguity_and_directive_injection(self):
        duplicate = self.show.replace(b' --configuration', b' --profile normal-uif --configuration')
        with self.assertRaisesRegex(Hold, 'profile'):
            self.render(predecessor_show=duplicate, predecessor_show_sha256=sha256(duplicate).hexdigest())
        with self.assertRaisesRegex(Hold, 'launcher'):
            self.render(replacement_launcher='/new\nExecStart=/bin/false')
        with self.assertRaisesRegex(Hold, 'profile'):
            self.render(approved_profile='new\nExecStart')

    def test_preserves_measured_ignore_errors_policy(self):
        raw = self.show.replace(b'ignore_errors=no', b'ignore_errors=yes')
        row = self.render(predecessor_show=raw, predecessor_show_sha256=sha256(raw).hexdigest())
        self.assertIn(b'ExecStart=-/usr/bin/python3', row.content)


    def full_show(self, argv):
        return ('LoadState=loaded\nNeedDaemonReload=no\n'
                'FragmentPath=/etc/systemd/system/example.service\n'
                'ExecStart={ path=/usr/bin/python3 ; argv[]=' + argv +
                ' ; ignore_errors=no ; start_time=[n/a] ; stop_time=[n/a] ; pid=0 ; '
                'code=(null) ; status=0/0 }\n'
                'DropInPaths=' + ' '.join(self.dropins) + '\n').encode()

    def test_all_explicit_real_path_and_digest_options_replace_as_pairs(self):
        flags = ('--configuration', '--profile', '--custody-profile', '--manifest', '--site',
                 '--publisher-profile', '--stream', '--enrollment', '--feed')
        argv = '/usr/bin/python3 -I -B /opt/old/entry.py'
        replacements = {}
        for index, flag in enumerate(flags):
            old = '/etc/uif/old-' + flag[2:] + '.json'
            new = '/etc/uif/new-' + flag[2:] + '.json'
            argv += ' ' + flag + ' ' + old + ' ' + flag + '-sha256 ' + ('a'*64)
            replacements[flag] = dict(measured_path=old,replacement_path=new,
                measured_sha256='a'*64,replacement_sha256='b'*64)
        raw = self.full_show(argv)
        row = self.render(predecessor_show=raw, predecessor_show_sha256=sha256(raw).hexdigest(),
            measured_profile=None,approved_profile=None,argument_replacements=replacements,
            replacement_dropin='/etc/systemd/system/example.service.d/99-isolation.conf')
        for flag in flags:
            self.assertIn((flag + ' /etc/uif/new-' + flag[2:] + '.json').encode(),row.content)
            self.assertIn((flag + '-sha256 ' + 'b'*64).encode(),row.content)
        self.assertEqual(row.effective_dropins, (*self.dropins,
            '/etc/systemd/system/example.service.d/99-isolation.conf'))
        self.assertIsNotNone(row.effective_unit_sha256)

    def test_paired_profile_cannot_change_without_explicit_matching_digest(self):
        raw = self.full_show('/usr/bin/python3 /opt/old/entry.py --profile /etc/old.json --profile-sha256 ' + 'a'*64)
        options = dict(predecessor_show=raw, predecessor_show_sha256=sha256(raw).hexdigest(),
            measured_profile=None, approved_profile=None,
            replacement_dropin='/etc/systemd/system/example.service.d/99-isolation.conf')
        for values in ((None,None), ('c'*64,'b'*64)):
            replacement = dict(measured_path='/etc/old.json',replacement_path='/etc/new.json',
                measured_sha256=values[0],replacement_sha256=values[1])
            with self.subTest(values=values), self.assertRaisesRegex(Hold,'pin|predecessor'):
                self.render(**options,argument_replacements={'--profile':replacement})
        with self.assertRaisesRegex(Hold,'profile'):
            self.render(**(options | dict(measured_profile='old',approved_profile='new')))

    def test_normalized_full_manager_pin_matches_actual_expected_fields(self):
        argv = '/usr/bin/python3 -I /opt/old/entry.py --configuration /etc/old.json --configuration-sha256 ' + 'a'*64
        raw = self.full_show(argv)
        row = self.render(predecessor_show=raw,predecessor_show_sha256=sha256(raw).hexdigest(),
            measured_profile=None,approved_profile=None, replacement_dropin='/etc/systemd/system/example.service.d/99-isolation.conf',
            argument_replacements={'--configuration':dict(measured_path='/etc/old.json',replacement_path='/etc/new.json',
                measured_sha256='a'*64,replacement_sha256='b'*64)})
        actual = dict(LoadState='loaded',NeedDaemonReload='no',
            FragmentPath='/etc/systemd/system/example.service',
            DropInPaths=' '.join((*self.dropins,'/etc/systemd/system/example.service.d/99-isolation.conf')),
            ExecStart='{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -I /opt/new/entry.py '
                '--configuration /etc/new.json --configuration-sha256 ' + 'b'*64 +
                ' ; ignore_errors=no ; start_time=Mon 2030-01-01 ; stop_time=[n/a] ; pid=4321 ; code=(null) ; status=0/0 }')
        self.assertEqual(row.effective_unit_sha256,_unit_digest(actual))
        actual['DropInPaths'] = ' '.join(self.dropins)
        self.assertNotEqual(row.effective_unit_sha256,_unit_digest(actual))

    def test_native_launcher_only_has_no_invented_profile(self):
        raw = self.full_show('/usr/bin/python3 -I /opt/old/entry.py')
        row = self.render(predecessor_show=raw,predecessor_show_sha256=sha256(raw).hexdigest(),
            measured_profile=None,approved_profile=None,
            replacement_dropin='/etc/systemd/system/example.service.d/99-isolation.conf')
        self.assertEqual(row.content,b'[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I /opt/new/entry.py\n')
        self.assertNotIn(b'--profile',row.content)

    def test_unpaired_enrollment_preserves_argv_and_cannot_invent_digest_flag(self):
        raw = self.full_show('/usr/bin/python3 /opt/old/entry.py --enrollment /etc/old.json --check')
        options = dict(predecessor_show=raw,predecessor_show_sha256=sha256(raw).hexdigest(),
            measured_profile=None,approved_profile=None,
            replacement_dropin='/etc/systemd/system/example.service.d/99-isolation.conf')
        replacement = dict(measured_path='/etc/old.json',replacement_path='/etc/new.json',
            measured_sha256=None,replacement_sha256=None)
        row = self.render(**options,argument_replacements={'--enrollment':replacement})
        self.assertIn(b'--enrollment /etc/new.json --check',row.content)
        replacement['replacement_sha256'] = 'b'*64
        with self.assertRaisesRegex(Hold,'pair'):
            self.render(**options,argument_replacements={'--enrollment':replacement})

    def test_arbitrary_options_ambiguous_pair_and_dropin_precedence_refused(self):
        raw = self.full_show('/usr/bin/python3 /opt/old/entry.py --profile /etc/old.json --profile /etc/old.json')
        options = dict(predecessor_show=raw,predecessor_show_sha256=sha256(raw).hexdigest(),
            measured_profile=None,approved_profile=None,
            replacement_dropin='/etc/systemd/system/example.service.d/99-isolation.conf')
        replacement = dict(measured_path='/etc/old.json',replacement_path='/etc/new.json',
            measured_sha256=None,replacement_sha256=None)
        with self.assertRaisesRegex(Hold,'predecessor'):
            self.render(**options,argument_replacements={'--profile':replacement})
        with self.assertRaisesRegex(Hold,'options'):
            self.render(**options,argument_replacements={'--execute':replacement})
        with self.assertRaisesRegex(Hold,'dropin_order'):
            self.render(**(options | dict(replacement_dropin='/etc/systemd/system/example.service.d/10-early.conf')))
