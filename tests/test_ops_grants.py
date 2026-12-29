import json
from pathlib import Path
from datetime import UTC, datetime, timedelta
from tempfile import TemporaryDirectory
import unittest
from uif.ops_adapters import ReadGrants


class GrantTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.release = "a" * 40
        self.project = dict(repository="sample/product")
        self.target = dict(
            **self.project,
            revision=self.release,
            branch="develop",
            deployment="sample",
            artifact="b" * 64,
        )
        self.now = datetime.now(UTC)
        self.grants = ReadGrants(self.root, self.release, self.project)
        self.settings = dict(
            release=self.release,
            expires=(self.now + timedelta(hours=1)).isoformat(),
            acceptance=dict(target=self.target, required=["browser"], link_hosts=[]),
        )
        self.write("sources.json", self.settings)
        self.write(
            "operations-acceptance.json",
            [
                dict(
                    **self.target,
                    id="sample",
                    criterion="browser",
                    verdict="passed",
                    observed_at=self.now.isoformat(),
                )
            ],
        )

    def write(self, name, obj):
        path = self.root / name
        path.touch(mode=0o600)
        path.write_text(json.dumps(obj))

    def test_target_requires_fresh_independent_readback(self):
        def accepted():
            return self.grants.call("get_acceptance", {})["accepted"]

        self.assertFalse(accepted())
        for age, target, want in [
            (0, self.target, True),
            (120, self.target, False),
            (0, dict(self.target, deployment="new"), False),
        ]:
            self.write(
                "operations-destination.json",
                dict(
                    target=target,
                    observed_at=(self.now - timedelta(seconds=age)).isoformat(),
                ),
            )
            self.assertEqual(accepted(), want)

    def test_missing_repository_is_scoped(self):
        self.settings["git"] = dict(
            checkout=str(self.root), paths=["src/"], revisions=[self.release]
        )
        self.settings["github"] = dict(deployment_hosts=[])
        self.write("sources.json", self.settings)
        states = {
            r["name"]: r["state"]
            for r in self.grants.call("get_integrations", {})["items"]
        }
        self.assertEqual(states["git"], "unavailable")
        self.assertEqual(states["github"], "unverified")
        self.assertEqual(states["sentry"], "disabled")

    def test_stale_acceptance_does_not_block_other_sources(self):
        self.settings["acceptance"]["target"]["revision"] = "c" * 40
        self.write("sources.json", self.settings)
        self.assertEqual(self.grants.call("list_projects", {})["items"], [])
        states = {
            r["name"]: r["state"]
            for r in self.grants.call("get_integrations", {})["items"]
        }
        self.assertEqual(states["acceptance"], "unavailable")
        self.assertEqual(states["sentry"], "disabled")
