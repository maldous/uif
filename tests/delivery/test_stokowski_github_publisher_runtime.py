import asyncio
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from uif.stokowski_github_publish_port import CliCommand, GitHubCliPublisher
from uif import stokowski_github_publisher_runtime as runtime
from uif.stokowski_github_publisher_runtime import (
    GitHubPublisherExecutionBinding,
    RepositoryMetadataReceipt,
    UIFCheckRequirementsSource,
    bind_github_cli_executor,
    build_native_uif_github_publisher,
    build_uif_github_publisher,
    revision_bound_uif_requirements,
)
from uif.stokowski_native_git_publisher import (
    GitPublicationBinding,
    ProtectedGitPublicationRequest,
)


class GitHubPublisherRuntimeTests(unittest.IsolatedAsyncioTestCase):
    REVISION = "53851b2632bc8f39c69a0bd447d29fe2ee328d9d"
    PUBLISHER_IDENTITY = sha256(b"synthetic-maldous-publisher").hexdigest()

    async def asyncSetUp(self):
        native_lstat = os.lstat

        def root_lstat(path):
            info = native_lstat(path)
            return SimpleNamespace(
                st_mode=info.st_mode & ~0o022,
                st_uid=0,
                st_gid=0,
                st_nlink=info.st_nlink,
                st_size=info.st_size,
                st_dev=info.st_dev,
                st_ino=info.st_ino,
            )

        self.root_lstat = root_lstat
        self.lstat = patch.object(runtime, "_lstat", side_effect=root_lstat)
        self.lstat.start()
        self.addCleanup(self.lstat.stop)

    def _script(self, path: Path, behavior: str = "normal") -> None:
        program = (
            "#!/usr/bin/python3\n"
            "import json, os, sys, time\n"
            f"behavior = {behavior!r}\n"
            "if behavior == 'sleep':\n"
            "    time.sleep(30)\n"
            "elif behavior == 'overflow':\n"
            "    print('x' * 10000)\n"
            "elif sys.argv[1:] == ['rev-parse', 'HEAD']:\n"
            "    print(json.dumps({'argv0': sys.argv[0], "
            "'cwd': os.getcwd(), 'environment': dict(os.environ)}))\n"
        )
        path.write_text(program, encoding="ascii")
        path.chmod(0o500)

    def _fixture(self, behavior: str = "normal"):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        workspace_root = root / "workspaces"
        workspace = workspace_root / "UIF-1"
        workspace.mkdir(parents=True)
        git_directory = workspace / ".git"
        (git_directory / "hooks").mkdir(parents=True)
        (git_directory / "config").write_text(
            "[remote \"origin\"]\n"
            "\turl = https://github.com/maldous/uif.git\n",
            encoding="ascii",
        )
        home = root / "home"
        home.mkdir()
        executables = root / "installed"
        executables.mkdir()
        git = executables / "git"
        gh = executables / "gh"
        self._script(git, behavior)
        self._script(gh, behavior)
        publisher_config = executables / "publisher.gitconfig"
        publisher_config.write_text(
            "[credential \"https://github.com\"]\n"
            "\thelper = !gh auth git-credential\n",
            encoding="ascii",
        )
        publisher_config.chmod(0o400)
        binding = GitHubPublisherExecutionBinding(
            os.getuid(), workspace_root, home,
            "/usr/local/bin:/usr/bin",
            git, sha256(git.read_bytes()).hexdigest(),
            gh, sha256(gh.read_bytes()).hexdigest(),
            publisher_config, sha256(publisher_config.read_bytes()).hexdigest(),
            self.PUBLISHER_IDENTITY,
            2 * 1024 * 1024, 256 * 1024, 0.05,
        )
        return root, workspace, binding

    def _receipt(self, workspace: Path):
        metadata = runtime._repository_metadata(workspace)
        self.assertIsNotNone(metadata)
        return RepositoryMetadataReceipt(
            metadata.workspace,
            os.getuid(),
            self.PUBLISHER_IDENTITY,
            metadata.git_directory_device,
            metadata.git_directory_inode,
            metadata.config_device,
            metadata.config_inode,
            metadata.config_sha256,
            True,
            True,
            True,
        )

    async def _custody(self, workspace: Path):
        return self._receipt(workspace)

    def _source(self, *, checks=None, revision=None):
        value = {
            "schema": "uif.github-required-checks/1",
            "repository": "maldous/uif",
            "base": "develop",
            "revision": revision or self.REVISION,
            "checks": checks or [
                {"name": "offline-qualification", "app_slug": "github-actions"},
                {"name": "GitGuardian Security Checks", "app_slug": "gitguardian"},
            ],
        }
        document = json.dumps(
            value, sort_keys=True, separators=(",", ":"),
        ).encode()
        return UIFCheckRequirementsSource(document, sha256(document).hexdigest())

    def _request(self, workspace: Path, *, baseline=None):
        binding = GitPublicationBinding(
            "UIF-1", "issue-id", "independent-review", 3, "a" * 64,
            "b" * 40, "stokowski/uif-1-run-3", "maldous/uif", "develop",
            "git", "c" * 32, baseline or self.REVISION, "e" * 64,
        )

        async def current():
            return None

        return ProtectedGitPublicationRequest(
            workspace, binding, "f" * 32, "1" * 64, "absent", current,
        )

    async def test_exact_child_uses_only_minimal_environment_and_pinned_binary(self):
        _root, workspace, binding = self._fixture()
        executor = bind_github_cli_executor(binding, self._custody)

        result = await executor(CliCommand(
            ("git", "rev-parse", "HEAD"), workspace, 2,
        ))

        self.assertTrue(result.started)
        self.assertEqual(result.returncode, 0)
        observed = json.loads(result.stdout)
        self.assertEqual(observed["argv0"], str(binding.git_executable))
        self.assertEqual(observed["cwd"], str(workspace))
        self.assertEqual(observed["environment"], {
            "HOME": str(binding.home),
            "PATH": binding.executable_path,
            "LANG": "C.UTF-8",
            "GH_PROMPT_DISABLED": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(binding.publisher_git_config),
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "core.hooksPath",
            "GIT_CONFIG_VALUE_0": "/dev/null",
        })

    async def test_all_publisher_command_shapes_are_argv_only_and_unknown_is_refused(self):
        root, workspace, binding = self._fixture()
        executor = bind_github_cli_executor(binding, self._custody)
        repo = "maldous/uif"
        branch = "stokowski/uif-1-run-3"
        candidate = "b" * 40
        url = f"https://github.com/{repo}/pull/17"
        commands = (
            ("git", "branch", "--show-current"),
            ("git", "status", "--porcelain", "--untracked-files=all", "--", ".", ":!.stokowski"),
            ("git", "remote", "get-url", "--all", "origin"),
            ("git", "remote", "get-url", "--push", "--all", "origin"),
            ("git", "push", "origin", f"{candidate}:refs/heads/{branch}"),
            ("gh", "api", f"repos/{repo}/git/matching-refs/heads/{branch}"),
            ("gh", "api", f"repos/{repo}/commits/{candidate}/check-runs?filter=latest&per_page=100"),
            ("gh", "api", "--hostname", "github.com", "--method", "GET", f"repos/{repo}"),
            ("gh", "pr", "list", "--repo", repo, "--head", branch, "--state", "all", "--limit", "100", "--json", "number,url,state,headRefOid,headRefName,baseRefName,headRepository"),
            ("gh", "pr", "view", url, "--repo", repo, "--json", "number,url,state,isDraft,headRefOid,headRefName,baseRefName,headRepository,mergeable,mergeStateStatus,reviewDecision,autoMergeRequest"),
            ("gh", "pr", "create", "--repo", repo, "--head", branch, "--base", "develop", "--title", "UIF-1: native reviewed candidate", "--body", "Publishes reviewed candidate.\n\nNative operation: `c" + "c" * 31 + "`"),
            ("gh", "pr", "merge", url, "--repo", repo, "--merge", "--match-head-commit", candidate),
            ("gh", "pr", "merge", url, "--repo", repo, "--auto", "--merge", "--match-head-commit", candidate),
        )
        for argv in commands:
            with self.subTest(argv=argv):
                result = await executor(CliCommand(argv, workspace, 2))
                self.assertTrue(result.started)
                self.assertEqual(result.returncode, 0)

        marker = root / "unknown-started"
        refused = await executor(CliCommand(
            ("git", "-c", f"alias.x=!touch {marker}", "x"), workspace, 2,
        ))
        self.assertFalse(refused.started)
        self.assertIsNone(refused.returncode)
        self.assertFalse(marker.exists())

    async def test_executable_drift_is_proved_pre_start(self):
        _root, workspace, binding = self._fixture()
        executor = bind_github_cli_executor(binding, self._custody)
        binding.git_executable.chmod(0o700)
        binding.git_executable.write_text("#!/bin/sh\nexit 0\n", encoding="ascii")
        binding.git_executable.chmod(0o500)

        result = await executor(CliCommand(
            ("git", "rev-parse", "HEAD"), workspace, 2,
        ))

        self.assertFalse(result.started)
        self.assertIsNone(result.returncode)

        with self.assertRaisesRegex(ValueError, "execution binding"):
            bind_github_cli_executor(
                replace(binding, executable_path=None), self._custody,
            )

    def test_publisher_executable_search_path_cannot_use_a_symbolic_alias(self):
        root, _workspace, binding = self._fixture()
        alias = root / "alias"
        alias.symlink_to("/usr/bin", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "execution binding"):
            bind_github_cli_executor(replace(binding, executable_path=str(alias)), self._custody)

    async def test_publisher_files_require_a_root_owned_non_author_tree(self):
        _root, _workspace, binding = self._fixture()
        with patch.object(runtime, "_lstat", side_effect=os.lstat):
            with self.assertRaisesRegex(ValueError, "execution binding"):
                bind_github_cli_executor(binding, self._custody)

        binding.publisher_git_config.chmod(0o600)
        binding.publisher_git_config.write_text("[changed]\n", encoding="ascii")
        binding.publisher_git_config.chmod(0o400)
        with self.assertRaisesRegex(ValueError, "execution binding"):
            bind_github_cli_executor(binding, self._custody)

    async def test_repository_metadata_custody_is_fresh_before_each_child(self):
        _root, workspace, binding = self._fixture()
        original = self._receipt(workspace)

        async def stale(_workspace):
            config = workspace / ".git" / "config"
            config.write_text("[changed]\n", encoding="ascii")
            return original

        result = await bind_github_cli_executor(binding, stale)(CliCommand(
            ("git", "rev-parse", "HEAD"), workspace, 2,
        ))
        self.assertFalse(result.started)
        self.assertIsNone(result.returncode)

        async def unconstrained(_workspace):
            return replace(
                self._receipt(workspace), exclusive_publisher=False,
            )

        result = await bind_github_cli_executor(
            binding, unconstrained,
        )(CliCommand(("git", "rev-parse", "HEAD"), workspace, 2))
        self.assertFalse(result.started)

    async def test_core_writable_metadata_uses_explicit_exclusive_custody_not_root_owner(self):
        _root, workspace, binding = self._fixture()

        def ordinary_core_owner(path):
            info = self.root_lstat(path)
            if ".git" in Path(path).parts:
                info.st_uid = os.getuid()
                info.st_gid = os.getgid()
            return info

        with patch.object(runtime, "_lstat", side_effect=ordinary_core_owner):
            result = await bind_github_cli_executor(
                binding, self._custody,
            )(CliCommand(("git", "rev-parse", "HEAD"), workspace, 2))
        self.assertTrue(result.started)
        self.assertEqual(result.returncode, 0)

    async def test_workspace_root_itself_is_not_an_issue_checkout(self):
        _root, _workspace, binding = self._fixture()
        result = await bind_github_cli_executor(binding, self._custody)(CliCommand(
            ("git", "rev-parse", "HEAD"), binding.workspace_root, 2,
        ))
        self.assertFalse(result.started)
        self.assertIsNone(result.returncode)

    async def test_timeout_and_output_overflow_are_post_start_unknown(self):
        for behavior, stdout_limit in (("sleep", 4096), ("overflow", 8)):
            with self.subTest(behavior=behavior):
                _root, workspace, binding = self._fixture(behavior)
                binding = replace(binding, stdout_limit_bytes=stdout_limit)
                result = await bind_github_cli_executor(
                    binding, self._custody,
                )(CliCommand(
                    ("git", "rev-parse", "HEAD"), workspace, 1,
                ))
                self.assertTrue(result.started)
                self.assertIsNone(result.returncode)
                if behavior == "overflow":
                    self.assertEqual(result.stdout, "")
                    self.assertLessEqual(len(result.stderr.encode()), 256 * 1024)

    async def test_early_group_diagnostics_are_bounded_post_start_unknown(self):
        for group_result in (OSError("fixture"), "different"):
            with self.subTest(group_result=type(group_result).__name__):
                _root, workspace, binding = self._fixture()
                binding = replace(binding, stderr_limit_bytes=1)
                effect = (
                    patch.object(runtime.os, "getpgid", side_effect=group_result)
                    if isinstance(group_result, OSError)
                    else patch.object(runtime.os, "getpgid", side_effect=lambda pid: pid + 1)
                )
                with effect:
                    result = await bind_github_cli_executor(
                        binding, self._custody,
                    )(CliCommand(("git", "rev-parse", "HEAD"), workspace, 2))
                self.assertTrue(result.started)
                self.assertIsNone(result.returncode)
                self.assertEqual(result.stdout, "")
                self.assertLessEqual(len(result.stderr.encode()), 1)

    async def test_cancellation_stops_child_and_propagates_original_custody(self):
        _root, workspace, binding = self._fixture("sleep")
        task = asyncio.create_task(bind_github_cli_executor(
            binding, self._custody,
        )(CliCommand(
            ("git", "rev-parse", "HEAD"), workspace, 10,
        )))
        await asyncio.sleep(0.05)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_revision_bound_source_preserves_both_existing_uif_checks(self):
        _root, workspace, _binding = self._fixture()
        requirements = revision_bound_uif_requirements(self._source())
        result = await requirements(self._request(workspace))
        self.assertEqual(
            {(check.name, check.app_slug) for check in result.checks},
            {
                ("offline-qualification", "github-actions"),
                ("GitGuardian Security Checks", "gitguardian"),
            },
        )

        missing = self._source(checks=[
            {"name": "offline-qualification", "app_slug": "github-actions"},
        ])
        with self.assertRaisesRegex(ValueError, "acceptance checks are missing"):
            revision_bound_uif_requirements(missing)

        with self.assertRaisesRegex(ValueError, "do not bind"):
            await requirements(self._request(workspace, baseline="d" * 40))

    async def test_enrolled_successor_keeps_exact_revision_and_required_checks(self):
        _root, workspace, _binding = self._fixture()
        revision = "d" * 40
        successor = self._source(revision=revision)
        resolve = AsyncMock(return_value=successor)
        select = revision_bound_uif_requirements(replace(self._source(), read_revision=resolve))
        incumbent = await select(self._request(workspace))
        resolve.assert_not_awaited()

        current = AsyncMock()
        request = replace(self._request(workspace, baseline=revision), assert_current=current)
        self.assertEqual(await select(request), incumbent)
        resolve.assert_awaited_once_with(request)
        self.assertEqual(current.await_count, 2)

        resolve.return_value = replace(successor, read_revision=resolve)
        with self.assertRaisesRegex(ValueError, "changed or unbound"):
            await select(request)
        resolve.return_value = self._source(revision="e" * 40)
        with self.assertRaisesRegex(ValueError, "changed or unbound"):
            await select(request)
        resolve.return_value = self._source(revision=revision, checks=[
            {"name": check.name, "app_slug": check.app_slug} for check in incumbent.checks
        ] + [{"name": "different-check-set", "app_slug": "github-actions"}])
        with self.assertRaisesRegex(ValueError, "changed or unbound"):
            await select(request)

    async def test_native_handoff_checks_exact_operation_and_live_repository(self):
        _root, workspace, binding = self._fixture()
        current = AsyncMock()
        request = replace(self._request(workspace), assert_current=current)
        transfer = AsyncMock(return_value=self._receipt(workspace))

        class ReadOnlyFixturePublisher:
            def __init__(self, execute, requirements):
                self.execute = execute

            async def __call__(self, request):
                return await self.execute(CliCommand(("git", "rev-parse", "HEAD"),
                                                     request.workspace, 2))

        with patch.object(runtime, "GitHubCliPublisher", ReadOnlyFixturePublisher):
            publish = build_native_uif_github_publisher(binding, self._source(), transfer)
            result = await publish(request)
            transfer.assert_awaited_once_with(request)
            self.assertEqual(current.await_count, 3)
            self.assertTrue(result.started)

            transfer.return_value = replace(self._receipt(workspace), exclusive_publisher=False)
            result = await publish(request)
            self.assertFalse(result.started)

            transfer.reset_mock()
            current.side_effect = RuntimeError("native task no longer owns the original")
            with self.assertRaisesRegex(RuntimeError, "no longer owns"):
                await publish(request)
            transfer.assert_not_awaited()

    async def test_factory_returns_existing_protected_publisher_without_installing(self):
        _root, workspace, binding = self._fixture()
        publisher = build_uif_github_publisher(
            binding, self._source(), self._custody,
            poll_attempts=2, poll_interval_seconds=0, timeout_seconds=2,
        )
        self.assertIs(type(publisher), GitHubCliPublisher)
        required = await publisher.requirements(self._request(workspace))
        self.assertEqual(required.candidate, "b" * 40)


if __name__ == "__main__":
    unittest.main()
