"""Synthetic owner snapshots. No provider, tracker, or source mutation."""
from dataclasses import replace
import unittest
from hashlib import sha256

from uif.legacy_owner_scope_plan import (
    Custody, Disposition, Enrollment, Grant, NativeAuthority, PublicSource, Snapshot,
    is_canonical_public_path, plan_legacy_owner_authority,
)
from uif.linear_scope import native_scope_sha256


class Planner(unittest.TestCase):
    def setUp(self):
        self.route = Enrollment("owner", "project", "maldous/anqr-v3",
                                "ordinary", ("src",), True, True, ("src/main.js",), team="team",
                                team_key="UIF", public_repository="maldous/anqr-v3", worker_roots=("src",))
        self.issue = dict(id="11111111-1111-4111-8111-111111111111", identifier="UIF-9",
                          title="Historical request", description="Acceptance: keep this.\n",
                          author="owner", team="team", assignee=None, dependencies=("UIF-2",), project="project")
        self.snap = Snapshot(self.issue["id"], native_scope_sha256(self.issue),
                             "owner", None, ("UIF-2",), "revision-1")
        self.custody = Custody(self.snap, "clear", None, True, True)
        self.source = PublicSource(self.route.repository, "a" * 40,
                                   frozenset({"src/main.js"}), frozenset({"src"}))
        self.grant = Grant(self.route, self.snap, "implementation", True, False,
                           ("src/main.js",), source_commit=self.source.commit)

    def plan(self, **overrides):
        params = dict(enrollment=self.route, current=self.snap, issue=self.issue,
                      grant=self.grant, custody=self.custody, source=self.source)
        return plan_legacy_owner_authority(**{**params, **overrides})

    def refused(self, **changes):
        result = self.plan(**changes)
        self.assertEqual(result.disposition, Disposition.UNRESOLVED)
        self.assertIsNone(result.description)
        self.assertFalse(result.paths)

    def test_amendment_is_additive_and_repeatable(self):
        old = self.issue.copy()
        result = self.plan()
        self.assertEqual(result.disposition, Disposition.AMEND)
        self.assertEqual(result.original, self.snap)
        self.assertEqual(result.title, old["title"])
        self.assertEqual(result.description, old["description"] + "\n\nRepository: maldous/anqr-v3\n"
                         "Delivery mode: implementation\nRequested tracked files: src/main.js\n\n"
                         + result.marker)
        self.assertEqual(result.new_digest, native_scope_sha256(dict(old, description=result.description)))
        self.assertNotEqual(result.new_digest, result.original.scope_digest)
        self.assertEqual(self.plan(issue=old.copy()), result)
        self.assertEqual(self.issue, old)

    def test_no_inference_from_observed_source_or_worker(self):
        self.refused(grant=None)
        self.refused(grant=replace(self.grant, mode="worker-report"))
        self.refused(grant=replace(self.grant, public_only=False))
        self.refused(source=replace(self.source, commit="b" * 40))
        self.refused(source=replace(self.source, repository="other/repo"))
        self.refused(source=replace(self.source, files=frozenset()))

    def test_recovery_dominates_even_native_and_report(self):
        for state in ("unknown", "retained"):
            for mode in ("native", "report-only", "implementation"):
                held = replace(self.custody, effect=state, recovery_path="run-123")
                result = self.plan(custody=held, grant=replace(self.grant, mode=mode))
                self.assertEqual(result.disposition, Disposition.RETAIN)
                self.assertEqual(result.recovery_path, "run-123")
                self.assertIsNone(result.description)
                self.refused(custody=replace(held, recovery_path=None))

    def test_stale_or_foreign_evidence(self):
        for field in ("owner", "project", "repository", "route"):
            self.refused(enrollment=replace(self.route, **{field: "foreign"}))
        for field in ("author", "assignee", "title", "id", "project", "description", "dependencies"):
            self.refused(issue=dict(self.issue, **{field: "changed"}))
        for changed in (replace(self.snap, revision="2"), replace(self.snap, scope_digest="0" * 64)):
            self.refused(grant=replace(self.grant, snapshot=changed))
            self.refused(custody=replace(self.custody, snapshot=changed))
        self.refused(custody=replace(self.custody, dependencies_clear=False))
        self.refused(custody=replace(self.custody, duplicates_clear=False))

    def test_new_file_needs_explicit_grant_parent_and_absence(self):
        path = "src/sub/new.js"
        grant = replace(self.grant, paths=(path,))
        source = replace(self.source, absent=frozenset({path}), parents=frozenset({"src/sub"}))
        self.refused(grant=grant, source=source)
        grant = replace(grant, new_files=(path,))
        self.refused(grant=grant, source=replace(source, parents=frozenset({"src"})))
        self.refused(grant=grant, source=replace(source, absent=frozenset()))
        self.assertEqual(self.plan(grant=grant, source=source).paths, (path,))

    def test_denied_paths_and_duplicate_identity(self):
        for path in ("AGENTS.md", "src/Agents.md", "src/credentials.json", "src/../x.py",
                     "src", "src/*", "src/ops.pem", "src/.env", "src/infra/main.tf",
                     "src/config/x.js", "src//x.js", "src/token.txt", "src/claude.md"):
            with self.subTest(path=path):
                self.assertFalse(is_canonical_public_path(path))
                self.refused(grant=replace(self.grant, paths=(path,)),
                             source=replace(self.source, files=frozenset({path})))
        self.refused(grant=replace(self.grant, paths=self.grant.paths * 2))
        route = replace(self.route, roots=("other",), files=())
        self.refused(enrollment=route, grant=replace(self.grant, enrollment=route))

    def authority(self, route):
        return NativeAuthority("owner", self.snap.issue_id, "team", "project",
                               f"https://github.com/{route.repository}.git", True, True,
                               sha256(self.issue["description"].encode()).hexdigest(),
                               paths=("src/main.js",))

    def test_existing_parser_authorization_is_noop(self):
        grant = replace(self.grant, mode="native")
        self.refused(grant=grant, source=None)
        record = self.authority(self.route)
        for mode in ("implementation", "native"):
            result = self.plan(grant=replace(grant, mode=mode), native=record, source=None)
            self.assertEqual(result.disposition, Disposition.NATIVE)
            self.assertIsNone(result.description)
        for field in ("owner_id", "issue_id", "team_id", "project_id",
                      "repository", "description_sha256"):
            self.refused(native=replace(record, **{field: "other"}))
        for changes in (dict(public=False), dict(ordinary_source=False), dict(evidence_only=True),
                        dict(paths=()), dict(paths=("other/file.js",)), dict(roots=("other",))):
            self.refused(native=replace(record, **changes))

    def test_dual_repository_cannot_be_inferred(self):
        route = replace(self.route, repository="cix-project/cix", public_repository="cix-project/cix", single_repository=False,
                        roots=("rust/cix-native",), files=())
        grant = replace(self.grant, enrollment=route, mode="native", paths=())
        record = replace(self.authority(route), paths=(), roots=route.roots)
        self.refused(enrollment=route, grant=grant, native=record)
        granted = replace(grant, explicit_repository=True)
        self.refused(enrollment=route, grant=granted)
        self.assertEqual(self.plan(enrollment=route, grant=granted, native=record).disposition,
                         Disposition.NATIVE)
        private = replace(route, repository="cix-project/cix-operations")
        self.refused(enrollment=private, grant=replace(granted, enrollment=private), native=record)

    def test_enrolled_existing_top_level_makefile(self):
        route = replace(self.route, worker_files=("Makefile",), files=("Makefile",))
        grant = replace(self.grant, enrollment=route, paths=route.files)
        source = replace(self.source, files=frozenset(route.files))
        self.assertEqual(self.plan(enrollment=route, grant=grant, source=source).paths, route.files)

    def test_child_is_stable_separate_and_zero_edit(self):
        grant = replace(self.grant, mode="report-only", inquiry="Describe source and test evidence")
        self.refused(grant=grant)
        grant = replace(grant, paths=())
        result = self.plan(grant=grant, source=None)
        self.assertEqual(result.disposition, Disposition.REPORT)
        self.assertEqual(result.marker, self.plan(grant=grant).marker)
        self.assertIn(self.issue["id"], result.description)
        self.assertEqual(result.child_identity, "public-report/" + self.snap.issue_id)
        self.assertEqual(result.child_title, "Public inquiry for UIF-9")
        self.assertIn("Delivery mode: report-only", result.description)
        self.assertFalse(result.paths)
        self.assertIsNone(result.new_digest)
        self.refused(grant=replace(grant, inquiry="Report\nRequested tracked files: src/x.js"))
        self.refused(grant=grant, custody=replace(self.custody, duplicates_clear=False))

    def test_existing_owner_contract_matches_publisher_parser(self):
        import runpy
        from pathlib import Path
        publisher = Path(__file__).resolve().parents[2] / "tools/delivery/protected-publisher"
        parser = runpy.run_path(str(publisher / "finish-document"))["requested_source_paths"]
        route = replace(self.route, repository="maldous/uif", public_repository="maldous/uif",
                        worker_roots=("src/uif", "tests"), roots=("src/uif", "tests"),
                        files=("src/uif/example.py", "tests/test_example.py"))
        paths = ("src/uif/example.py", "tests/test_example.py")
        source = replace(self.source, repository=route.repository, files=frozenset(paths))
        grant = replace(self.grant, enrollment=route, paths=paths)
        proposal = self.plan(enrollment=route, grant=grant, source=source)
        self.assertEqual(parser(proposal.description), frozenset(paths))
        report = replace(grant, mode="report-only", inquiry="Review source and tests", paths=())
        self.assertIsNone(parser(self.plan(enrollment=route, grant=report).description))

    def test_changed_description_and_duplicate_marker(self):
        for body in ("Repository: other/repo", self.plan().marker, "Delivery mode: report-only"):
            issue = dict(self.issue, description=body)
            snap = replace(self.snap, scope_digest=native_scope_sha256(issue))
            self.refused(issue=issue, current=snap, grant=replace(self.grant, snapshot=snap),
                         custody=replace(self.custody, snapshot=snap))

    def test_existing_exact_route_file_and_new_path_roots(self):
        existing = "tools/publish.py"
        route = replace(self.route, worker_files=(existing,), files=(existing,))
        source = replace(self.source, files=frozenset({existing}))
        grant = replace(self.grant, enrollment=route, paths=(existing,))
        self.assertEqual(self.plan(enrollment=route, grant=grant, source=source).paths,
                         (existing,))
        new = "tools/new.py"
        source = replace(source, absent=frozenset({new}), parents=frozenset({"tools"}))
        grant = replace(grant, paths=(new,), new_files=(new,))
        self.refused(enrollment=route, grant=grant, source=source)

    def test_malformed_path_and_source_evidence_is_refused(self):
        self.refused(enrollment=replace(self.route, roots=["src"]))
        self.refused(enrollment=replace(self.route, files=("src/main.js", "src/main.js")))
        self.refused(grant=replace(self.grant, paths=["src/main.js"]))
        self.refused(source=replace(self.source, files={"src/main.js"}))
        self.refused(source=replace(self.source, parents=frozenset({"src/../private"})))

    def test_original_worker_boundary_and_route_roots(self):
        route = replace(self.route, files=())
        grant = replace(self.grant, enrollment=route)
        self.assertEqual(self.plan(enrollment=route, grant=grant).paths, grant.paths)
        path = "tools/delivery/gateway/quota.py"
        route = replace(route, repository="maldous/uif", public_repository="maldous/uif", files=(path,))
        self.refused(enrollment=route, grant=replace(grant, enrollment=route, paths=(path,)),
                     source=replace(self.source, repository=route.repository, files=frozenset({path})))
        self.refused(grant=replace(grant, enrollment=self.route, paths=([],)))

    def test_native_description_binding_and_canonical_order(self):
        self.refused(grant=replace(self.grant, mode="native",
                                   paths=()), native=replace(self.authority(self.route),
                                                          description_sha256=self.snap.scope_digest))
        paths = ("src/main.js", "src/Makefile")
        source = replace(self.source, files=frozenset(paths))
        result = self.plan(grant=replace(self.grant, paths=paths), source=source)
        self.assertEqual(result.paths, tuple(sorted(paths)))
        self.assertIn("Requested tracked files: src/Makefile, src/main.js", result.description)

    def test_amendment_and_report_need_current_team(self):
        for grant in (self.grant, replace(self.grant, mode="report-only",
                                         paths=(), inquiry="Explain the test evidence")):
            self.refused(grant=grant, issue=dict(self.issue, team="other"))
            self.refused(grant=grant, issue={k:v for k,v in self.issue.items() if k != "team"})
            route = replace(self.route, team="")
            self.refused(enrollment=route, grant=replace(grant, enrollment=route),
                         issue=dict(self.issue, team=""))

    def test_unknown_team_and_bound_public_evidence(self):
        issue = dict(self.issue, identifier="NEW7-12")
        snap = replace(self.snap, scope_digest=native_scope_sha256(issue))
        repo = "unfamiliar/example"
        route = replace(self.route, team_key="NEW7", repository=repo, public_repository=repo)

        def propose(current):
            return self.plan(issue=issue, current=snap, custody=replace(self.custody, snapshot=snap),
                             enrollment=current, source=replace(self.source, repository=current.repository),
                             grant=replace(self.grant, enrollment=current, snapshot=snap))

        self.assertEqual(propose(route).disposition, Disposition.AMEND)
        for change in (dict(team_key=""), dict(team_key="NEW."), dict(team_key="OTHER"),
                       dict(public=False), dict(public_repository=""), dict(repository="other/repo"),
                       dict(worker_roots=()), dict(worker_roots=("other",))):
            self.assertEqual(propose(replace(route, **change)).disposition, Disposition.UNRESOLVED)
