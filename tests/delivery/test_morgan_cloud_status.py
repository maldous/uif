import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

MODULE = runpy.run_path(str(Path(__file__).resolve().parents[2] /
                             "tools/delivery/morgan_cloud_status.py"))
TOOL = MODULE["observe"]
API = TOOL.__globals__
FIXTURE = {key: "synthetic-placeholder-" + str(index) for index, key in enumerate(API["SECRET_KEYS"])}


class MorganCloudStatusTest(unittest.TestCase):
    def setUp(self):
        self.env = self.enterContext(patch.dict(API["os"].environ, FIXTURE, clear=True))
        http = API["request"]
        self.enterContext(patch.object(http, "getproxies", return_value={"https": "http://proxy.invalid:8080"}))
        self.bypass = self.enterContext(patch.object(http, "proxy_bypass", return_value=False))
        self.run_curl = self.enterContext(patch.object(API["subprocess"], "run"))

    def set_response(self, body, status=b"200", content_type=b"application/json", tls=b"0"):
        self.run_curl.return_value.stdout = (
            body + API["RESPONSE_METADATA"] + b"\n".join((status, content_type, tls))
        )

    def test_projects_only_authenticated_morgan_binding_status(self):
        self.set_response(json.dumps(dict(role="morgan", stopped=True,
            coordinator_epoch=1, private_extra="not printed")).encode())
        self.assertEqual(dict(role="morgan", stopped=True, coordinator_epoch=1), TOOL())
        args = self.run_curl.call_args.args[0]
        kwargs = self.run_curl.call_args.kwargs
        self.assertEqual(["curl", "-q"], args[:2])
        self.assertEqual(API["URL"], args[-1])
        self.assertEqual("http://proxy.invalid:8080", args[args.index("--proxy") + 1])
        self.assertEqual("=https", args[args.index("--proto") + 1])
        self.assertEqual("0", args[args.index("--max-redirs") + 1])
        self.assertEqual(str(API["MAX_RESPONSE"]), args[args.index("--max-filesize") + 1])
        for option in ("--location", "--location-trusted", "--insecure", "--proxy-insecure",
                       "--data", "--request", "--user-agent", "--trace", "--verbose"):
            self.assertNotIn(option, args)
        self.assertIn("@-", args)
        client_id, client_secret = FIXTURE.values()
        self.assertEqual(
            f"CF-Access-Client-Id: {client_id}\nCF-Access-Client-Secret: {client_secret}\n".encode(),
            kwargs["input"],
        )
        for key, value in FIXTURE.items():
            self.assertNotIn(key, kwargs["env"])
            self.assertFalse(any(value in arg for arg in args))
        self.assertTrue(kwargs["check"])
        self.assertEqual(API["subprocess"].DEVNULL, kwargs["stderr"])
        self.assertEqual(API["TIMEOUT"] + 1, kwargs["timeout"])

    def test_optional_identity_pair_reuses_exact_morgan_transport(self):
        from uif.effect_authority import AuthorityIdentity
        from uif.service_identity_readback import IdentityReadbackExpectation, IdentityReadbackUnavailable

        p = AuthorityIdentity("realm", "a"*64, "b"*64, "morgan-session")
        expected = IdentityReadbackExpectation("morgan", p, 1, "c"*64, True)
        status = dict(role="morgan", stopped=True, coordinator_epoch=1,
                      authority_id=p.authority_id, session_id=p.session_id,
                      deployment_sha256=p.deployment_sha256, policy_sha256=p.policy_sha256,
                      installation_sha256="c"*64, commissioned_sha256="c"*64)
        self.set_response(json.dumps(status).encode())
        finish = MODULE["begin_identity_readback"](expected)
        self.assertEqual(self.run_curl.call_count, 1)
        self.assertEqual(finish(), dict(role="morgan", stopped=True, coordinator_epoch=1))
        self.assertEqual(self.run_curl.call_count, 2)
        self.assertTrue(all(c.args[0][-1] == API["URL"] for c in self.run_curl.call_args_list))
        self.set_response(json.dumps(dict(status, coordinator_epoch=2)).encode())
        with self.assertRaisesRegex(IdentityReadbackUnavailable, "same_runtime_role_identity_unverified"):
            finish()

    def test_unbound_credentials_or_bypassed_proxy_do_not_open_connection(self):
        del self.env[API["SECRET_KEYS"][0]]
        with self.assertRaisesRegex(RuntimeError, "bindings unavailable"):
            TOOL()
        self.env.update(FIXTURE)
        self.bypass.return_value = True
        with self.assertRaisesRegex(RuntimeError, "proxy required"):
            TOOL()
        self.run_curl.assert_not_called()

    def test_errors_are_redacted_and_native_role_or_ambiguous_state_fails(self):
        for raw in (b'{"role":"native","stopped":true,"coordinator_epoch":1}',
                    b'{"role":"morgan","stopped":true,"stopped":false,"coordinator_epoch":1}',
                    b'{"role":"morgan","stopped":true,"coordinator_epoch":true}'):
            self.set_response(raw)
            with self.assertRaises(RuntimeError):
                TOOL()
        for metadata in ({"status": b"302"}, {"status": b"403"},
                         {"content_type": b"text/html"}, {"tls": b"1"}):
            self.set_response(b"opaque fixture body should not appear", **metadata)
            with self.assertRaisesRegex(RuntimeError, "^Morgan Cloud authenticated status unavailable$"):
                TOOL()
        self.set_response(b"x" * (API["MAX_RESPONSE"] + 1))
        with self.assertRaisesRegex(RuntimeError, "response exceeded its bound"):
            TOOL()
        self.run_curl.side_effect = API["subprocess"].CalledProcessError(
            28, ["curl"], output=b"opaque fixture body should not appear"
        )
        with self.assertRaisesRegex(RuntimeError, "^Morgan Cloud authenticated status unavailable$"):
            TOOL()
