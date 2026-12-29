"""Optional owner grants. No dashboard read borrows a delivery credential."""

from datetime import UTC, datetime
import json
from pathlib import Path

from .engine import private, require
from .ops_sources import (
    Sources,
    GitSource,
    GitHubSource,
    LinearSource,
    AcceptanceSource,
)
from .tracker import LinearClient


def _read(root, name):
    path = root / name
    private(root)
    private(path)
    require(
        path.is_file()
        and path.stat().st_nlink == 1
        and 0 < path.stat().st_size <= 65536
    )
    return path.read_text().strip()


class ReadGrants:
    def __init__(self, root: Path, revision: str, project: dict):
        self.root = root
        self.revision = revision
        self.project = project

    def _config(self):
        config = json.loads(_read(self.root, "sources.json"))
        require(
            set(config)
            <= {"release", "expires", "git", "github", "linear", "acceptance"}
        )
        require(config["release"] == self.revision)
        require(datetime.fromisoformat(config["expires"]) > datetime.now(UTC))
        return config

    def _target(self, expected):
        # Independently refreshed destination receipt, never inferred from the grant.
        try:
            readback = json.loads(_read(self.root, "operations-destination.json"))
            age = (
                datetime.now(UTC) - datetime.fromisoformat(readback["observed_at"])
            ).total_seconds()
            if 0 <= age <= 60 and readback["target"] == expected:
                return readback["target"]
        except (OSError, LookupError, ValueError, TypeError, RuntimeError):
            pass
        return None

    def _adapter(self, config, name):
        readers = {}
        if "git" in config and name in {
            "list_files",
            "read_file",
            "get_file_history",
            "inspect_diff",
            "get_integrations",
        }:
            git = config["git"]
            checkout = Path(git["checkout"])
            require(
                checkout.is_absolute()
                and checkout.resolve() == checkout
                and checkout.stat().st_uid == self.root.stat().st_uid
            )
            readers["git"] = GitSource(
                checkout,
                paths=git["paths"],
                revisions=git["revisions"],
                repository=self.project["repository"],
            )
        if "github" in config and name in {
            "get_pull_request",
            "get_workflow_results",
            "get_deployment_evidence",
            "get_integrations",
        }:
            public = config["github"].get("public_uif", False)
            require(type(public) is bool)
            readers["github"] = GitHubSource(
                self.project["repository"],
                lambda: self.revision,
                public_uif=public,
                token=None if public else lambda: _read(self.root, "operations-github-read"),
                deployment_hosts=config["github"]["deployment_hosts"],
            )
        if "linear" in config and name in {
            "list_projects",
            "get_project_status",
            "get_issue_status",
            "get_integrations",
        }:
            scope = config["linear"]
            readers["linear"] = LinearSource(
                LinearClient(_read(self.root, "operations-linear-read"), timeout=4),
                workspace_id=scope["workspace"],
                viewer_id=scope["viewer"],
                bindings=lambda: self._config()["linear"]["grants"],
            )
        if "acceptance" in config and name in {"get_acceptance", "get_integrations"}:
            authority = config["acceptance"]
            require(
                authority["target"]["revision"] == self.revision
                and authority["target"]["repository"] == self.project["repository"]
            )
            readers["acceptance"] = AcceptanceSource(
                current=lambda: self._target(authority["target"]),
                receipts=lambda: json.loads(
                    _read(self.root, "operations-acceptance.json")
                ),
                required=authority["required"],
                link_hosts=authority["link_hosts"],
            )
        return Sources(**readers)

    def health_signals(self):
        try:
            data = json.loads(_read(self.root, "operations-health.json"))
            if (
                data["release"] == self.revision
                and type(data["items"]) is list
                and len(data["items"]) <= 3
            ):
                return data["items"]
        except (ValueError, OSError, LookupError, TypeError, RuntimeError):
            pass
        return []

    def call(self, name, args):
        if not (self.root / "sources.json").exists():
            return Sources().call(name, args)
        try:
            config = self._config()
            if name == "get_integrations":
                result = Sources().get_integrations()
                for row in result["items"]:
                    key = row["name"]
                    if key in config:
                        try:
                            self._adapter({key: config[key]}, name)
                            row["state"] = "unverified"
                        except (
                            OSError,
                            ValueError,
                            LookupError,
                            TypeError,
                            RuntimeError,
                        ):
                            row["state"] = "unavailable"
            else:
                result = self._adapter(config, name).call(name, args)
            require(config == self._config())
        except (OSError, LookupError, TypeError, RuntimeError):
            raise RuntimeError("Observation grant or source unavailable") from None
        return dict(result, observed_at=datetime.now(UTC).isoformat())
