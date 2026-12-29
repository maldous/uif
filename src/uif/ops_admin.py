"""Disconnected administrative capability definitions for the private Operations UI."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, Protocol
from uuid import UUID

from .ops_controls import CONFIRMATIONS, issue_arguments

CONFIRMATION_SECONDS = 300


class Capability(StrEnum):
    PREPARE_ISSUE = "prepare_issue"
    DIAGNOSTICS = "prepare_configuration_change"
    REPAIR = "prepare_repair"
    RECONCILE = "request_reconciliation"
    DRAIN = "drain_delivery"
    PAUSE = "pause_delivery"
    RESUME = "resume_authorized_delivery"
    RESTART = "restart_uif"
    SHUTDOWN = "shutdown_uif"
    LOCAL_RECOVERY = "recover_stopped_coordinator"
    LOCAL_RECONCILE = "reconcile_stopped_coordinator"
    DELIVERY_LIMIT = "set_delivery_concurrency_limit"
    INTEGRATION_RECONNECT = "reconnect_failed_integration"
    PROVIDER_COOLDOWN = "extend_provider_cooldown"
    PROVIDER_BUDGET = "enforce_zero_provider_budget"
    RELEASE_ROLLOUT = "roll_out_verified_release"
    RELEASE_ROLLBACK = "roll_back_verified_release"
    ARCHIVE_VERIFY = "verify_archive_retention"
    UAT_REVIEW = "record_uat_review"
    PUBLIC_WITHDRAW = "withdraw_public_snapshot"
    MACHINE_ROTATE = "rotate_machine_credential"
    MACHINE_REVOKE = "revoke_machine_credential"
    SESSION_REVOKE = "revoke_browser_session"
    OPERATOR_REDUCE = "remove_operator_permission"
    MCP_DISCONNECT = "disconnect_mcp_route"
    BREAK_GLASS_ROLLBACK = "break_glass_release_rollback"
    SERVICE_RESTORE = "restore_operations_service"
    EVIDENCE_REPAIR_PROPOSAL = "propose_evidence_bound_repair"
    HEALTH_SCHEDULE = "schedule_read_only_health_checks"


class Owner(StrEnum):
    COORDINATOR = "current_coordinator_owner"
    HOST = "original_nonprivileged_os_owner"
    INTEGRATION = "current_integration_binding_owner"
    PROVIDER = "current_provider_policy_owner"
    RELEASE = "current_release_owner"
    HISTORY = "current_history_custodian"
    UAT = "current_acceptance_owner"
    PUBLICATION = "current_snapshot_publisher"
    AUTH = "current_operations_auth_owner"
    MCP = "current_mcp_route_owner"
    OBSERVATION = "current_operations_observer_owner"


type Value = int | str | tuple[str, ...]
type Arguments = tuple[tuple[str, Value], ...]
type Kind = Literal[
    "integer",
    "identifier",
    "uuid",
    "text",
    "multiline",
    "choice",
    "uuid_list",
    "digest",
    "revision",
]
type ReceiptState = Literal[
    "pending", "submitted", "settled", "known_unsent", "uncertain", "blocked"
]

_IDENTIFIER = r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"
_OPERATION_ID = r"[A-Za-z0-9][A-Za-z0-9_.:/@+ -]{0,255}"
_HANDLE = r"[A-Za-z][A-Za-z0-9_-]{0,31}"
_DIGEST = r"[0-9a-f]{64}"
_REVISION = r"[0-9a-f]{40}"
_ARCHIVE_SEGMENT = r"[1-9][0-9]{0,18}-[1-9][0-9]{0,18}-[0-9a-f]{64}\.jsonl\.gz"


@dataclass(frozen=True)
class Field:
    kind: Kind
    description: str
    minimum: int = 0
    maximum: int = 128
    pattern: str = _IDENTIFIER
    choices: tuple[str, ...] = ()
    optional: bool = False

    def validate(self, value: object) -> Value:
        if self.kind == "integer":
            if type(value) is int and self.minimum <= value <= self.maximum:
                return value
        elif self.kind == "uuid_list":
            if type(value) is list and len(value) <= self.maximum:
                identities = tuple(_native_id(item) for item in value)
                if len(set(identities)) == len(identities):
                    return identities
        elif type(value) is str:
            if self.kind == "uuid":
                return _native_id(value)
            if self.kind == "choice" and value in self.choices:
                return value
            if self.kind in ("identifier", "digest", "revision") and re.fullmatch(
                self.pattern, value
            ):
                return value
            if self.kind in ("text", "multiline") and 1 <= len(value) <= self.maximum:
                return _proposal_text(value, multiline=(self.kind == "multiline"))
        raise ValueError("Invalid administrative argument")

    def schema(self) -> dict:
        result = {"description": self.description}
        if self.kind == "integer":
            return {
                **result,
                "type": "integer",
                "minimum": self.minimum,
                "maximum": self.maximum,
            }
        if self.kind == "uuid_list":
            return {
                **result,
                "type": "array",
                "maxItems": self.maximum,
                "uniqueItems": True,
                "items": {"type": "string", "format": "uuid"},
            }
        result["type"] = "string"
        if self.kind == "uuid":
            result["format"] = "uuid"
        elif self.kind == "choice":
            result["enum"] = list(self.choices)
        elif self.kind in ("identifier", "digest", "revision"):
            result["pattern"] = f"^{self.pattern}$"
        else:
            result.update(minLength=1, maxLength=self.maximum)
        return result


def _native_id(value: object) -> str:
    if type(value) is str:
        try:
            if str(UUID(value)) == value:
                return value
        except ValueError:
            pass
    raise ValueError("Expected canonical native UUID")


def _proposal_text(value: str, *, multiline: bool) -> str:
    if (
        not value.strip()
        or any(
            ord(char) < 32 and (not multiline or char not in "\n\t") for char in value
        )
        or any(char in value for char in ("\x7f", "\u2028", "\u2029"))
    ):
        raise ValueError("Invalid native issue text")
    try:
        value.encode()
    except UnicodeError:
        raise ValueError("Invalid native issue text") from None
    return value


def _integer(
    description: str, maximum: int, minimum: int = 0, *, optional: bool = False
) -> Field:
    return Field(
        "integer", description, minimum=minimum, maximum=maximum, optional=optional
    )


def _handle(description: str) -> Field:
    return Field("identifier", description, pattern=_HANDLE)


def _digest(description: str) -> Field:
    return Field("digest", description, pattern=_DIGEST)


def _choice(description: str, *choices: str, optional: bool = False) -> Field:
    return Field("choice", description, choices=choices, optional=optional)


_OPERATION = Field(
    "identifier", "Retained original operation identity", pattern=_OPERATION_ID
)
_RELEASE_ARGS = (
    (
        "release_revision",
        Field("revision", "Exact reviewed release commit", pattern=_REVISION),
    ),
    ("artifact_sha256", _digest("Digest of the verified installation artifact")),
)
_LIMITS = (
    ("project", _handle("Current enrolled project selector")),
    (
        "max_active",
        _integer("Maximum active deliveries, including zero to close admission", 64),
    ),
)
_ISSUE_ARGS = (
    ("project", Field("text", "Current enrolled project selector", maximum=256)),
    ("title", Field("text", "Native Linear title", maximum=200)),
    ("description", Field("multiline", "Native Linear description", maximum=12_000)),
    ("priority", _integer("Native Linear priority", 4, optional=True)),
    (
        "labels",
        Field("uuid_list", "Canonical label identities", maximum=16, optional=True),
    ),
    ("parent", Field("uuid", "Canonical parent issue identity", optional=True)),
    (
        "dependencies",
        Field(
            "uuid_list",
            "Blockers may be previewed but hold submission",
            maximum=16,
            optional=True,
        ),
    ),
    (
        "destination",
        _choice(
            "Delivery destination",
            "github",
            "source",
            "repository",
            "develop",
            optional=True,
        ),
    ),
    (
        "acceptance",
        Field("multiline", "Native acceptance criteria", maximum=4_000, optional=True),
    ),
    (
        "qualification",
        Field(
            "multiline", "Native qualification criteria", maximum=2_000, optional=True
        ),
    ),
)


@dataclass(frozen=True)
class AdminDefinition:
    capability: Capability
    owner: Owner
    existing_surface: str
    target: str
    readback: str
    risk: str
    rollback: str
    fields: tuple[tuple[str, Field], ...] = ()
    local_only: bool = False
    destination_read_only: bool = False

    @property
    def required_permission(self) -> str:
        return f"uif.operations.admin.{self.capability.value}"

    @property
    def confirmation_endpoint(self) -> str | None:
        if self.local_only:
            return None
        existing = CONFIRMATIONS.get(self.capability)
        return (
            f"/api/v1/{existing}"
            if existing
            else f"/api/v1/admin/{self.capability.value}/confirm"
        )

    def validate(self, payload: object) -> Arguments:
        names = {name for name, _ in self.fields}
        if type(payload) is not dict or payload.keys() - names:
            raise ValueError("Unknown administrative argument")
        results = {}
        for name, input_field in self.fields:
            if name not in payload:
                if input_field.optional:
                    continue
                raise ValueError("Missing administrative argument")
            results[name] = input_field.validate(payload[name])
        if self.capability == Capability.PREPARE_ISSUE:
            # Preserve current Linear defaults and proposal normalization.
            normalized = issue_arguments(
                {
                    name: list(value) if isinstance(value, tuple) else value
                    for name, value in results.items()
                }
            )
            return tuple(
                (name, tuple(value) if isinstance(value, list) else value)
                for name, value in normalized.items()
            )
        return tuple(results.items())


_DEFINITIONS = (
    AdminDefinition(
        Capability.PREPARE_ISSUE,
        Owner.COORDINATOR,
        "Operations prepare_issue and submit_confirmed_issue and LinearComposer",
        "Exact native workspace, team, project, creator, enrollment, generation and complete issue fields.",
        "Read the native issue by the retained intent UUID and verify its project, creator and creation properties.",
        "Creation can admit delivery on the next scan. Blocker relations hold submission until atomic creation is supported.",
        "Resolve any created issue through native Linear under its original identity and current owner.",
        _ISSUE_ARGS,
    ),
    AdminDefinition(
        Capability.DIAGNOSTICS,
        Owner.COORDINATOR,
        "Operations prepare_configuration_change and apply_confirmed_configuration and DiagnosticWindow",
        "Exact coordinator invocation and revision with a maximum 60-minute monotonic diagnostic window.",
        "Verify active state and monotonic expiry on the original invocation.",
        "Approved diagnostic event volume increases until expiry.",
        "Set the window to zero under fresh authority or observe automatic expiry.",
        (
            (
                "debug_minutes",
                _integer("Diagnostic minutes, with zero closing the window", 60),
            ),
        ),
    ),
    AdminDefinition(
        Capability.REPAIR,
        Owner.COORDINATOR,
        "Operations prepare_repair and execute_confirmed_repair and OperationRecovery",
        "Original operation, issue, attempt, generation, stage, revision and positive evidence the step is unsent.",
        "Read original destination and stage evidence under the existing operation identity.",
        "Repeating a submitted or uncertain action can duplicate an effect.",
        "Hold the stage and reconcile the original operation before any further action.",
        (("operation", _OPERATION),),
    ),
    AdminDefinition(
        Capability.RECONCILE,
        Owner.COORDINATOR,
        "Operations request_reconciliation and confirm_action and CoordinatorControls.reconcile",
        "Existing original operation, destination, issue, stage, generation and attempt.",
        "Read the original destination and persist its observed result on the same receipt.",
        "Missing or ambiguous destination evidence leaves the effect uncertain.",
        "Keep the original receipt and append corrected readback if new evidence appears.",
        (("operation", _OPERATION),),
        destination_read_only=True,
    ),
    AdminDefinition(
        Capability.DRAIN,
        Owner.COORDINATOR,
        "Operations drain_delivery and confirm_action and Lifecycle",
        "Exact current coordinator, release, generation, mode and accepted work.",
        "Verify new admission is closed and track accepted work and outstanding effects to terminal state.",
        "New work waits. Moving from pause to drain relaxes a hold and requires current resumption authority.",
        "A separately authorized pause or resumption observes the same mode and current receipts.",
    ),
    AdminDefinition(
        Capability.PAUSE,
        Owner.COORDINATOR,
        "Operations pause_delivery and confirm_action and Lifecycle",
        "Exact current coordinator invocation and accepted work under its current control state.",
        "Verify scheduling and further submissions are closed and original effects are retained.",
        "Accepted work and unresolved effects retain ownership while further submissions stop.",
        "Use separately authorized resumption after readback and current admission checks.",
    ),
    AdminDefinition(
        Capability.RESUME,
        Owner.COORDINATOR,
        "Operations resume_authorized_delivery and confirm_action and Lifecycle",
        "Exact paused or drained coordinator and fresh admission authority for its enrolled scope.",
        "Read back the resulting admission mode, active holds and outstanding receipts.",
        "Work can become eligible immediately. All project-specific holds still apply.",
        "Pause new scheduling and reconcile all operations already submitted.",
    ),
    AdminDefinition(
        Capability.RESTART,
        Owner.COORDINATOR,
        "Operations restart_uif and confirm_action and Lifecycle handoff",
        "Exclusive, fully drained predecessor with zero active and unsettled operations.",
        "Prove predecessor exit and a distinct ready successor at the same release and generation with admission held.",
        "A mismatched or overlapping successor risks conflicting writers.",
        "Hold admission and reconcile the exact original handoff under the existing owner.",
    ),
    AdminDefinition(
        Capability.SHUTDOWN,
        Owner.COORDINATOR,
        "Operations shutdown_uif and confirm_action and Lifecycle handoff",
        "Exclusive, fully drained predecessor with zero active and unsettled operations.",
        "Prove exact predecessor exit, no conflicting writer and retained operation custody.",
        "Delivery becomes unavailable while the coordinator is stopped.",
        "Use separately verified stopped-owner recovery with a fresh owner approval.",
    ),
    AdminDefinition(
        Capability.LOCAL_RECOVERY,
        Owner.HOST,
        "ops_recovery status, recover and reconcile under the original local owner",
        "Fixed local user unit, exact stopped predecessor, artifact, journal, release, generation and private approval reference.",
        "Associate the original start job with a distinct invocation and successful startup and intake readback.",
        "Uncertain submission or an overlapping writer prevents another start.",
        "Keep admission held and use original local reconciliation before any further start.",
        (("operation", _OPERATION),),
        local_only=True,
    ),
    AdminDefinition(
        Capability.LOCAL_RECONCILE,
        Owner.HOST,
        "ops_recovery reconcile under the original local owner",
        "Existing local recovery operation and its predecessor, job and possible-submission record.",
        "Verify the original job association and exact successor or preserve the uncertain result.",
        "A healthy coordinator alone cannot settle the retained job.",
        "Keep the recovery journal and continue readback by original identity.",
        (("operation", _OPERATION),),
        local_only=True,
        destination_read_only=True,
    ),
    AdminDefinition(
        Capability.DELIVERY_LIMIT,
        Owner.COORDINATOR,
        "Existing UIF project enrollment and shared resource admission policy",
        "One active enrollment, its configuration revision, current limits and approved resource envelope.",
        "Read exact persisted and effective project limits, unchanged outstanding operations and shared capacity.",
        "A lower ceiling reduces admission. An increase must stay within the approved shared envelope and current project holds.",
        "Restore the previous approved bound through a separate confirmed change after reconciling in-flight work.",
        _LIMITS,
    ),
    AdminDefinition(
        Capability.INTEGRATION_RECONNECT,
        Owner.INTEGRATION,
        "Operations get_integrations and existing connector binding owner",
        "One existing failed integration binding, same account, scopes, destination and configuration revision.",
        "Observe connector health and reconcile any outstanding original receipts against that exact binding.",
        "Reconnect can restore a route to a known account. Unsettled effects prevent replay.",
        "Close the recovered route under its current owner and preserve prior binding and receipts.",
        (("integration", _handle("Existing failed integration handle")),),
    ),
    AdminDefinition(
        Capability.PROVIDER_COOLDOWN,
        Owner.PROVIDER,
        "Operations get_provider_capacity and owner provider policy and chat cooldown",
        "One already-authorized provider route, current policy revision and existing cooldown.",
        "Verify the effective cooldown only extended and uncertain requests are still held.",
        "Local capacity can decrease while the cooldown is in force.",
        "Allow expiry after owner readback. Shortening a hold requires separate current authority.",
        (
            ("provider_route", _handle("Already-authorized provider route")),
            ("minutes", _integer("Minimum remaining cooldown, up to one day", 1440, 1)),
        ),
    ),
    AdminDefinition(
        Capability.PROVIDER_BUDGET,
        Owner.PROVIDER,
        "Operations get_provider_capacity and UIF existing-capacity-only policy",
        "One already-authorized provider route with current spending and allocation policy revision.",
        "Verify zero incremental spend, existing approved allowance and preserved request custody.",
        "Admission can stop for calls requiring incremental spend.",
        "Retain zero incremental spend and diagnose the affected approved route with its owner.",
        (
            ("provider_route", _handle("Already-authorized provider route")),
            ("incremental_budget", _integer("Permitted incremental budget", 0)),
        ),
    ),
    AdminDefinition(
        Capability.RELEASE_ROLLOUT,
        Owner.RELEASE,
        "Rollout, existing release procedure and exact verified Operations bundle",
        "Reviewed release commit, artifact digest, destination revision, predecessor and current publisher authority.",
        "Verify the exact switched artifact and active successor or retain precise original rollout evidence.",
        "Switching code or bundle can interrupt service or invalidate acceptance.",
        "Use a separately confirmed rollback to the previously verified retained release and matching configuration.",
        _RELEASE_ARGS,
    ),
    AdminDefinition(
        Capability.RELEASE_ROLLBACK,
        Owner.RELEASE,
        "Rollout current/previous release pointers and retained Operations bundle",
        "Current installation and previously verified retained release, artifact and matching configuration.",
        "Observe the exact restored release, artifact, successor and effective configuration under original custody.",
        "Current release behavior and revision-bound acceptance can become unavailable.",
        "Retain both verified artifacts and reconcile the exact switch before considering a fresh rollout.",
        _RELEASE_ARGS,
    ),
    AdminDefinition(
        Capability.ARCHIVE_VERIFY,
        Owner.HISTORY,
        "History.segment checksum verification and separate administrative receipt custody",
        "One sealed archive segment, expected digest and active retention policy revision.",
        "Check retention coverage, segment integrity and separate administrative receipt availability in existing custody.",
        "Missing or corrupt data can leave a retention gap.",
        "Keep the gap and immutable segment evidence and use the custodian's existing recovery procedure.",
        (
            (
                "segment",
                Field(
                    "identifier",
                    "Retained archive segment identifier",
                    pattern=_ARCHIVE_SEGMENT,
                ),
            ),
            ("archive_sha256", _digest("Expected immutable segment digest")),
        ),
        destination_read_only=True,
    ),
    AdminDefinition(
        Capability.UAT_REVIEW,
        Owner.UAT,
        "AcceptanceSource and the existing acceptance evidence owner",
        "Current branch, exact source revision, artifact, deployment, criterion and existing evidence receipt.",
        "Read back the criterion verdict and verify the exact binding remains current and the receipt is unexpired.",
        "A verdict on stale or conflicting evidence cannot establish acceptance.",
        "Append a superseding review through the existing owner and preserve the original evidence.",
        (
            ("criterion", _handle("Configured acceptance criterion")),
            (
                "evidence_receipt",
                Field("identifier", "Existing private evidence receipt identifier"),
            ),
            ("verdict", _choice("Per-criterion review verdict", "passed", "failed")),
        ),
    ),
    AdminDefinition(
        Capability.PUBLIC_WITHDRAW,
        Owner.PUBLICATION,
        "Operations guest projection and existing public snapshot publisher",
        "An already-published snapshot digest, approved destination and current publication revision.",
        "Verify the original snapshot is withdrawn at its destination and record observable cache or replay limits.",
        "External copies may persist through their original expiry.",
        "Keep the withdrawal record. Any republication requires a separate publisher decision and new approval.",
        (("snapshot_sha256", _digest("Digest of the existing public snapshot")),),
    ),
    AdminDefinition(
        Capability.MACHINE_ROTATE,
        Owner.AUTH,
        "Existing Operations Auth.rotate_token semantics and owner-local credential custody",
        "Opaque inventory reference for one existing machine credential and unchanged actor, scopes and expiry.",
        "Observe the same credential lineage and remaining expiry, invalidation of the prior value and owner-managed delivery.",
        "A consumer can lose access if its custodian has not installed the replacement.",
        "Keep the old value invalid. A further rotation requires fresh approval and the same scope.",
        (("credential", _handle("Opaque inventory handle, never a bearer value")),),
    ),
    AdminDefinition(
        Capability.MACHINE_REVOKE,
        Owner.AUTH,
        "Existing Operations Auth.revoke_token semantics and owner-local credential custody",
        "Opaque inventory reference for one existing machine credential, actor, scopes and expiry.",
        "Verify that exact credential is rejected and other credentials remain valid.",
        "Clients using the revoked credential lose access.",
        "Keep the credential revoked. Replacement authority remains with the original owner.",
        (("credential", _handle("Opaque inventory handle, never a bearer value")),),
    ),
    AdminDefinition(
        Capability.SESSION_REVOKE,
        Owner.AUTH,
        "Operations browser logout semantics and existing session-owner custody",
        "Opaque inventory reference for one existing browser session and its actor and expiry.",
        "Verify that exact session is revoked, pending confirmations from it are unusable and other sessions are unchanged.",
        "The selected operator loses the session and its pending confirmation tokens.",
        "The operator can sign in again under current authority.",
        (
            (
                "session",
                _handle("Opaque inventory handle, never a cookie or CSRF value"),
            ),
        ),
    ),
    AdminDefinition(
        Capability.OPERATOR_REDUCE,
        Owner.AUTH,
        "Operations role and exact-scope policy and existing grant custodian",
        "One existing operator, one already-held Operations permission and exact grant revision.",
        "Verify the permission is removed and affected sessions or credentials no longer authorize it.",
        "The operator can lose access to previously accessible evidence.",
        "Any restoration stays with the existing authority procedure.",
        (
            ("operator", _handle("Existing operator inventory handle")),
            (
                "permission",
                _choice(
                    "Existing Operations permission to remove",
                    "get_system_status",
                    "list_projects",
                    "get_project_status",
                    "list_operations",
                    "get_operation_timeline",
                    "get_issue_status",
                    "get_provider_capacity",
                    "get_history",
                    "search_logs",
                    "inspect_error",
                    "get_integrations",
                    "get_workflow_results",
                    "get_deployment_evidence",
                    "get_acceptance",
                    "get_pull_request",
                    "inspect_diff",
                    "list_files",
                    "read_file",
                    "get_file_history",
                    "ask",
                    "events",
                ),
            ),
        ),
    ),
    AdminDefinition(
        Capability.MCP_DISCONNECT,
        Owner.MCP,
        "Operations MCP exact scopes and existing route owner",
        "One existing MCP route and its current binding and configuration revision.",
        "Verify the exact route is closed to subsequent calls and reconcile unknown in-flight effects.",
        "Clients using that route can lose access or have pending calls.",
        "Any restoration requires existing route authority, current configuration and resolved in-flight effects.",
        (("route", _handle("Existing MCP route handle")),),
    ),
    AdminDefinition(
        Capability.BREAK_GLASS_ROLLBACK,
        Owner.RELEASE,
        "Previously verified retained release and an independent owner recovery path",
        "Exact affected installation, retained rollback artifact and separately verified external approval for a documented incident.",
        "Independently verify the restored release, matching configuration, original writer exit and successor with admission held.",
        "Unavailable control surfaces or unknown effects can obscure a conflicting writer. External approval and the independent readback path are required.",
        "Hold admission and retain both verified artifacts and the original incident receipt for supported recovery.",
        _RELEASE_ARGS
        + (("incident", Field("identifier", "Existing private incident reference")),),
        local_only=True,
    ),
    AdminDefinition(
        Capability.SERVICE_RESTORE,
        Owner.HOST,
        "Independent local recovery and retained verified service configuration and ops_recovery",
        "Exact stopped Operations service, verified retained installation and recovery operation with independently verified external approval.",
        "Verify restored configuration and predecessor exit independently, then read back the original restoration and exact successor.",
        "Restoration can affect current readers or collide with an unresolved coordinator effect. Preserve project holds and keep admission closed.",
        "Keep the failed restore and its original identity. Use a separately authorized recovery from the surviving previous state.",
        _RELEASE_ARGS + (("operation", _OPERATION),),
        local_only=True,
    ),
    AdminDefinition(
        Capability.EVIDENCE_REPAIR_PROPOSAL,
        Owner.COORDINATOR,
        "Existing private Operations previews and OperationRecovery and its original operation evidence",
        "Original operation, first unaccepted stage, exact binding and retained evidence receipt.",
        "Verify the evidence still matches the original operation and review disposition in the original custody.",
        "Stale or ambiguous evidence leaves the proposal held. Preparing evidence conveys no repair authority.",
        "Invalidate the superseded proposal and retain its evidence for original readback.",
        (
            ("operation", _OPERATION),
            (
                "evidence_receipt",
                Field("identifier", "Retained private operation evidence reference"),
            ),
        ),
        destination_read_only=True,
    ),
    AdminDefinition(
        Capability.HEALTH_SCHEDULE,
        Owner.OBSERVATION,
        "Existing Operations observer and integration, retention and service readbacks",
        "One fixed read-only check on an approved existing observation route with owner-approved cadence, expiry and resource bounds.",
        "Observe exact scheduled readback and expiry. Retain sampled results in existing private evidence custody.",
        "Repeated reads consume capacity and can miss failures between samples. A result carries no authorization for automatic repair or delivery.",
        "Expire or disable the same schedule under the observer owner and keep original observations.",
        (
            (
                "check",
                _choice(
                    "Approved health readback", "service", "integrations", "archive"
                ),
            ),
            ("interval_minutes", _integer("Readback interval in minutes", 1440, 15)),
            ("lifetime_days", _integer("Schedule lifetime in days", 30, 1)),
        ),
        destination_read_only=True,
    ),
)
DEFINITIONS = MappingProxyType({item.capability: item for item in _DEFINITIONS})


@dataclass(frozen=True)
class Target:
    """Owner-resolved identity and revision, held privately with the preview."""

    identity: str
    revision: str
    binding_digest: str


@dataclass(frozen=True)
class HumanSession:
    """Trusted transport assertions that contain only opaque identities."""

    actor: str
    session: str


@dataclass(frozen=True)
class Preview:
    capability: Capability
    arguments: Arguments
    target: Target
    confirmation_endpoint: str | None
    expires_at: datetime
    consequence: str


@dataclass(frozen=True)
class PreparedConfirmation:
    preview: Preview
    confirmation: str = field(repr=False)


@dataclass(frozen=True)
class OriginalIntent:
    identity: str
    capability: Capability
    target: Target


@dataclass(frozen=True)
class Receipt:
    """A bounded observation against the original intent and owner-held evidence."""

    original: OriginalIntent
    state: ReceiptState
    evidence_reference: str | None


class AdministrativeAdapter(Protocol):
    """Future owner integration. No implementation, dispatch or grant is registered."""

    def prepare(
        self, session: HumanSession, capability: Capability, arguments: Arguments
    ) -> PreparedConfirmation:
        """Verify actor, owner, permission and target. Decline local-only capabilities."""
        ...

    def confirm(
        self,
        session: HumanSession,
        capability: Capability,
        endpoint: str,
        confirmation: str,
    ) -> OriginalIntent:
        """Atomically consume the exact still-valid confirmation into a durable intent."""
        ...

    def apply(self, original: OriginalIntent) -> Receipt:
        """The sole owner rechecks scope and journals the submission boundary before effect."""
        ...

    def reconcile(self, original: OriginalIntent) -> Receipt:
        """Read back the original destination and preserve uncertainty without replay."""
        ...


class LocalRecoveryAdapter(Protocol):
    """Independent future owner path limited to local-only capabilities."""

    def prepare_local(self, capability: Capability, arguments: Arguments) -> Preview:
        """Resolve the exact owner and target without requiring the Operations listener."""
        ...

    def confirm_local(
        self, preview: Preview, approval_reference: str
    ) -> OriginalIntent:
        """Verify independent external approval and consume the exact preview once."""
        ...

    def apply_local(self, original: OriginalIntent) -> Receipt:
        """Recheck owner, exclusive custody, approval, holds and submission state."""
        ...

    def reconcile_local(self, original: OriginalIntent) -> Receipt:
        """Verify the original result on the independent owner path."""
        ...


def validate_arguments(capability: str, payload: object) -> Arguments:
    """Validate an inert request against the closed input schema."""
    try:
        definition = DEFINITIONS[Capability(capability)]
    except (ValueError, TypeError):
        raise ValueError("Unknown administrative capability") from None
    return definition.validate(payload)


def admin_catalog() -> dict:
    """Static private human-admin metadata, with no inferred access or live state."""
    return {
        "items": [
            {
                "capability": definition.capability.value,
                "owner": definition.owner.value,
                "required_permission": definition.required_permission,
                "connected": False,
                "authorized": False,
                "arguments": {
                    "type": "object",
                    "properties": {
                        name: field.schema() for name, field in definition.fields
                    },
                    "required": [
                        name for name, field in definition.fields if not field.optional
                    ],
                    "additionalProperties": False,
                },
                "existing_surface": definition.existing_surface,
                "target": definition.target,
                "revision_required": True,
                "preview_required": True,
                "confirmation": "local_owner_approval"
                if definition.local_only
                else "human_browser",
                "confirmation_endpoint": definition.confirmation_endpoint,
                "confirmation_method": None if definition.local_only else "POST",
                "independent_owner_path_required": definition.local_only,
                "confirmation_expires_seconds": CONFIRMATION_SECONDS,
                "confirmation_one_use": True,
                "receipt": "Durable original intent and bounded outcome with owner-held evidence.",
                "destination_read_only": definition.destination_read_only,
                "readback": definition.readback,
                "risk": definition.risk,
                "rollback": definition.rollback,
            }
            for definition in _DEFINITIONS
        ]
    }
