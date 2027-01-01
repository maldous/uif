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
from .ops_sentry import SentrySource, SentryReadBudget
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
        self._sentry_budget = SentryReadBudget()
        self.continuity = None
        self.listener = None
        self.signed_status = None

    def _compare(self, target, policy):
        if self.continuity is None:
            return {}
        return self.continuity(target, policy)

    def _config(self):
        config = json.loads(_read(self.root, "sources.json"))
        require(
            set(config)
            <= {"release", "expires", "git", "github", "linear", "acceptance", "sentry"}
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

    def _linear(self, scope):
        return LinearSource(
            LinearClient(_read(self.root, "operations-linear-read"), timeout=4),
            workspace_id=scope["workspace"],
            viewer_id=scope["viewer"],
            bindings=lambda: self._config()["linear"]["grants"],
            workspace_inventory=scope.get("workspace_inventory", False),
        )

    def portfolio_inventory(self, workspace):
        """Read scoped Linear membership for the journal owner."""
        if not (self.root / "sources.json").exists():
            return {"state": "unavailable"}
        config = self._config()
        scope = config.get("linear")
        if scope is None:
            return {"state": "unavailable"}
        require(scope["workspace"] == workspace)
        inventory = self._linear(scope).list_projects(include_scope=True)
        require(self._config() == config)
        return inventory

    @staticmethod
    def _project_components(config, name, result):
        if name not in {"list_projects", "get_project_status"} or "sentry" not in config:
            return
        from .ops_sentry import normalize_project_map

        try:
            mapping = normalize_project_map(config["sentry"]["projects"])
        except (ValueError, KeyError, TypeError):
            return
        rows = result["items"] if name == "list_projects" else [result]
        for row in rows:
            bound = mapping.get(row.get("id"), ())
            linked = [entry for entry in row.get("sentry_projects", []) if entry.get("id") not in bound]
            row["sentry_projects"] = [
                *({"id": key, "source": "read_grant"} for key in bound), *linked,
            ]

    def _adapter(self, config, name):
        readers = {}
        if "sentry" in config and name in {"get_sentry", "get_integrations"}:
            readers["sentry"] = SentrySource(
                config["sentry"], lambda: _read(self.root, "operations-sentry-read"),
                request=self._sentry_budget.request,
            )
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
            readers["linear"] = self._linear(config["linear"])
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
                reuse=authority.get("reuse"),
                continuity=(lambda target: self._compare(target, authority["continuity"]))
                if "continuity" in authority else None,
                link_hosts=authority["link_hosts"],
            )
        return Sources(**readers)

    def health_signals(self):
        from .ops_health import OWNER_SIGNALS

        try:
            data = json.loads(_read(self.root, "operations-health.json"))
            if (
                data["release"] == self.revision
                and type(data["items"]) is list
                and len(data["items"]) <= len(OWNER_SIGNALS)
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
                            source = self._adapter({key: config[key]}, name)
                            if key == "sentry":
                                row.update(next(item for item in source.get_integrations()["items"]
                                                if item["name"] == "sentry"))
                            else:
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
                self._project_components(config, name, result)
            require(config == self._config())
        except PermissionError:
            if name == "get_sentry":
                raise PermissionError("Sentry observation outside the available read grant") from None
            raise RuntimeError("Observation grant or source unavailable") from None
        except (OSError, LookupError, TypeError, RuntimeError):
            raise RuntimeError("Observation grant or source unavailable") from None
        return result if name == "get_sentry" else dict(result, observed_at=datetime.now(UTC).isoformat())
