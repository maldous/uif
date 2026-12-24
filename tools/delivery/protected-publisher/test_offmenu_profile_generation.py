"""Synthetic generation-selection boundaries; no owner/effect writes."""
import copy, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import offmenu_profile_generation as g

class TestProfileGeneration(unittest.TestCase):
    def fixture(self,root):
        pin=g.OLD_CONFIG;newpin='b'*64;pinned={'route':{'owner_validation_root':str(root),'owner_profile_config_sha256':pin}};new=copy.deepcopy(pinned);new['route']['owner_profile_config_sha256']=newpin;item={'Description':'synthetic source contract'};staged={'issue_id':'5a11f7a6-a132-4b2e-8caa-7ae2892cb845','run_id':'run-0123456789abcdef','head':'c'*40};fresh={'synthetic':True};return pin,newpin,pinned,new,item,staged,fresh
    def test_first_original_only_then_retained_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pin,newpin,pinned,new,item,staged,fresh=self.fixture(root);(root/g.name()).touch();key='d'*64;oldplan=(root,{'operation_key':key},{'operation_key':key});newplan=copy.deepcopy(oldplan)
            with patch.object(g,'verify_generation',return_value=(new,{'script_hashes':{g.WRAPPER:'e'*16}},None,{'new_config_sha256':newpin})),patch.object(g,'_read',side_effect=FileNotFoundError),patch('offmenu_profile_enrollment.load_profile_enrollment',return_value=({},{})),patch('offmenu_enrollment.load_enrollment',return_value={'script_hashes':{g.WRAPPER:'e'*16}}),patch('offmenu_profile_selection_producer.prepare_reviewed_profile_reservation',side_effect=[oldplan,newplan]):
                self.assertEqual(g.resolve_generation(None,item,staged,pinned,fresh,allow_first=True),new)
            with patch.object(g,'verify_generation',return_value=(new,{},None,{'new_config_sha256':newpin})),patch.object(g,'_read',return_value=({'owner_config_sha256':newpin},b'index')):
                self.assertEqual(g.resolve_generation(None,item,staged,pinned,fresh),new)
            with patch.object(g,'verify_generation',side_effect=AssertionError('old selected should stay historical')),patch.object(g,'_read',return_value=({'owner_config_sha256':pin},b'index')):
                self.assertEqual(g.resolve_generation(None,item,staged,pinned,fresh,allow_first=True),pinned)
    def test_existing_run_or_prepared_never_rebound(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,newpin,pinned,new,item,staged,fresh=self.fixture(root);(root/g.name()).touch();key='d'*64;plan=(root,{'operation_key':key},{'operation_key':key})
            for n in ('offmenu-validation-'+key+'.json','offmenu-validation-'+key+'.receipt.json','offmenu-validation-'+key+'-status-0.json','offmenu-prepared-'+key+'.json'):
                f=root/n;f.touch()
                with patch.object(g,'verify_generation',return_value=(new,{'script_hashes':{g.WRAPPER:'e'*16}},None,{'new_config_sha256':newpin})),patch.object(g,'_read',side_effect=FileNotFoundError),patch('offmenu_profile_enrollment.load_profile_enrollment',return_value=({},{})),patch('offmenu_enrollment.load_enrollment',return_value={'script_hashes':{g.WRAPPER:'e'*16}}),patch('offmenu_profile_selection_producer.prepare_reviewed_profile_reservation',return_value=plan):
                    with self.assertRaises(ValueError):g.resolve_generation(None,item,staged,pinned,fresh,allow_first=True)
                f.unlink()
    def test_no_map_no_change_and_foreign_index_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,newpin,pinned,new,item,staged,fresh=self.fixture(root);self.assertEqual(g.resolve_generation(None,item,staged,pinned,fresh,allow_first=True),pinned);(root/g.name()).touch()
            with patch.object(g,'verify_generation',return_value=(new,{},None,{'new_config_sha256':newpin})),patch.object(g,'_read',return_value=({'owner_config_sha256':'f'*64},b'index')):
                with self.assertRaises(ValueError):g.resolve_generation(None,item,staged,pinned,fresh,allow_first=True)

    def test_review_history_exact_original_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,newpin,pinned,new,item,staged,fresh=self.fixture(root);staged['identifier']='UIF-9999';author={'Identifier':'UIF-9999','runID':staged['run_id'],'Status':'succeeded','repositoryRoute':{'route':copy.deepcopy(pinned['route'])}}
            with patch.object(g,'verify_generation',return_value=(new,{},None,{'new_config_sha256':newpin})):
                self.assertEqual(g.history_generation_pinned(new,staged,[author]),pinned)
                self.assertEqual(g.history_generation_pinned(pinned,staged,[author]),pinned)
                foreign=copy.deepcopy(author);foreign['repositoryRoute']['route']['owner_validation_root']='/foreign'
                with self.assertRaises(ValueError):g.history_generation_pinned(new,staged,[foreign])

    def test_exact_actual_profile_request_reviewer_history_across_transport_generation(self):
        from test_offmenu_profile_selection import ProfileSelection
        from offmenu_profile_selection import raw_json,raw_sha,build_profile_reservation,reserve_profile_selection,retained_profile_material,profile_review_receipt
        from offmenu_profile_owner import terminal_profile_readback,profile_validation_receipt,status_uuid
        from offmenu_validation_profiles import fingerprint
        from offmenu_validation import _record,sha
        import test_offmenu_profile_owner as wire
        import json
        fixture=ProfileSelection();self.addCleanup(fixture.doCleanups)
        root,s,p,en,a,req,kw,cfg=fixture.make();oldpin=en['owner_profile_config_sha256'];nextcfg=copy.deepcopy(cfg);nextcfg.update(helper_source_sha256='a'*64,wrapper_source_sha256='b'*64,script_hashes={g.HELPER:'a'*16,g.WRAPPER:'b'*16,g.INNER:cfg['script_hashes'][g.INNER]});nextpin=raw_sha(raw_json(nextcfg));_record(root/('offmenu-profile-config-'+nextpin+'.json'),nextcfg);effective=copy.deepcopy(p);effective['route']['owner_profile_config_sha256']=nextpin;newen=dict(en,owner_profile_config_sha256=nextpin,script_hashes=nextcfg['script_hashes'])
        oldplan=build_profile_reservation(s,p,a,en,owner_selected_profile='python-affected',**kw);newplan=build_profile_reservation(s,effective,a,newen,owner_selected_profile='python-affected',**kw)
        self.assertEqual(raw_json(oldplan[2]),raw_json(newplan[2]));self.assertEqual(oldplan[1]['owner_config_sha256'],oldpin);self.assertEqual(newplan[1]['owner_config_sha256'],nextpin)
        _,idx,request=reserve_profile_selection(s,effective,a,newen,owner_selected_profile='python-affected',**kw);key=request['operation_key'];self.assertEqual(p['route']['owner_profile_config_sha256'],oldpin)
        outer,middle,inner,readback=wire.observations(request,'status',status_uuid(key,0));terminal=terminal_profile_readback(request,outer,middle,inner);actors=['native:'+s['run_id']+':author-session'];receipt=profile_validation_receipt(request,terminal,readback,policy_sha256=cfg['policy_sha256'],capacity_policy_sha256=cfg['capacity_policy_sha256'],implementation_actors=actors);_record(root/('offmenu-validation-'+key+'.json'),request);_record(root/('offmenu-validation-'+key+'.receipt.json'),receipt)
        material=retained_profile_material(s,effective,a,newen,**kw,outputs=readback['outputs']);claim=dict(stage='review:offmenu-reviewer',role_profile='offmenu-reviewer',run_id='run-'+'2'*16,session='reviewer-session',profile='public-gateway',backend='opencode',requested_model='pool/uif-tools',reviewed_validation_sha=material['visible']['validation_receipt_sha256'],reviewed_validation_input_sha=fingerprint(material['visible']));p['native_stages']={claim['stage']:claim};effective['native_stages']=copy.deepcopy(p['native_stages']);author=dict(Identifier=s['identifier'],runID=s['run_id'],Status='succeeded',publicationPending=s,agentSessionID=p['native_launch']['session'],nativeProviderProfile=p['native_launch']['profile'],repositoryRoute=copy.deepcopy(p));verdict=json.dumps(dict(verdict='approve',reasons=['synthetic exact independent review'],comments=[])).encode();review=dict(Identifier=s['identifier'],Kind='reviewer',Status='succeeded',reviewVerdict='approve',runID=claim['run_id'],nativeOriginalRunID=claim['run_id'],nativeProviderProfile=claim['profile'],profileName=claim['role_profile'],nativeClaimStage=claim['stage'],agentSessionID=claim['session'],branchName=s['branch'],reviewedHead=s['head'],reviewedTree=s['tree'],reviewedValidationSHA=claim['reviewed_validation_sha'],reviewedValidationInputSHA=claim['reviewed_validation_input_sha'],reviewedVerdictSHA=sha(verdict),repositoryRoute=copy.deepcopy(p))
        with patch.object(g,'OLD_CONFIG',oldpin),patch.object(g,'verify_generation',return_value=(effective,newen,{},{})):
            got=profile_review_receipt(s,effective,a,newen,[author,review],verdict,implementation_actors=actors,**kw,outputs=readback['outputs']);self.assertEqual(got['verdict'],'accept');self.assertEqual(got['validation_input_sha256'],fingerprint(material['visible']))
            bad=copy.deepcopy(review);bad['repositoryRoute']['route']['owner_profile_config_sha256']=nextpin
            with self.assertRaises(ValueError):profile_review_receipt(s,effective,a,newen,[author,bad],verdict,implementation_actors=actors,**kw,outputs=readback['outputs'])
