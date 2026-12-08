import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from foo_author_settlement_pins import ATTEST, AuthorSettlementPins, SCHEMA
from foo_assess_settlement_pins import _digest, _release, _wire


class PinTest(unittest.TestCase):
    def test_exact_native_evidence_and_role_separation(self):
        with tempfile.TemporaryDirectory() as root:
            fence = {'owner_session': 'native', 'lease_id': 'author-lease',
                'scope': {'repository_id':'1447590493', 'key': {
                    'issue_id':'d0d35a9f-14a9-44f2-b863-a3bb2009ecfc',
                    'project_id':'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'}},
                'source':{'repository':'maldous/uif','branch':'develop'}}
            lease = {'fence':fence, 'expires_at':101}
            original = {'fence':fence, 'attempt_id':'author-attempt', 'claim_request_id':'1'*64,
                        'original_sha256':'2'*64,'candidate_sha256':'3'*64,'grant_sha256':'4'*64}
            claim = {'project':'UIF','attempt_id':'author-attempt','lease':lease}
            req = dict(original, schema='uif.author-only-attestation/1',
                       receipt_sha256=_digest(dict(original,schema='uif.author-only-completion/1',
                                                   successor=None)))
            req['request_id'] = _digest(req)
            packet = {'schema':SCHEMA,'lease':lease,'attestation':req,'completion':{
                'receipt_sha256':req['receipt_sha256'],'accepted':True,'fence':fence}}
            evidence = {'claim':claim, **{k:original[k] for k in (
                'claim_request_id','grant_sha256','original_sha256','candidate_sha256')}}
            observe = Mock(return_value=dict(evidence, candidate_sha256='5'*64))
            pins = AuthorSettlementPins(Path(root), native_uid=1000, control_uid=983,
                                        native_session='native', control_session='control',
                                        realm='a'*64, read_retained_native=observe, clock=lambda:100)
            fstat = os.fstat
            def root_receipt(fd):
                row = fstat(fd)
                return SimpleNamespace(**{k:(0 if k=='st_uid' else getattr(row,k))
                                           for k in dir(row) if k.startswith('st_')})
            with patch.object(pins,'_open',side_effect=lambda: os.open(root,os.O_DIRECTORY)), \
                    patch('foo_assess_settlement_pins.os.fstat',side_effect=root_receipt):
                with self.assertRaises(ValueError):
                    pins.prepare(_wire(packet),uid=1000,session='native')
                with self.assertRaises(ValueError):
                    pins.prepare(_wire(packet),uid=983,session='control')
                observe.return_value = evidence
                prepared = pins.prepare(_wire(packet),uid=983,session='control')
                self.assertIsNone(pins.lookup(ATTEST,983,_wire(req),'control'))
                with self.assertRaises(ValueError):
                    pins.publish(prepared,observe_claim=lambda _: dict(claim,attempt_id='other'))
                self.assertEqual(pins.publish(prepared,observe_claim=lambda _:claim),
                                 {'attestation_sha256':_digest(req)})
                self.assertEqual(pins.lookup(ATTEST,983,_wire(req),'control'),packet)
                self.assertIsNone(pins.lookup(ATTEST,1000,_wire(req),'native'))
                self.assertEqual(pins.lookup('/v1/release',1000,_wire({
                    'request_id':_release(packet),'completion':packet['completion']}),'native'),packet)
                self.assertEqual(pins.lookup('/v1/completion/read',1000,
                                             _wire({'current':lease}),'native'),packet)
