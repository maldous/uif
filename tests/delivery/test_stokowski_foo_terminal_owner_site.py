from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from uif import stokowski_foo_terminal_owner_site as M
from uif.handoff_store import Hold, wire


class TerminalOwnerSiteTest(TestCase):
    def test_journal_reader_does_not_create_or_follow_other_files(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        read = M.bind_foo_terminal_original_journal(directory)
        name = 'a'*64 + '.6'
        self.assertIsNone(read(name))
        self.assertEqual(list(directory.iterdir()), [])
        path = directory / name
        path.write_bytes(wire({'original':'existing'}))
        path.chmod(0o600)
        self.assertEqual(read(name), {'original':'existing'})
        with self.assertRaisesRegex(Hold, 'owner_original'):
            read('../unrelated')
        path.chmod(0o664)
        with self.assertRaisesRegex(Hold, 'receipt_custody'):
            read(name)

    def test_owner_uses_bound_linear_client_and_preserves_candidate_site(self):
        class EnrolledLinear:
            endpoint = 'https://api.linear.app/graphql'
            _graphql = Mock()

        real = EnrolledLinear()
        evidence = M.FooTerminalOwnerEvidence(Path('/private/journal'), 'project', 'team', real, Mock(), Mock())
        candidate = Mock(return_value={'evidence_ingress':Mock(), 'existing':object()})
        assembly = NS(uid=1000, peer_uids=(('workspace-read',983),), release_sha256='a'*64)
        with (patch('stokowski.linear.LinearClient', EnrolledLinear),
              patch.object(M, 'bind_foo_retired_owner_inputs') as reader,
              patch.object(M, 'bind_foo_retired_terminal_observer') as observe,
              patch('uif.stokowski_foo_normal_terminal_transport.bind_foo_native_retired_terminal_ingress') as ingress):
            selected = M.bind_foo_terminal_owner_site(evidence=evidence, publication=Mock(),
                                                     candidate_site=candidate)
            result = selected(assembly=assembly, stop=Mock(), composition=Mock())
            self.assertIs(reader.call_args.kwargs['query_owner'], real._graphql)
            self.assertIs(result['existing'], candidate.return_value['existing'])
            self.assertIs(result['evidence_ingress'], ingress.return_value)
            self.assertIs(ingress.call_args.kwargs['prior'], candidate.return_value['evidence_ingress'])
            self.assertIs(ingress.call_args.kwargs['observe'], observe.return_value)
            real.endpoint = 'https://example.invalid/graphql'
            with self.assertRaisesRegex(Hold, 'site_enrollment'):
                M.bind_foo_terminal_owner_site(evidence=evidence, publication=Mock(), candidate_site=candidate)
