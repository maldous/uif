"""Offline systemd-shape tests for the coupled unit renderer."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
from unittest import TestCase

from uif.handoff_store import Hold, digest, wire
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

    def test_forward_probe_resume_runtime_directory_is_bound(self):
        operation = 'a'*64
        value = dict(operation_sha256=operation, runtime_directory='uif-resume-'+operation[:16],
            socket_path='/run/uif-resume-'+operation[:16]+'/observer.sock',
            predecessor_runtime_directory='uif-normal-probe-owner', predecessor_mode='0710', predecessor_preserve='no')
        row = self.render(unit='uif-normal-probe-owner.service', probe_resume_socket=value)
        self.assertIn(b'RuntimeDirectory=uif-resume-aaaaaaaaaaaaaaaa\n', row.content)
        self.assertNotIn(b'RuntimeDirectory=uif-normal-probe-owner ', row.content)
        for changed in (dict(direction='inverse'), dict(unit='native.service'),
                        dict(probe_resume_socket=dict(value, predecessor_mode='0755'))):
            with self.subTest(changed=changed), self.assertRaisesRegex(Hold, 'probe_resume'):
                self.render(**(changed | ({} if 'probe_resume_socket' in changed else {'probe_resume_socket':value})))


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


    def maintenance_inputs(self, *, unit='example.service', action='verify'):
        profile = dict(schema='uif.foo-normal-source-owner-profile/1',
            installation_sha256='1'*64,release_sha256='2'*64,
            socket='/run/source.sock',source_unit=unit,native_unit='stokowski-foo.service',native_gid=1000,
            source_root='/protected/source',approval_root='/protected/approvals',
            publication_journal='/protected/publication',refresh_journal='/protected/refresh')
        configuration = dict(schema='uif.foo-normal-owner-configuration/3',
            installation_sha256='1'*64,release_sha256='2'*64,physical_release_sha256='3'*64)
        enrollment = dict(schema='uif.foo-source-maintenance-enrollment/1',profile_sha256=digest(profile),
            installation_sha256='1'*64,release_sha256='2'*64,project='UIF',repository='maldous/uif',
            action=action,approval_path='/protected/maintenance-approval.json',approval_sha256='4'*64,
            journal_root='/protected/maintenance-journal')
        inputs = dict(enrollment_path='/protected/source-maintenance-'+action+'.json',
            enrollment_sha256=digest(enrollment),enrollment_raw=wire(enrollment),
            profile_raw=wire(profile),configuration_raw=wire(configuration))
        command = ('/usr/bin/python3 -I -B /opt/old/entry.py --configuration /protected/owner.json '
            '--configuration-sha256 ' + digest(configuration) +
            ' --profile /protected/source-profile.json --profile-sha256 ' + digest(profile) +
            ' --metadata /protected/source-metadata.json --metadata-sha256 ' + '5'*64)
        return inputs,self.full_show(command)

    def render_maintenance(self, inputs, raw, **overrides):
        return self.render(predecessor_show=raw,predecessor_show_sha256=sha256(raw).hexdigest(),
            measured_profile=None,approved_profile=None,source_maintenance=inputs,
            replacement_dropin='/etc/systemd/system/example.service.d/99-isolation.conf',**overrides)

    def test_source_only_verified_pair_is_rendered_in_both_directions_and_manager_pin(self):
        inputs,raw = self.maintenance_inputs()
        for direction in ('forward','inverse'):
            row = self.render_maintenance(inputs,raw,direction=direction)
            expected = ('--maintenance-enrollment ' + inputs['enrollment_path'] +
                ' --maintenance-enrollment-sha256 ' + inputs['enrollment_sha256']).encode()
            self.assertIn(expected,row.content)
            self.assertIn('--maintenance-enrollment '+inputs['enrollment_path'],row.effective_manager_fields['ExecStart'])
            self.assertEqual(row.effective_unit_sha256,_unit_digest(row.effective_manager_fields))
            self.assertIn(b'--metadata /protected/source-metadata.json',row.content)
        ordinary = self.render(predecessor_show=raw,predecessor_show_sha256=sha256(raw).hexdigest(),
            measured_profile=None,approved_profile=None,
            replacement_dropin='/etc/systemd/system/example.service.d/99-isolation.conf')
        self.assertNotIn(b'--maintenance-enrollment',ordinary.content)

    def test_source_maintenance_rejects_wrong_owner_or_non_source_profile(self):
        inputs,raw = self.maintenance_inputs(unit='different-source.service')
        with self.assertRaisesRegex(Hold,'maintenance_owner'):
            self.render_maintenance(inputs,raw)
        inputs,raw = self.maintenance_inputs()
        profile = json.loads(inputs['profile_raw'])
        old = digest(profile)
        profile['schema'] = 'uif.not-a-source-profile/1'
        inputs['profile_raw'] = wire(profile)
        enrollment = json.loads(inputs['enrollment_raw'])
        enrollment['profile_sha256'] = digest(profile)
        inputs['enrollment_raw'] = wire(enrollment)
        inputs['enrollment_sha256'] = digest(enrollment)
        raw = raw.replace(old.encode(),digest(profile).encode())
        with self.assertRaisesRegex(Hold,'maintenance_owner'):
            self.render_maintenance(inputs,raw)

    def test_source_enrollment_and_selected_profile_configuration_pins_are_required(self):
        inputs,raw = self.maintenance_inputs()
        inputs['enrollment_sha256'] = 'f'*64
        with self.assertRaisesRegex(Hold,'maintenance_pin'):
            self.render_maintenance(inputs,raw)
        inputs,raw = self.maintenance_inputs()
        with self.assertRaisesRegex(Hold,'maintenance_pin'):
            self.render_maintenance(inputs,raw.replace(b'--configuration-sha256 ',b'--configuration-sha256 '+b'f'*64+b' '))
        profile = json.loads(inputs['profile_raw'])
        profile['source_root'] = '/changed/source'
        inputs['profile_raw'] = wire(profile)
        with self.assertRaisesRegex(Hold,'maintenance_pin'):
            self.render_maintenance(inputs,raw)

    def test_apply_requires_its_own_exact_pinned_envelope(self):
        verify,raw = self.maintenance_inputs()
        apply,apply_raw = self.maintenance_inputs(action='apply')
        self.assertNotEqual(verify['enrollment_sha256'],apply['enrollment_sha256'])
        stale = dict(apply,enrollment_sha256=verify['enrollment_sha256'])
        with self.assertRaisesRegex(Hold,'maintenance_pin'):
            self.render_maintenance(stale,apply_raw)
        self.assertIn(apply['enrollment_sha256'].encode(),self.render_maintenance(apply,apply_raw).content)

    def test_existing_maintenance_arguments_and_inline_forms_are_not_appended_again(self):
        inputs,raw = self.maintenance_inputs()
        for token in ('--maintenance-enrollment /old/envelope.json',
                      '--maintenance-enrollment=/old/envelope.json',
                      '--maintenance-enrollment-sha256='+('a'*64)):
            changed = raw.replace(b' ; ignore_errors=no',(' '+token+' ; ignore_errors=no').encode())
            with self.subTest(token=token),self.assertRaisesRegex(Hold,'maintenance_predecessor'):
                self.render_maintenance(inputs,changed)

    def test_source_maintenance_scope_path_and_arbitrary_append_refused(self):
        inputs,raw = self.maintenance_inputs()
        enrollment = json.loads(inputs['enrollment_raw'])
        enrollment['repository'] = 'another/project'
        inputs['enrollment_raw'] = wire(enrollment)
        inputs['enrollment_sha256'] = digest(enrollment)
        with self.assertRaisesRegex(Hold,'maintenance_scope'):
            self.render_maintenance(inputs,raw)
        inputs,raw = self.maintenance_inputs()
        inputs['enrollment_path'] = '/protected/source/envelope.json'
        with self.assertRaisesRegex(Hold,'maintenance_path'):
            self.render_maintenance(inputs,raw)
        inputs,raw = self.maintenance_inputs()
        with self.assertRaisesRegex(Hold,'options'):
            self.render_maintenance(inputs,raw,argument_replacements={
                '--maintenance-enrollment':dict(measured_path='/old',replacement_path='/new',
                    measured_sha256=None,replacement_sha256=None)})

    def test_source_metadata_follows_each_exact_configuration_and_cannot_be_omitted(self):
        inputs, raw = self.maintenance_inputs()
        profile = json.loads(inputs['profile_raw'])
        from tests.delivery.test_render_foo_coupled_profiles import source_metadata_inputs
        fixture = source_metadata_inputs()
        previous = fixture['prior_owner']
        old = dict(fixture['metadata'],source_profile_sha256=digest(profile))
        original = raw.replace(sha256(inputs['configuration_raw']).hexdigest().encode(),digest(previous).encode())
        original = original.replace(b'5'*64,digest(old).encode())
        for direction, release in [('forward','3'*64),('inverse','4'*64)]:
            current = dict(previous,schema='uif.foo-normal-owner-configuration/3',
                physical_release_sha256=release,writer_barrier=dict(directory='/protected/writers',
                device=3,inode=4,operation_sha256='c'*64))
            meta = dict(profile=profile,prior_owner=previous,selected_owner=current,metadata=old)
            options = dict(direction=direction,argument_replacements={'--configuration':dict(
                measured_path='/protected/owner.json',measured_sha256=digest(previous),
                replacement_path='/protected/'+direction+'/normal-owner.json',replacement_sha256=digest(current))})
            with self.assertRaisesRegex(Hold,'source_metadata'):
                self.render_maintenance(None,original,**options)
            row = self.render_maintenance(None,original,source_metadata=meta,**options)
            expected = digest(dict(old,owner_sha256=digest(current)))
            self.assertIn(('--metadata /protected/'+direction+'/source-metadata.json --metadata-sha256 '
                +expected).encode(),row.content)
            self.assertIn(('--profile-sha256 '+digest(profile)).encode(),row.content)
            for altered in (original.replace(digest(old).encode(),b'5'*64),
                            original.replace(b' --metadata ',b' --metadata=/other --metadata '),
                            original.replace(b' --profile ',b' --profile=/other --profile ')):
                with self.assertRaises(Hold):
                    self.render_maintenance(None,altered,source_metadata=meta,**options)
            if direction == 'forward':
                pair = dict(inputs,configuration_raw=wire(current))
                together = self.render_maintenance(pair,original,source_metadata=meta,**options)
                self.assertIn(('--metadata-sha256 '+expected).encode(),together.content)
                self.assertIn(b'--maintenance-enrollment ',together.content)
