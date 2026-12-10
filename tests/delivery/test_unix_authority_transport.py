"""Production authority clients over real private Unix HTTP sockets."""
from contextlib import contextmanager
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import socketserver
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from uif.effect_authority import AuthorityIdentity, Scope, SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.ordinary_grant_caller import (
    FirstOrdinaryGrant, StandingFirstOrdinaryGrantCaller,
)
from uif.stokowski_cloudflare.remote_authority import (
    AccessTransport, UnixAuthorityTransport, _UnixAuthorityConnection,
)
from uif.stokowski_control_normal_delivery import NormalDeliveryGrant, NormalDeliveryGrantCaller


class UnixAuthorityTransportTest(unittest.TestCase):
    @contextmanager
    def server(self, raw=b'null', *, status=200, media='application/json', peer_uid=None):
        seen=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                body=self.rfile.read(int(self.headers['Content-Length']))
                seen.append((self.path,json.loads(body),dict(self.headers)))
                self.send_response(status)
                self.send_header('Content-Type',media)
                self.send_header('Content-Length',str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        with TemporaryDirectory() as temporary:
            endpoint=Path(temporary)/'authority.sock'
            with socketserver.UnixStreamServer(str(endpoint),Handler) as server:
                endpoint.chmod(0o600)
                server.timeout=0.3
                thread=Thread(target=server.handle_request,daemon=True)
                thread.start()
                transport=UnixAuthorityTransport(endpoint,peer_uid=os.getuid() if peer_uid is None else peer_uid,
                    directory_uid=os.getuid())
                try:yield transport,seen,Path(temporary)
                finally:
                    thread.join(2)
                    self.assertFalse(thread.is_alive(),'local fixture receiver did not terminate')

    def first(self):
        key=LinearKey(*(f'00000000-0000-4000-8000-{n:012d}' for n in (1,2,3)))
        return FirstOrdinaryGrant('grant-original',Scope('repository-uif',key),
            SourcePin('maldous/uif','develop','1'*40,'1'*40,'2'*40),
            'native-owner','author-original','3'*64,1800000000,'4'*64,8192)

    def caller(self,cls,transport,directory):
        return cls(transport,control_identity=AuthorityIdentity('realm','a'*64,'b'*64,'control-owner'),
            installation_sha256='c'*64,original_directory=directory)

    def test_standing_original_client_observes_null_without_changing_exact_original(self):
        original=self.first()
        with self.server() as (transport,seen,directory):
            caller=self.caller(StandingFirstOrdinaryGrantCaller,transport,directory)
            self.assertIsNone(caller._observe(original))
            self.assertEqual(len(seen),1)
            self.assertEqual(seen[0][:2],('/v1/ordinary/delivery/initial-original',{'original':original.body()}))
            self.assertNotIn('CF-Access-Client-Secret',seen[0][2])
            self.assertFalse((directory/'ordinary-grant.original').exists())

    def test_standing_original_client_verifies_retained_receipt_and_holds_reserved_original(self):
        original=self.first()
        receipt={'grant_sha256':digest(original.body()['grant'])}
        for result,reason in ((receipt,None),({'reserved':True},'outcome_unknown'),
                              ({'grant_sha256':'0'*64},'receipt_unverified')):
            with self.subTest(result=result),self.server(wire(result)) as (transport,seen,directory):
                caller=self.caller(StandingFirstOrdinaryGrantCaller,transport,directory)
                if reason:
                    with self.assertRaisesRegex(Hold,reason):caller._observe(original)
                else:self.assertEqual(caller._observe(original),receipt)
                self.assertEqual(seen[0][1],{'original':original.body()})

    def test_continuation_original_client_accepts_only_its_explicit_null_read_contract(self):
        first=self.first()
        original=NormalDeliveryGrant(first,'full-original',(('investigate',first.attempt_id),
            ('independent-review','review-original'),('publish','publish-original')),True,False)
        with self.server() as (transport,seen,directory):
            caller=self.caller(NormalDeliveryGrantCaller,transport,directory)
            self.assertIsNone(caller._observe(original))
            self.assertEqual(seen[0][:2],('/v1/ordinary/delivery/original',{
                'scope':asdict(first.scope),'source':asdict(first.source),
                'control_request_id':original.request_id,
                'original_grant_sha256':digest(first.body()['grant'])}))

    def test_all_existing_registered_hyphenated_client_routes_use_real_unix_http(self):
        routes=('/v1/claim/no-write','/v1/completion/assess-only/register',
            '/v1/completion/assess-only/attest','/v1/completion/author-only/register',
            '/v1/completion/author-only/attest','/v1/ordinary/delivery/initial-original')
        for route in routes:
            with self.subTest(route=route),self.server(wire({'observed':True})) as (transport,seen,_):
                self.assertEqual(transport.request(route,{'original':'unchanged'}),{'observed':True})
                self.assertEqual(seen[0][:2],(route,{'original':'unchanged'}))

    def test_other_routes_and_non_explicit_absence_still_require_object_responses(self):
        cases=(('/v1/ordinary/delivery/initial-original',False),
            ('/v1/ordinary/delivery/initial-original',1),
            ('/v1/ordinary/delivery/original',False),('/v1/ordinary/delivery/read',True),
            ('/v1/ordinary/delivery/current',True),('/v1/status',True))
        for path,allow_absent in cases:
            with self.subTest(path=path,allow_absent=allow_absent),self.server() as (transport,_,_):
                with self.assertRaisesRegex(Hold,'object_required'):
                    transport.request(path,{},allow_absent=allow_absent)

    def test_null_read_still_requires_success_json_media_and_valid_body(self):
        cases=((b'null',403,'application/json'),(b'null',404,'application/json'),
            (b'null',200,'text/html'),(b'',200,'application/json'),
            (b'nul',200,'application/json'),(b'[]',200,'application/json'))
        for raw,status,media in cases:
            with self.subTest(raw=raw,status=status,media=media),self.server(raw,status=status,media=media) as (transport,_,_):
                with self.assertRaises(Hold):
                    transport.request('/v1/ordinary/delivery/initial-original',{},allow_absent=True)

    def test_exact_unix_route_does_not_expand_https_or_foreign_hyphenated_paths(self):
        access=AccessTransport('https://authority.example.com','/private/never-read')
        with patch.object(access,'_auth_headers') as headers,patch.object(access,'_connection') as connection:
            with self.assertRaisesRegex(Hold,'authority_route'):
                access.request('/v1/ordinary/delivery/initial-original',{},allow_absent=True)
            headers.assert_not_called();connection.assert_not_called()
        class ForeignUnix(UnixAuthorityTransport):pass
        for cls,path in ((UnixAuthorityTransport,'/v1/ordinary/delivery/foreign-original'),
                         (ForeignUnix,'/v1/ordinary/delivery/initial-original')):
            transport=cls('/private/never-contacted.sock',peer_uid=os.getuid(),directory_uid=os.getuid())
            with patch.object(transport,'_connection') as connection:
                with self.assertRaisesRegex(Hold,'authority_route'):transport.request(path,{})
                connection.assert_not_called()

    def test_real_socket_custody_still_refuses_a_different_enrolled_uid(self):
        with self.server(peer_uid=os.getuid()+1) as (transport,seen,_):
            with self.assertRaisesRegex(Hold,'authority_unix_custody'):
                transport.request('/v1/ordinary/delivery/initial-original',{},allow_absent=True)
            self.assertEqual(seen,[])

    def test_real_connection_peer_credentials_still_refuse_a_different_uid(self):
        with self.server() as (transport,seen,_):
            connection=_UnixAuthorityConnection(transport._unix_path,os.getuid()+1,1)
            try:
                with self.assertRaisesRegex(Hold,'authority_unix_peer'):connection.connect()
            finally:connection.close()
            self.assertEqual(seen,[])


if __name__=='__main__':unittest.main()
