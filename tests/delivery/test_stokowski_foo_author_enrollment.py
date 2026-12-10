from dataclasses import replace
from hashlib import sha256
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.stokowski_dynamic_roster import ProviderEnrollment
from uif.stokowski_foo_author_enrollment import bind_pinned_foo_author_site, render_foo_author_enrollment
from uif.stokowski_foo_author_roster_site import FooAuthorSenderPorts
from uif.stokowski_foo_author_runtime import FooPreparedAuthorReservation


class AuthorEnrollmentTest(TestCase):
    def setUp(self):
        self.sender = {"provider": "codex", "client": "codex", "role": "author",
                       "client_build_sha256": "1" * 64, "account_sha256": "2" * 64,
                       "credential_epoch_sha256": "3" * 64}
        self.scope = {"workspace_id": "workspace", "project_id": "project",
                      "repository": "maldous/uif"}
        self.record = {"schema": "uif.foo-native-author-enrollment/1",
                       "installation_sha256": "4" * 64, "release_sha256": "5" * 64,
                       "scope": self.scope, "senders": [self.sender]}
        enrolled = ProviderEnrollment(**({k: v for k, v in self.sender.items() if k != "role"}
                                         | self.scope | {"roles": frozenset({"author"})}))
        self.port = FooAuthorSenderPorts(enrolled, Mock(), Mock())
        self.control, self.workspace = Mock(), Mock()

    def bind(self, **overrides):
        manifest = overrides.get("manifest", json.dumps(self.record).encode())
        args = {"manifest": manifest, "manifest_sha256": sha256(manifest).hexdigest(),
                "installation_sha256": "4" * 64, "release_sha256": "5" * 64,
                "read_control_decision": self.control, "observe_workspace": self.workspace,
                "senders": (self.port,)}
        return bind_pinned_foo_author_site(**(args | overrides))

    @patch("uif.stokowski_foo_author_enrollment.build_enrolled_foo_author_roster_ports")
    def test_genuine_exact_set_is_forwarded_only_on_startup(self, build):
        fn = self.bind()
        build.assert_not_called()
        self.assertIs(fn(composition=1, orchestration=2, publication=3), build.return_value)
        build.assert_called_once_with(composition=1, installation_sha256="4" * 64,
                                      release_sha256="5" * 64, read_control_decision=self.control,
                                      observe_workspace=self.workspace, senders=(self.port,))
        for callback in (self.control, self.workspace, self.port.prepare_release,
                         self.port.read_terminal_route):
            callback.assert_not_called()

    @patch("uif.stokowski_foo_author_enrollment.build_enrolled_foo_author_roster_ports")
    def test_only_selected_responses_owner_may_supply_quote_callback(self, build):
        quote = Mock()
        with self.assertRaisesRegex(ValueError, "selected Responses enrollment"):
            self.bind(prepared_author=FooPreparedAuthorReservation(self.port.enrollment, quote))
        self.sender.update(provider="openai-responses", client="responses")
        self.port = replace(self.port, enrollment=replace(
            self.port.enrollment, provider="openai-responses", client="responses",
        ))
        prepared = FooPreparedAuthorReservation(self.port.enrollment, quote)
        fn = self.bind(prepared_author=prepared)
        build.assert_not_called()
        fn(composition=1, orchestration=2, publication=3)
        self.assertIs(build.call_args.kwargs["prepared_author"], prepared)
        quote.assert_not_called()

    def test_refuses_changed_manifest_installation_or_release(self):
        for key in ("manifest_sha256", "installation_sha256", "release_sha256"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.bind(**{key: "f" * 64})

    def test_renderer_uses_only_actual_sender_identity_and_requires_separate_pin(self):
        raw = render_foo_author_enrollment(
            installation_sha256="4" * 64, release_sha256="5" * 64, senders=(self.port,))
        self.assertEqual(json.loads(raw), self.record)
        self.bind(manifest=raw)
        with self.assertRaises(ValueError):
            self.bind(manifest=raw, manifest_sha256="a" * 64)
        self.port.prepare_release.assert_not_called()
        self.port.read_terminal_route.assert_not_called()

    def test_renderer_never_combines_other_roles_or_scopes(self):
        for changed in ({"roles": frozenset({"assess"})}, {"project_id": "other"}):
            other = replace(self.port, enrollment=replace(self.port.enrollment, **changed))
            with self.assertRaises(ValueError):
                render_foo_author_enrollment(installation_sha256="4" * 64,
                    release_sha256="5" * 64, senders=(self.port, other))

    def test_refuses_foreign_port_and_missing_port(self):
        for fields in ({"account_sha256": "f" * 64}, {"credential_epoch_sha256": "e" * 64},
                       {"project_id": "different"}, {"roles": frozenset({"assess"})},
                       {"client_build_sha256": "0" * 64}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.bind(senders=(replace(self.port, enrollment=replace(
                    self.port.enrollment, **fields)),))
        with self.assertRaises(ValueError):
            self.bind(senders=())

    def test_duplicate_keys_and_sender_rows_fail_closed(self):
        content = json.dumps(self.record).encode()
        with self.assertRaises(ValueError):
            self.bind(manifest=b'{"schema":"untrusted",' + content[1:])
        self.record["senders"] *= 2
        with self.assertRaises(ValueError):
            self.bind(senders=(self.port, self.port))
