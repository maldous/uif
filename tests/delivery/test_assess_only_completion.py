from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.assess_only_completion import (
    RetainedAssessObservation, bind_control_assess_only, render,
)


class ControlAssessCompletionTest(TestCase):
    def setUp(self):
        self.identity = AuthorityIdentity('authority', 'd'*64, 'e'*64, 'control')
        self.installation = 'f'*64
        scope = {'repository_id':'1447590493','key':{'project_id':'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'}}
        fence = {'scope':scope, 'source':{'repository':'maldous/uif','branch':'develop'},
                 'owner_session':'native','coordinator_epoch':4}
        self.lease = {'expires_at':200,'fence':fence}
        self.intent = {'role':'assess','id':'int'}
        unsigned = {'fence':fence,'attempt_id':'attempt','claim_request_id':'claim','run':1,
                    'grant_sha256':'a'*64,'intent_sha256':digest(self.intent),
                    'result_sha256':sha256(b'retained result').hexdigest()}
        self.original = {'schema':'uif.assess-only-result/1',
                         'control_request':dict(unsigned,request_id=digest(
                            {'schema':'uif.assess-only-attestation/1',**unsigned})),
                         'intent':self.intent,'provider_receipt':dict(self.intent,session_id='provider'),
                         'result_text':'retained result'}
        self.raw = wire(self.original)
        self.observation = RetainedAssessObservation(self.raw,sha256(self.raw).hexdigest(),self.lease)
        self.packet = render(self.raw,self.observation.original_sha256,self.lease)
        self.calls = []
        self.retained = None
        self.drop = False
        self.reserved = False

    def request(self,p,data=None,**kwargs):
        self.calls.append(p)
        if p == '/v1/status':
            return {**asdict(self.identity),'role':'control','coordinator_epoch':4,'stopped':False,
                    'installation_sha256':self.installation,'commissioned_sha256':self.installation}
        if p == '/v1/completion/assess-only/register':
            self.assertEqual(self.packet,data)
            return {'attestation_sha256':data['attestation_sha256']}
        if p == '/v1/transition/original':
            self.assertTrue(kwargs['allow_absent'])
            return self.retained
        self.assertEqual(p,'/v1/completion/assess-only/attest')
        self.assertEqual(data,self.packet['attestation'])
        self.assertTrue(self.reserved)
        if self.drop:
            raise OSError('unknown after send')
        self.retained = {'completion':self.packet['completion']}
        return self.retained

    def mount(self):
        def reserve(*args):
            old,self.reserved = self.reserved,True
            return SimpleNamespace(created=not old)
        for target,effect in (('os.getuid',lambda:983),('os.geteuid',lambda:983),
                                    ('_retain_handoff_original',reserve)):
            mock = patch('uif.stokowski_cloudflare.assess_only_completion.'+target,side_effect=effect)
            mock.start();self.addCleanup(mock.stop)
        return bind_control_assess_only(root=Path('/protected/root'),transport=SimpleNamespace(request=self.request),
                        identity=self.identity,installation_sha256=self.installation,clock=lambda:100,
                        observe_native=lambda attempt,claim:self.observation)

    def test_observe_after_exact_send_no_repeat(self):
        process = self.mount()
        self.assertEqual(process('attempt','claim'),{'completion':self.packet['completion']})
        self.assertEqual(process('attempt','claim'),self.retained)
        self.assertEqual(self.calls.count('/v1/completion/assess-only/attest'),1)

    def test_unknown_never_resends(self):
        process = self.mount()
        self.drop = True
        with self.assertRaises(OSError):
            process('attempt','claim')
        self.assertIsNone(process('attempt','claim'))
        self.assertEqual(self.calls.count('/v1/completion/assess-only/attest'),1)

    def test_expired_or_changed_observation_refused(self):
        process = self.mount()
        self.observation = replace(self.observation,lease=dict(self.lease,expires_at=99))
        with self.assertRaises(Hold):
            process('attempt','claim')
        self.assertEqual(self.calls,[])

    def test_other_attempt_cannot_register(self):
        process = self.mount()
        with self.assertRaises(Hold):
            process('wrong-attempt','claim')
        self.assertEqual(self.calls,[])

    def test_refused_pin_does_not_reserve_or_attest(self):
        def reject(_, __, **kwargs):
            return None
        request = self.request
        self.request = lambda path, *a, **k: (reject(path,*a,**k)
            if path.endswith('/register') else request(path,*a,**k))
        process = self.mount()
        with self.assertRaises(Hold):
            process('attempt','claim')
        self.assertFalse(self.reserved)
        self.assertNotIn('/v1/completion/assess-only/attest',self.calls)
