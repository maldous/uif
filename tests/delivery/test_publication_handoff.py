import copy,hashlib,json,unittest
from uif import publication_handoff as h


class Tests(unittest.TestCase):
  def setUp(self):
    self.x={'schema':h.SCHEMA,'project':'Cloud','route':'cloud_worker_assets','operation_id':'graph-20261116-1230','source':{'kind':'generated_snapshot','identity':'a'*64,'tree':'b'*64},'artifact':{'sha256':'c'*64,'size_bytes':123},'destination_ref':'cloud.codex-production','publisher_ref':'cloud.current-original-publisher','evidence_refs':['review:exact','checks:original','rights:scope']}

  def project_handoff(self,project):
    x=copy.deepcopy(self.x);x['project']=project;x['route']='project_release'
    return x

  def expected_handoff_hash(self,value):
    canonical=json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    return hashlib.sha256(canonical).hexdigest()

  def test_plan_is_not_effect(self):self.assertFalse(h.normalize(self.x)['publication_executed'])
  def test_no_foo_publish(self):self.assertFalse(h.catalog()['foo_publish_supported'])
  def test_normalize_invalid_https_evidence(self):
    self.x['evidence_refs'][0]='https://example.com'
    with self.assertRaises(ValueError):h.normalize(self.x)
  def test_bind_receipt_invalid_url(self):
    r=self.receipt()
    r['native_receipt_ref']='https://example.com'
    with self.assertRaises(ValueError):h.bind_receipt(self.x,r)
  def test_normalize_nested_list_evidence(self):
    self.x['evidence_refs'][0]=['review:exact']
    with self.assertRaises(ValueError):h.normalize(self.x)
  def test_no_publish_action(self):
    with self.assertRaises(ValueError):h.main('publish',self.x)
  def test_normalize_rejects_unexpected_fields(self):
    self.x['unexpected_field'] = 'value'
    with self.assertRaises(ValueError):
      h.normalize(self.x)

  # The following placeholder is used for the token test and is not related to unexpected fields
  def test_token_field_invalid(self):
    self.x['token']='not-a-real-token'
    with self.assertRaises(ValueError):
      h.normalize(self.x)

    with self.assertRaises(ValueError):h.normalize(self.x)
  def test_project_route_mismatch(self):
    self.x['project']='ANQR'
    with self.assertRaises(ValueError):h.normalize(self.x)
  def test_short_source_pin(self):
    self.x['source']={'kind':'git','identity':'a'*7,'tree':'b'*40}
    with self.assertRaises(ValueError):h.normalize(self.x)
  def test_boolean_size(self):
    self.x['artifact']['size_bytes']=True
    with self.assertRaises(ValueError):h.normalize(self.x)
  def test_no_generic_release_success(self):
    self.x['project']='CIX';self.x['route']='project_release';r=self.receipt()
    with self.assertRaises(ValueError):h.bind_receipt(self.x,r)
  def test_project_circular_quay_spelling(self):
    x=self.project_handoff('CircularQuay')
    result=h.normalize(x)
    self.assertEqual(result['project'],'CircularQuay')
    self.assertEqual(result['handoff_sha256'],self.expected_handoff_hash(x))
  def test_project_circular_quay_space_spelling(self):
    x=self.project_handoff('Circular Quay')
    result=h.normalize(x)
    self.assertEqual(result['project'],'Circular Quay')
    self.assertEqual(result['handoff_sha256'],self.expected_handoff_hash(x))
  def test_generic_project_is_an_unsupported_release_plan(self):
    x=self.project_handoff('New Project')
    result=h.normalize(x)
    self.assertEqual(result['state'],'unsupported_release_route')
    self.assertEqual(result['project'],'New Project')
    self.assertFalse(result['publication_executed'])
    self.assertEqual(result['handoff_sha256'],self.expected_handoff_hash(x))
    with self.assertRaises(ValueError):h.bind_receipt(x,self.receipt_for(x,'succeeded'))
  def test_project_array_refusal(self):
    x=self.project_handoff(['Cloud'])
    with self.assertRaises(ValueError):h.normalize(x)
  def test_project_object_refusal(self):
    x=self.project_handoff({'name':'Cloud'})
    with self.assertRaises(ValueError):h.normalize(x)
  def test_project_name_refusal(self):
    for project in ('', ' New Project', 'New Project ', 'New/Project', 'https://example.test'):
      with self.subTest(project=project):
        with self.assertRaises(ValueError):h.normalize(self.project_handoff(project))
  def test_route_array_refusal(self):
    x=self.project_handoff('Cloud');x['route']=['project_release']
    with self.assertRaises(ValueError):h.normalize(x)
  def test_route_object_refusal(self):
    x=self.project_handoff('Cloud');x['route']={'name':'project_release'}
    with self.assertRaises(ValueError):h.normalize(x)
  def test_circular_quay_cloud_only_routes_refused(self):
    for project in ('CircularQuay','Circular Quay'):
      for route in ('cloud_worker_assets','cloud_site_source'):
        with self.subTest(project=project,route=route):
          x=self.project_handoff(project);x['route']=route
          with self.assertRaises(ValueError):h.normalize(x)
  def test_normalize_unqualified_release_exposes_capability(self):
    x={'schema':h.SCHEMA,'project':'CIX','route':'project_release','operation_id':'graph-20261116-1230','source':{'kind':'generated_snapshot','identity':'a'*64,'tree':'b'*64},'artifact':{'sha256':'c'*64,'size_bytes':123},'destination_ref':'cloud.codex-production','publisher_ref':'cloud.current-original-publisher','evidence_refs':['review:exact','checks:original','rights:scope']}
    result=h.normalize(x)
    self.assertEqual(result['state'],'unsupported_release_route')
    self.assertIn('project',result)
    self.assertEqual(result['project'],x['project'])
    self.assertIn('publisher_ref',result)
    self.assertEqual(result['publisher_ref'],x['publisher_ref'])
    self.assertEqual(result['capability'],h.ROUTES['project_release']['capability'])

  def receipt(self):return {'handoff_sha256':h.normalize(self.x)['handoff_sha256'],'operation_id':self.x['operation_id'],'destination_ref':self.x['destination_ref'],'artifact_sha256':'c'*64,'native_receipt_ref':'native:original-operation','readback_ref':'live:matching-version','outcome':'succeeded'}

  def receipt_for(self,x,outcome):
    return {'handoff_sha256':h.normalize(x)['handoff_sha256'],'operation_id':x['operation_id'],'destination_ref':x['destination_ref'],'artifact_sha256':x['artifact']['sha256'],'native_receipt_ref':'native:original-operation','readback_ref':'live:matching-version','outcome':outcome}

  def test_receipt_binding_not_attestation(self):self.assertFalse(h.bind_receipt(self.x,self.receipt())['independently_verified'])
  def test_changed_destination_refusal(self):
    r=self.receipt();r['destination_ref']='cloud.other'
    with self.assertRaises(ValueError):h.bind_receipt(self.x,r)
  def test_changed_operation_id_refusal(self):
    r=self.receipt();r['operation_id']='graph-20261116-1231'
    with self.assertRaises(ValueError):h.bind_receipt(self.x,r)
  def test_changed_artifact_digest_refusal(self):
    r=self.receipt();r['artifact_sha256']='d'*64
    with self.assertRaises(ValueError):h.bind_receipt(self.x,r)
  def test_changed_original_handoff_digest_refusal(self):
    r=self.receipt();r['handoff_sha256']='0'+r['handoff_sha256'][1:]
    with self.assertRaises(ValueError):h.bind_receipt(self.x,r)
  def test_failed_and_unknown_outcomes_are_not_verified(self):
    for outcome in ('failed','unknown'):
      with self.subTest(route='cloud_worker_assets',outcome=outcome):
        result=h.bind_receipt(self.x,self.receipt_for(self.x,outcome))
        self.assertEqual(result['state'],'reported_'+outcome)
        self.assertFalse(result['independently_verified'])
  def test_project_release_failed_and_unknown_outcomes_are_not_verified(self):
    x=self.project_handoff('CIX')
    for outcome in ('failed','unknown'):
      with self.subTest(outcome=outcome):
        result=h.bind_receipt(x,self.receipt_for(x,outcome))
        self.assertEqual(result['state'],'reported_'+outcome)
        self.assertFalse(result['independently_verified'])
  def test_changed_publisher_invalidates_original_receipt_binding(self):
    receipt=self.receipt()
    changed=copy.deepcopy(self.x)
    changed['publisher_ref']='synthetic:other-authority'
    with self.assertRaises(ValueError):h.bind_receipt(changed,receipt)

  def test_changed_review_reference_invalidates_original_receipt_binding(self):
    receipt=self.receipt()
    changed=copy.deepcopy(self.x)
    changed['evidence_refs'][0]='review:different-candidate'
    with self.assertRaises(ValueError):h.bind_receipt(changed,receipt)

  def test_changed_reviewed_source_invalidates_original_receipt_binding(self):
    receipt=self.receipt()
    changed=copy.deepcopy(self.x)
    changed['source']['tree']='e'*64
    with self.assertRaises(ValueError):h.bind_receipt(changed,receipt)

  def test_immutable_copy(self):
    r=h.normalize(self.x);r['handoff']['artifact']['size_bytes']=2;self.assertEqual(self.x['artifact']['size_bytes'],123)


if __name__=='__main__':unittest.main()
