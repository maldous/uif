"""Synthetic approved-data fixtures; no protected records, Git or service effects."""
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha1, sha256
from pathlib import Path
import struct
import zlib
from unittest import TestCase
from unittest.mock import patch

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.ordinary_foo_native_host_binding import _record_name
from uif.stokowski_cloudflare.ordinary_standing_source import INITIAL_SCHEMA, MAINTENANCE_SCHEMA
from tests.delivery.test_render_foo_coupled_profiles import source_metadata_inputs
from tools.delivery.render_foo_source_maintenance import render_source_maintenance
from tools.delivery.render_foo_coupled_units import render_coupled_unit_override


def source_maintenance_inputs():
    """Fixture only: authorizer below represents a distinct fixed approved original."""
    base = source_metadata_inputs()
    owner = base['selected_owner']
    profile = dict(schema='uif.foo-normal-source-owner-profile/1',installation_sha256='1'*64,release_sha256='2'*64,
        source_unit='source.service',native_unit='native.service',native_gid=1000,socket='/run/source/socket',
        source_root='/source',approval_root='/source-approvals',publication_journal='/source-publication',
        refresh_journal='/source-refresh')
    metadata = dict(base['metadata'],owner_sha256=digest(owner),source_profile_sha256=digest(profile))
    old = SourcePin('maldous/uif','develop','a'*40,'a'*40,'b'*40)
    new = SourcePin('maldous/uif','develop','c'*40,'c'*40,'d'*40)
    selected = dict(schema=INITIAL_SCHEMA,project='UIF',source=asdict(old))
    first = dict(schema='uif.foo-approved-first-standing-source/1',installation_sha256='e'*64,
        release_sha256='f'*64,predecessor_sha256='0'*64,source=asdict(old),selection=dict(
            project='UIF',installation='e'*64,issue='fixture',scope='1'*64,source=digest(asdict(old)),
            writable='2'*64,stages='3'*64))
    # A transport-only synthetic Git blob pack. This is deliberately not claimed
    # to qualify a real commit/tree; that remains the custodian/Native boundary.
    raw = b'fixture'
    pack = b'PACK'+struct.pack('>II',2,1)+bytes([0x30+len(raw)])+zlib.compress(raw)
    pack += sha1(pack).digest()
    bundle = ('# v2 git bundle\n'+new.head+' refs/heads/develop\n\n').encode()+pack
    bundle_pin = sha256(bundle).hexdigest()
    candidate = dict(source=asdict(new),current_develop=new.base,bundle='/source/'+bundle_pin+'.bundle',
                     bundle_sha256=bundle_pin,project_root='/owner/checkout')
    approval = dict(schema='uif.foo-source-maintenance-approval/1',project='UIF',installation_sha256='1'*64,
        release_sha256='2'*64,operation='9'*64,predecessor_sha256=digest(selected),source=asdict(new),
        bundle_sha256=bundle_pin,valid_until=200,first_original_sha256=digest(first))
    paths = dict(configuration='/protected/owner.json',profile='/protected/source-profile.json',
        metadata='/protected/source-metadata.json',selected='/source/UIF.json',
        first_original='/source-publication/first-standing-source.original',
        candidate_record='/source/'+_record_name(new),bundle=candidate['bundle'],
        approval='/protected/maintenance/approval.json',verify_enrollment='/protected/maintenance/verify.json',
        apply_enrollment='/protected/maintenance/apply.json',maintenance_journal='/source-maintenance')
    return dict(approval=approval,approval_sha256=digest(approval),owner=owner,owner_sha256=digest(owner),
        profile=profile,profile_sha256=digest(profile),metadata=metadata,metadata_sha256=digest(metadata),
        selected=selected,selected_sha256=digest(selected),first_original=first,first_original_sha256=digest(first),
        candidate_record=candidate,candidate_record_sha256=digest(candidate),bundle=bundle,
        paths=paths,paths_sha256=digest(paths),now=100)


class SourceMaintenanceRendererTests(TestCase):
    def setUp(self):
        self.args = source_maintenance_inputs()
        self.approved_pin = self.args['approval_sha256']
        self.approved_paths = self.args['paths_sha256']
        self.approved_owner = self.args['owner_sha256']
        self.requests = []

    def approved(self,request,approval):
        self.requests.append(deepcopy(request))
        return (request['approval_sha256'] == self.approved_pin
                and request['paths_sha256'] == self.approved_paths
                and request['owner_sha256'] == self.approved_owner
                and digest(approval) == self.approved_pin)

    def render(self,**overrides):
        return render_source_maintenance(**(dict(self.args,verify_approved_input=self.approved)|overrides))

    def repin(self):
        for key in ('approval','owner','profile','metadata','selected','first_original','candidate_record','paths'):
            self.args[key+'_sha256'] = digest(self.args[key])

    def test_exact_approved_original_and_distinct_verify_apply_envelopes(self):
        before = deepcopy(self.args)
        packet = self.render()
        self.assertEqual(packet['documents']['approval'],wire(self.args['approval']))
        self.assertEqual(packet['sha256']['approval'],self.approved_pin)
        verify,apply = (decode(packet['documents'][key]) for key in ('verify','apply'))
        self.assertEqual(verify['action'],'verify')
        self.assertEqual(apply,dict(verify,action='apply'))
        self.assertNotEqual(packet['sha256']['verify'],packet['sha256']['apply'])
        self.assertNotEqual(packet['paths']['verify'],packet['paths']['apply'])
        self.assertEqual(verify['release_sha256'],self.args['owner']['release_sha256'])
        self.assertNotEqual(verify['release_sha256'],self.args['owner']['physical_release_sha256'])
        self.assertEqual(self.args,before)
        self.assertEqual(len(self.requests),2)
        self.assertEqual(self.requests[0]['actions'],['verify','apply'])
        self.assertEqual(self.requests[0]['apply_enrollment_sha256'],packet['sha256']['apply'])

    def test_no_self_approval_even_if_caller_repins_a_new_original(self):
        with self.assertRaisesRegex(Hold,'approved_reader'):
            self.render(verify_approved_input=None)
        with self.assertRaisesRegex(Hold,'independent_approval'):
            self.render(verify_approved_input=lambda *args:False)
        self.args['approval']['operation'] = '8'*64
        self.repin()
        with self.assertRaisesRegex(Hold,'independent_approval'):
            self.render()

    def test_first_approval_is_lineage_not_a_maintenance_approval(self):
        self.args['approval'] = deepcopy(self.args['first_original'])
        self.repin()
        with self.assertRaisesRegex(Hold,'render_approval'):
            self.render()

    def test_expiry_predecessor_and_first_original_digest_rejected(self):
        for field,value in (('valid_until',100),('valid_until',True),('predecessor_sha256','0'*64),
                            ('first_original_sha256','0'*64)):
            self.args = source_maintenance_inputs()
            self.args['approval'][field] = value
            self.repin()
            with self.subTest(field=field),self.assertRaisesRegex(Hold,'render_approval'):
                self.render()

    def test_wrong_metadata_owner_or_profile_and_physical_grant_substitution_rejected(self):
        self.args['metadata']['owner_sha256'] = 'f'*64
        self.repin()
        with self.assertRaisesRegex(Hold,'render_metadata'):
            self.render()
        self.args = source_maintenance_inputs()
        self.args['approval']['release_sha256'] = self.args['owner']['physical_release_sha256']
        self.repin()
        with self.assertRaisesRegex(Hold,'render_approval'):
            self.render()

    def test_candidate_record_bundle_and_exact_protected_sites_cannot_be_substituted(self):
        self.args['candidate_record']['bundle'] = '/other/protected.bundle'
        self.repin()
        with self.assertRaisesRegex(Hold,'candidate_lineage'):
            self.render()
        self.args = source_maintenance_inputs()
        self.args['bundle'] += b'changed'
        with self.assertRaisesRegex(Hold,'bundle_pin'):
            self.render()
        self.args = source_maintenance_inputs()
        self.args['paths']['apply_enrollment'] = self.args['paths']['verify_enrollment']
        self.repin()
        with self.assertRaisesRegex(Hold,'sites'):
            self.render()

    def test_existing_enrollment_parsers_accept_both_generated_actions(self):
        from tools.delivery import run_foo_normal_source_owner as launcher
        from types import SimpleNamespace
        from uif.stokowski_cloudflare.ordinary_standing_source import SourceAuthority
        packet = self.render()
        config = SimpleNamespace(installation_sha256='1'*64,release_sha256='2'*64,
                                 native_workspace_endpoint=SimpleNamespace(uid=1000))
        for action in ('verify','apply'):
            row = decode(packet['documents'][action])
            with patch.object(launcher,'protected_record',return_value=row), \
                 patch('uif.stokowski_foo_source_maintenance.bind_source_maintenance',
                       return_value=(lambda:dict(status='verified_only'),lambda:dict(status='applied'))):
                port = launcher.bind_configured_maintenance(config=config,profile=self.args['profile'],
                    profile_sha256=self.args['profile_sha256'],enrollment_path=Path(packet['paths'][action]),
                    enrollment_sha256=packet['sha256'][action],verify_owner_configuration=lambda:True,
                    observe_native=lambda *args:None,project='UIF',authority=SourceAuthority('maldous/uif'),
                    release_events=Path(self.args['metadata']['event_root']))
                self.assertEqual(port()['status'],'verified_only' if action=='verify' else 'applied')

    def test_source_unit_renderer_accepts_exact_verify_packet(self):
        packet = self.render()
        command = ('/usr/bin/python3 /old/source.py --profile '+self.args['paths']['profile']+
            ' --profile-sha256 '+self.args['profile_sha256']+' --configuration '+self.args['paths']['configuration']+
            ' --configuration-sha256 '+self.args['owner_sha256'])
        show = ('LoadState=loaded\nNeedDaemonReload=no\nFragmentPath=/etc/systemd/system/source.service\n'
            'DropInPaths=\nExecStart={ path=/usr/bin/python3 ; argv[]='+command+' ; ignore_errors=no }\n').encode()
        rendered = render_coupled_unit_override(unit='source.service',direction='forward',predecessor_show=show,
            predecessor_show_sha256=sha256(show).hexdigest(),predecessor_dropins=(),measured_launcher='/old/source.py',
            replacement_launcher='/new/source.py',replacement_dropin='/etc/systemd/system/source.service.d/99.conf',
            source_maintenance=dict(enrollment_path=packet['paths']['verify'],enrollment_sha256=packet['sha256']['verify'],
                enrollment_raw=packet['documents']['verify'],profile_raw=wire(self.args['profile']),
                configuration_raw=wire(self.args['owner'])))
        self.assertIn(packet['sha256']['verify'].encode(),rendered.content)

    def test_pure_projection_never_reads_or_executes_and_callback_cannot_mutate_output(self):
        def authorizer(request,approval):
            accepted = self.approved(request,approval)
            approval['source']['tree'] = '0'*40
            request['actions'].clear()
            return accepted
        with patch('builtins.open',side_effect=AssertionError('no reads')), \
             patch('subprocess.check_output',side_effect=AssertionError('no Git or services')):
            packet = self.render(verify_approved_input=authorizer)
        self.assertEqual(decode(packet['documents']['approval']),self.args['approval'])

    def test_prior_maintenance_requires_its_exact_retained_intent(self):
        selected = dict(schema=MAINTENANCE_SCHEMA,project='UIF',source=self.args['selected']['source'],
            operation='a'*64,approval_sha256='b'*64,bundle_sha256='c'*64)
        self.args['selected'] = selected
        self.args['approval']['predecessor_sha256'] = digest(selected)
        self.repin()
        with self.assertRaisesRegex(Hold,'maintenance_lineage'):
            self.render()
        prior = dict(record=selected,previous_sha256=digest(dict(schema=INITIAL_SCHEMA,project='UIF',source=selected['source'])))
        retained = dict(path='/source-maintenance/'+selected['operation']+'.intent',record=prior,sha256=digest(prior))
        self.approved_pin = self.args['approval_sha256']
        self.assertEqual(self.render(prior_maintenance=retained)['sha256']['approval'],self.approved_pin)


    def test_v3_requires_actual_physical_digest_even_when_owner_and_metadata_repinned(self):
        self.args['owner']['physical_release_sha256'] = None
        self.args['metadata']['owner_sha256'] = digest(self.args['owner'])
        self.repin()
        with self.assertRaises(Hold):
            self.render()

    def test_partial_git_bundle_cannot_be_laundered_by_repinning_transport_inputs(self):
        raw = self.args['bundle'].replace(b'# v2 git bundle\n',
            ('# v2 git bundle\n-'+('a'*40)+' prerequisite\n').encode())
        pin = sha256(raw).hexdigest()
        path = '/source/'+pin+'.bundle'
        self.args['bundle'] = raw
        self.args['approval']['bundle_sha256'] = pin
        self.args['candidate_record'].update(bundle_sha256=pin,bundle=path)
        self.args['paths']['bundle'] = path
        self.repin()
        with self.assertRaisesRegex(Hold,'bundle_transport'):
            self.render()
