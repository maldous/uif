"""Assemble real route startup and cutover with only synthetic external reads."""

import json
import unittest
from contextlib import closing, redirect_stdout
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import StringIO
from itertools import chain, repeat
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from test_engine import DeliveryFixtures, git_id, uid
from test_github_app import PERMISSIONS
from test_project_protections import ProjectFixture
from test_routes import publisher
from test_standby import health_sample

from uif import service
from uif.engine import Hold, Journal, digest
from uif.publisher import GitHubPublisher, PublicationBlocked
from uif.worker import CapacityError


class RouteServiceTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        root = Path(self.enterContext(TemporaryDirectory()))
        self.config, self.state = root / "config", root / "state"
        self.config.mkdir(mode=0o700)
        self.native = DeliveryFixtures()
        self.now = self.native.now
        self.cutoff = (self.now - timedelta(minutes=2)).isoformat()
        self.binding = self.native.binding
        self.routes = [self.route(2)]
        self.settings = dict(
            hosted_public_scope=True,
            exclusive_custody=True,
            intake_enabled=True,
            startup_fence=True,
            deferred=[],
            inference_routes=[["mock/first:free", "approved"]],
            hold_labels=["hold delivery"],
            selectors={"project_id": self.binding["project_id"]},
            publisher=publisher(1),
            routes=self.routes,
        )
        self.source = {"commit": git_id(), "uif.pyz": "a" * 64}
        self.invocation = "b" * 32
        self.metadata = dict(
            app_id=87,
            installation_id=98,
            repository_id=1,
            slug="owner-bot",
            owner="synthetic-owner",
            repository=publisher(1)["repository"],
        )
        self.write("github-app.json", self.metadata)
        self.write("binding.json", self.binding)
        self.write("delivery.json", self.settings)
        self.enterContext(patch.multiple(service, ROOT=self.state, CONFIG=self.config))

    def route(self, number):
        return dict(
            project_id=uid(),
            project_name=f"Project {number}",
            creator_ids=self.binding["creator_ids"],
            admit_after=(self.now - timedelta(seconds=60)).isoformat(),
            publisher=publisher(number),
            paths=["docs/"],
            qualification=[["python3", "tests/check_source.py"]],
            check_inputs="c" * 64,
        )

    def write(self, filename, body):
        path = self.config / filename
        path.write_text(json.dumps(body))
        path.chmod(0o600)
        return path

    def bootstrap(self):
        with closing(
            Journal(
                self.state, self.settings | {"binding": self.binding}, bootstrap=True
            )
        ) as journal:
            journal.activate(
                dict(server_time=self.cutoff, cursor=self.cutoff, existing_ids=[])
            )
            (self.state / "owner.lock").chmod(0o600)
            return journal.generation

    def configured(self):
        settings, policy = service.configuration()
        service.enrollment(settings)
        return settings, policy, service.additional_routes(settings)

    def test_private_configuration_pins_both_trusted_check_producers(self):
        settings, policy, routes = self.configured()
        self.assertEqual(policy.repository_id, 1)
        self.assertEqual(
            [
                (check.context, check.app_id, check.workflow_id)
                for check in policy.checks
            ],
            [
                ("GitGuardian Security Checks", 55, None),
                ("engineering-qualification", 44, 116),
            ],
        )
        expected = self.binding | {
            "project_id": self.routes[0]["project_id"],
            "project_name": self.routes[0]["project_name"],
        }
        self.assertEqual(routes[0]["binding"], expected)
        self.assertFalse(routes[0]["service_release"])
        self.assertEqual(routes[0]["hold_labels"], settings["hold_labels"])
        for index in (0, 1):
            with self.subTest(check=index):
                wrong = deepcopy(self.settings)
                wrong["routes"][0]["publisher"]["checks"][index]["app_id"] += 100
                self.write("delivery.json", wrong)
                with self.assertRaises(Hold):
                    self.configured()
                wrong = deepcopy(self.settings)
                wrong["publisher"]["checks"][index]["context"] = "Lookalike check"
                self.write("delivery.json", wrong)
                with self.assertRaises(Hold):
                    service.configuration()
        path = self.write("delivery.json", self.settings)
        path.chmod(0o644)
        with self.assertRaises(Hold):
            service.configuration()

    def test_bound_project_workflows_are_supplemental_only(self):
        fixture = ProjectFixture()
        check_policy = self.routes[0]["publisher"]
        check_policy.update(
            checks=[asdict(check) for check in fixture.project_checks],
            project_rules_sha256=fixture.policy.project_rules_sha256,
        )
        # The primary engineering producer is the same Actions installation.
        self.settings["publisher"]["checks"][1]["app_id"] = 15368
        self.write("delivery.json", self.settings)
        _, core, routes = self.configured()
        self.mock_installation_key()
        (target,) = service.project_publishers(routes, self.metadata, b"synthetic")
        self.assertIsNone(core.project_rules_sha256)
        self.assertEqual(target.policy.repository_id, 2)
        self.assertEqual(target.policy.checks, fixture.project_checks)
        self.assertEqual(target.policy.project_rules_sha256, fixture.policy.project_rules_sha256)
        for bad in (check_policy, dict(check_policy, project_rules_sha256=None)):
            with self.subTest(primary=bad["project_rules_sha256"]):
                self.write("delivery.json", dict(self.settings, publisher=bad))
                with self.assertRaises(Hold):
                    service.configuration()

        for key in ("foreign-owner", "wrong-producer", "missing-digest", "wrong-role"):
            with self.subTest(case=key):
                wrong = deepcopy(self.settings)
                project = wrong["routes"][0]["publisher"]
                if key == "foreign-owner":
                    project["repository"] = "other-owner/project-2"
                elif key == "wrong-producer":
                    wrong["publisher"]["checks"][1]["app_id"] = 44
                elif key == "missing-digest":
                    del project["project_rules_sha256"]
                else:
                    project["checks"][0]["purpose"] = "security"
                self.write("delivery.json", wrong)
                with self.assertRaises((Hold, PublicationBlocked)):
                    self.configured()

    def test_shared_installation_mints_one_repository_per_project_publisher(self):
        self.routes.append(self.route(3))
        self.write("delivery.json", self.settings)
        _, _, routes = self.configured()
        self.mock_installation_key()
        targets = service.project_publishers(routes, self.metadata, b"synthetic")
        self.assertEqual(self.metadata["repository_id"], 1)
        self.assertIsNot(targets[0]._token, targets[1]._token)
        owner = {"login": "synthetic-owner"}
        registration = dict(
            id=87, slug="owner-bot", owner=owner, permissions=PERMISSIONS
        )
        grants = dict(repository_selection="selected", permissions=PERMISSIONS)
        installation = dict(
            id=98,
            app_id=87,
            app_slug="owner-bot",
            account=owner,
            suspended_at=None,
            **grants,
        )
        for number, target in enumerate(targets, start=2):
            with self.subTest(repository=number):
                app = target._token
                repository = dict(
                    id=number, full_name=target.policy.repository, owner=owner
                )
                bearer = f"synthetic_repository_{number}_token"
                expiration = (datetime.now(UTC) + timedelta(minutes=40)).isoformat()
                token = dict(
                    token=bearer,
                    expires_at=expiration,
                    repositories=[repository],
                    **grants,
                )
                request = Mock(
                    side_effect=[
                        registration,
                        installation,
                        token,
                        {"total_count": 1, "repositories": [repository]},
                    ]
                )
                with patch.multiple(
                    app, _jwt=Mock(return_value="synthetic.jwt"), _request=request
                ):
                    self.assertEqual(app(), bearer)
                self.assertEqual(
                    request.call_args_list[2].args[0],
                    "/app/installations/98/access_tokens",
                )
                self.assertEqual(
                    request.call_args_list[2].kwargs["payload"]["repository_ids"],
                    [number],
                )
        with self.assertRaises(PublicationBlocked):
            service.project_publishers(
                routes, self.metadata | {"owner": "wrong-account"}, b"synthetic"
            )

    def mock_installation_key(self):
        self.enterContext(
            patch(
                "uif.github_app.serialization.load_pem_private_key",
                return_value=Mock(spec=RSAPrivateKey, key_size=2048),
            )
        )
        self.enterContext(
            patch(
                "uif.github_app.GitHubApp._request",
                side_effect=AssertionError("unexpected transport"),
            )
        )
        self.enterContext(
            patch("uif.publisher.shutil.which", side_effect=lambda name: name)
        )

    def offline_service(self, *, mock_inference=True):
        self.mock_installation_key()
        self.stopped = self.enterContext(patch("uif.route_change._stopped"))
        self.tracker = Mock()
        self.tracker.server_time.return_value = self.now.isoformat()
        self.tracker.list_created.return_value = []
        self.credential = Mock(return_value="synthetic")
        self.enterContext(
            patch.multiple(
                service,
                release=Mock(return_value=self.source),
                credential=self.credential,
                exclusive=Mock(),
                linear_tracker=Mock(return_value=self.tracker),
                service_invocation=Mock(return_value=self.invocation),
                notify=Mock(),
            )
        )
        if mock_inference:
            self.enterContext(
                patch.object(
                    service,
                    "openrouter",
                    side_effect=AssertionError("unexpected inference"),
                )
            )
        self.enterContext(patch.object(service.os, "umask"))
        self.enterContext(patch.object(service.signal, "signal"))
        self.enterContext(patch.dict(service.os.environ, clear=True))
        self.enterContext(patch.object(GitHubPublisher, "_repository", autospec=True))
        self.rule_read = self.enterContext(
            patch.object(GitHubPublisher, "_rules", autospec=True)
        )
        self.input_read = self.enterContext(patch.object(service, "verify_route_inputs", autospec=True))
        self.enterContext(
            patch.object(
                GitHubPublisher, "_run", side_effect=AssertionError("unexpected CLI")
            )
        )

    def serve_once(self):
        stop = Event()
        start = self.now - timedelta(seconds=40)
        clock = Mock()
        clock.now.side_effect = chain([start], repeat(self.now))
        with (
            patch.object(service, "Event", return_value=stop),
            patch.object(service, "datetime", clock),
            patch.object(stop, "wait", side_effect=lambda _: stop.set()),
            patch("uif.ops_runtime.Listener") as listener,
            patch("uif.ops_adapters.ReadGrants"),
            patch("uif.portfolio.ScanObserver") as observer,
        ):
            observer.return_value.scanned.side_effect = stop.set
            service.run("serve")
        return listener.return_value, observer.return_value

    def window(self, generation, repositories, *, configuration=None):
        target = dict(
            repository=self.settings["publisher"]["repository"],
            branch="develop",
            revision=self.source["commit"],
            artifact=self.source["uif.pyz"],
            deployment="foo-" + sha256(self.invocation.encode()).hexdigest(),
        )
        readback = dict(
            target=target,
            first_witness_at=(self.now - timedelta(seconds=20)).isoformat(),
            second_witness_at=(self.now - timedelta(seconds=10)).isoformat(),
            health_at=self.now.isoformat(),
            signed_in_at=self.now.isoformat(),
        )
        self.write(
            "operations-window.json",
            dict(
                generation=generation,
                configuration=(
                    configuration or digest(self.settings | {"binding": self.binding})
                ),
                target=target,
                opens_at=self.now.isoformat(),
                expires_at=(self.now + timedelta(minutes=5)).isoformat(),
                readback=readback,
                issues=list(repositories),
                repositories=repositories,
            ),
        )
        self.write(
            "operations-destination.json",
            dict(target=target, observed_at=self.now.isoformat()),
        )
        health_sample(self.config, self.source["commit"], self.now)

    def test_fenced_serve_requires_current_configuration_and_enrolled_repositories(
        self,
    ):
        generation = self.bootstrap()
        candidates = [self.native.add_issue(number=n) for n in (1, 2)]
        self.native.issues[candidates[1]]["project_id"] = self.routes[0]["project_id"]
        self.offline_service()
        self.tracker.list_created.return_value = list(self.native.issues.values())
        repositories = dict(zip(candidates, (1, 2), strict=True))
        for pairs, configuration in (
            (dict(zip(candidates, (1, 99), strict=True)), None),
            (repositories, "0" * 64),
        ):
            with self.subTest(pairs=pairs, configuration=configuration):
                self.window(generation, pairs, configuration=configuration)
                listener, observer = self.serve_once()
                self.tracker.server_time.assert_not_called()
                self.tracker.list_created.assert_not_called()
                self.assertEqual(service.status(self.state)["activation"][4], 0)
                listener.start.assert_called_once()
                self.assertTrue(listener.start.call_args.kwargs["monitor_only"])
                self.assertEqual(listener.start.call_args.kwargs["target"], dict(
                    repository=self.settings["publisher"]["repository"], branch="develop",
                    revision=self.source["commit"], artifact=self.source["uif.pyz"],
                    deployment="foo-" + sha256(self.invocation.encode()).hexdigest(),
                ))
                observer.scanned.assert_not_called()

        self.window(generation, repositories)
        _, observer = self.serve_once()
        self.tracker.list_created.assert_called_once_with(
            self.binding, self.cutoff, self.now.isoformat()
        )
        observer.scanned.assert_called_once()
        self.assertEqual(service.status(self.state)["activation"][4], 1)
        with closing(
            Journal(self.state, self.settings | {"binding": self.binding})
        ) as journal:
            active = journal.active()
            self.assertEqual(
                {op["id"]: op["admission"]["repository_id"] for op in active},
                repositories,
            )
            self.assertTrue(all(not op["effects"] for op in active))

    def test_live_catalogue_preserves_generation_and_rejects_unrelated_changes(self):
        self.settings.update(startup_fence=False, ordinary_after=self.now.isoformat())
        generation = self.bootstrap()
        self.offline_service()
        self.write("delivery.previous.json", self.settings)
        live = dict(self.settings, inference_routes="live")
        self.write("delivery.json", dict(live, debug=True))
        with self.assertRaises(Hold):
            service.run("reconfigure")
        self.write("delivery.json", live)
        result = service.run("reconfigure")
        self.assertEqual(result, dict(generation=generation,
                                      configuration=digest(dict(live, binding=self.binding))))

        self.write("delivery.previous.json", live)
        fenced = dict(live, startup_fence=True)
        del fenced["ordinary_after"]
        self.write("delivery.json", fenced)
        service.run("reconfigure")
        self.write("delivery.previous.json", fenced)
        self.settings["ordinary_after"] = (self.now + timedelta(seconds=5)).isoformat()
        live = dict(self.settings, inference_routes="live")
        self.write("delivery.json", live)
        service.run("reconfigure")
        self.write("delivery.previous.json", live)
        other = dict(self.settings, inference_routes=[["mock/other:free", "different"]])
        self.write("delivery.json", other)
        with self.assertRaises(Hold):
            service.run("reconfigure")
        self.write("delivery.json", self.settings)
        restored = service.run("reconfigure")
        self.assertEqual(restored, dict(generation=generation,
                                        configuration=digest(dict(self.settings, binding=self.binding))))

    def test_disabling_fence_needs_fresh_native_boundary_and_admits_no_backfill(self):
        generation = self.bootstrap()
        self.offline_service()
        self.write("delivery.previous.json", self.settings)
        ordinary = self.settings | {"startup_fence": False}
        self.write("delivery.json", ordinary)
        with self.assertRaises(Hold):
            service.run("reconfigure")
        self.credential.assert_not_called()

        ordinary["ordinary_after"] = self.now.isoformat()
        self.write("delivery.json", ordinary)
        with self.assertRaises(Hold):
            service.run("reconfigure")
        self.tracker.server_time.assert_called_once_with(self.binding)
        self.assertEqual(
            service.status(self.state)["activation"],
            (generation, self.cutoff, self.cutoff, None, 0),
        )

        boundary = self.now + timedelta(seconds=1)
        ordinary["ordinary_after"] = boundary.isoformat()
        self.write("delivery.json", ordinary)
        window = self.write("operations-window.json", {})
        with self.assertRaises(Hold):
            service.run("reconfigure")
        window.unlink()
        self.tracker.server_time.assert_called_once_with(self.binding)
        result = service.run("reconfigure")
        config = ordinary | {"binding": self.binding}
        self.assertEqual(
            result, dict(generation=generation, configuration=digest(config))
        )
        self.assertEqual(service.status(self.state)["activation"][4], 0)
        self.assertEqual(self.tracker.server_time.call_count, 2)
        self.assertEqual(
            {
                call.args[0].policy.repository_id
                for call in self.rule_read.call_args_list
            },
            {1, 2},
        )

        self.tracker.server_time.return_value = (
            boundary + timedelta(seconds=1)
        ).isoformat()
        issues = [self.native.add_issue(number=index) for index in (1, 2, 3)]
        for issue, offset in zip(issues, (-1, 0, 1), strict=True):
            self.native.issues[issue].update(
                project_id=self.routes[0]["project_id"],
                created_at=(boundary + timedelta(seconds=offset)).isoformat(),
            )
        self.tracker.list_created.return_value = list(self.native.issues.values())
        self.serve_once()
        self.tracker.list_created.assert_called_once_with(
            self.binding,
            boundary.isoformat(),
            self.tracker.server_time.return_value,
        )
        with closing(Journal(self.state, config)) as journal:
            (operation,) = journal.active()
            self.assertEqual(operation["id"], issues[-1])
            self.assertNotIn("admission", operation)
            self.assertEqual(operation["effects"], {})

    def test_one_project_provider_change_cannot_replay_the_closed_period(self):
        del self.settings["routes"]
        self.bootstrap()
        self.offline_service()
        self.write("delivery.previous.json", self.settings)
        ordinary = self.settings | {"startup_fence": False}
        self.write("delivery.json", ordinary)
        with self.assertRaises(Hold):
            service.run("reconfigure")
        boundary = self.now + timedelta(seconds=2)
        ordinary["ordinary_after"] = boundary.isoformat()
        self.write("delivery.json", ordinary)
        service.run("reconfigure")
        self.tracker.server_time.return_value = (boundary + timedelta(seconds=1)).isoformat()
        earlier = self.native.add_issue()
        self.tracker.list_created.return_value = [self.native.issues[earlier]]
        self.serve_once()
        self.tracker.list_created.assert_called_once_with(
            self.binding, boundary.isoformat(), self.tracker.server_time.return_value,
        )
        self.assertEqual(service.status(self.state)["active"], [])

    def test_ordinary_admission_stops_if_a_window_appears_during_native_read(self):
        self.offline_service()
        self.settings.update(startup_fence=False,
                             ordinary_after=(self.now - timedelta(seconds=5)).isoformat())
        self.write("delivery.json", self.settings)
        generation = self.bootstrap()
        issue = self.native.add_issue()
        self.native.issues[issue].update(project_id=self.routes[0]["project_id"],
                                         created_at=self.now.isoformat())

        def late_window(*_):
            self.write("operations-window.json", {})
            return [self.native.issues[issue]]

        self.tracker.list_created.side_effect = late_window
        listener, observer = self.serve_once()
        self.tracker.list_created.assert_called_once()
        state = service.status(self.state)
        self.assertEqual(state["activation"], (generation, self.cutoff, self.cutoff, None, 0))
        self.assertEqual(state["active"], [])
        listener.start.assert_not_called()
        observer.scanned.assert_not_called()
        service.openrouter.assert_not_called()

        (self.config / "operations-window.json").unlink()
        self.tracker.list_created.side_effect = None
        self.tracker.list_created.return_value = [self.native.issues[issue]]
        self.serve_once()
        with closing(Journal(self.state, self.settings | {"binding": self.binding})) as journal:
            (original,) = journal.active()
            self.assertEqual(original["id"], issue)
            self.assertNotIn("admission", original)
            self.assertEqual(original["effects"], {})

    def test_project_input_drift_refuses_enrollment_before_journal_change(self):
        self.source["tree"] = git_id()
        generation = self.bootstrap()
        self.offline_service()
        extra = self.route(3)
        extra["admit_after"] = (self.now + timedelta(minutes=1)).isoformat()
        self.write("delivery.previous.json", self.settings)
        self.write("delivery.json", dict(self.settings, routes=self.routes + [extra]))
        self.input_read.side_effect = [git_id(), Hold("workflow moved")]
        with self.assertRaises(Hold):
            service.run("configure-routes")
        self.assertEqual(self.input_read.call_count, 2)
        self.tracker.server_time.assert_not_called()
        with closing(Journal(self.state, dict(self.settings, binding=self.binding))) as journal:
            self.assertEqual(journal.generation, generation)
            self.assertEqual(journal.db.execute("select count(*) from events").fetchone(), (0,))
        service.openrouter.assert_not_called()

    def test_route_change_rechecks_staged_files_after_remote_validation(self):
        self.source["tree"] = git_id()
        generation = self.bootstrap()
        self.offline_service()
        staged = self.settings | {"inference_routes": self.settings["inference_routes"] + [
            ["mock/other:free", "approved"]
        ]}
        inputs = {
            "delivery.json": staged,
            "delivery.previous.json": self.settings,
            "binding.json": self.binding,
            "github-app.json": self.metadata,
        }
        for filename, content in inputs.items():
            self.write(filename, content)
        for name in (*inputs, "route-startup.json"):
            with self.subTest(name=name):
                def replace_during_read(_):
                    drift = ({"app_id": float(self.metadata["app_id"])}
                             if name == "github-app.json" else {"changed": True})
                    self.write(name, inputs.get(name, {}) | drift)
                    return self.now.isoformat()

                self.tracker.server_time.side_effect = replace_during_read
                with self.assertRaises(Hold):
                    service.run("configure-routes")
                if name in inputs:
                    self.write(name, inputs[name])
                else:
                    (self.config / name).unlink()
                with closing(Journal(self.state, self.settings | {"binding": self.binding})) as journal:
                    self.assertEqual(journal.generation, generation)
                    self.assertEqual(journal.db.execute("select count(*) from events").fetchone(), (0,))
        self.tracker.server_time.side_effect = None
        self.assertEqual(service.run("configure-routes")["sequence"], 1)

    def test_ordinary_cutover_rechecks_stopped_and_no_window_under_the_original_lock(self):
        self.bootstrap()
        self.offline_service()
        self.write("delivery.previous.json", self.settings)
        self.write("delivery.json", self.settings | {
            "startup_fence": False, "ordinary_after": (self.now + timedelta(seconds=2)).isoformat(),
        })
        def late_window(binding):
            self.write("operations-window.json", {})
            return self.now.isoformat()
        self.tracker.server_time.side_effect = late_window
        with self.assertRaises(Hold):
            service.run("reconfigure")
        (self.config / "operations-window.json").unlink()
        self.tracker.server_time.side_effect = None
        self.stopped.side_effect = (None, Hold("service starting"))
        with self.assertRaises(Hold):
            service.run("reconfigure")
        with closing(Journal(self.state, self.settings | {"binding": self.binding})) as journal:
            self.assertEqual(journal.db.execute("select count(*) from events").fetchone(), (0,))

    def test_active_entrypoints_hold_when_approved_inference_pairs_are_missing_or_invalid(
        self,
    ):
        self.offline_service()
        ordinary = self.settings | {
            "startup_fence": False,
            "ordinary_after": (self.now - timedelta(seconds=1)).isoformat(),
        }
        del ordinary["inference_routes"]
        for command in ("probe", "check", "activate", "serve"):
            with self.subTest(command=command, approval="missing"):
                self.write("delivery.json", ordinary)
                with self.assertRaises(CapacityError if command == "probe" else Hold):
                    service.run(command)
            for invalid in (
                [],
                [["mock/paid", "approved"]],
                [["mock/first:free", "../other"]],
            ):
                with self.subTest(command=command, approval=invalid):
                    self.write(
                        "delivery.json", ordinary | {"inference_routes": invalid}
                    )
                    with self.assertRaises(CapacityError):
                        service.run(command)
        service.openrouter.assert_not_called()
        self.tracker.validate.assert_not_called()
        self.tracker.snapshot.assert_not_called()
        self.tracker.list_created.assert_not_called()
        self.rule_read.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_fenced_legacy_boot_observes_but_cannot_admit_a_fresh_window(self):
        del self.settings["inference_routes"]
        self.write("delivery.json", self.settings)
        generation = self.bootstrap()
        self.window(generation, {self.native.add_issue(): 1})
        self.offline_service()
        self.tracker.list_created.return_value = list(self.native.issues.values())

        listener, observer = self.serve_once()

        listener.start.assert_called_once()
        self.assertTrue(listener.start.call_args.kwargs["monitor_only"])
        self.tracker.validate_team.assert_called_once_with(self.binding)
        self.tracker.server_time.assert_not_called()
        self.tracker.list_created.assert_not_called()
        service.openrouter.assert_not_called()
        observer.scanned.assert_not_called()
        status = service.status(self.state)
        self.assertEqual(status["activation"][4], 0)
        self.assertEqual(status["active"], [])

    def test_probe_and_delivery_factory_pass_the_exact_owner_approved_pairs(self):
        self.offline_service(mock_inference=False)
        approved = [["mock/first:free", "approved"], ["mock/second:free", "other/zone"]]
        self.settings.update(
            startup_fence=False,
            inference_routes=approved,
            deferred=["fixture-deferred"],
            ordinary_after=(self.now - timedelta(seconds=1)).isoformat(),
        )
        self.write("delivery.json", self.settings)
        self.tracker.snapshot.return_value = self.native.snapshot()
        adapter = Mock(account="synthetic")
        record = Mock()

        def capture_factory(_journal, _publisher, factory, **_):
            return Mock(provider=factory(record))

        with (
            patch.object(service, "OpenRouter", return_value=adapter) as router,
            patch.object(service, "resources"),
            patch.object(
                GitHubPublisher, "base_tip", return_value=self.source["commit"]
            ),
            patch.object(service, "Build", side_effect=capture_factory) as build,
        ):
            self.assertEqual(
                service.run("probe"), {"provider": "verified public tool response"}
            )
            adapter.probe.assert_called_once_with()
            self.assertTrue(service.run("check")["verified_reads"])
            self.assertEqual(service.run("activate")["excluded"], 0)
            self.serve_once()
        self.assertEqual(router.call_count, 5)
        for call in router.call_args_list:
            self.assertEqual(call.kwargs["route_allowlist"], approved)
            self.assertEqual(call.kwargs["deferred"], self.settings["deferred"])
        self.assertEqual(build.call_count, 2)
        self.assertEqual(adapter.ask.call_count, 2)
        self.assertTrue(
            all(call.args[0] == "probe" for call in adapter.ask.call_args_list)
        )
