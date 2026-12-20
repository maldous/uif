from dataclasses import asdict, dataclass
from uuid import UUID
from .handoff_store import Hold, require

@dataclass(frozen=True)
class LinearKey:
    workspace_id: str
    project_id: str
    issue_id: str

    def __post_init__(self):
        for value in asdict(self).values():
            try:
                require(isinstance(value, str) and str(UUID(value)) == value, "linear_uuid_required")
            except (ValueError, AttributeError):
                raise Hold("linear_uuid_required") from None

    @classmethod
    def from_record(cls, value):
        require(isinstance(value, dict) and set(value) == {"workspace_id", "project_id", "issue_id"},
                "linear_key_shape")
        return cls(**value)

    @property
    def identity(self):
        return ":".join(asdict(self).values())

    @property
    def claim_identity(self):
        return f"{self.workspace_id}:{self.issue_id}"


@dataclass(frozen=True)
class RecoveryContext:
    key: LinearKey
    source: dict
    generation: int
    lane: str
    owner: str
    evidence_ref: str
    origin_owner: str | None = None
    origin_generation: int | None = None

    def __post_init__(self):
        require(self.lane in ('local', 'cloud'), "invalid recovery lane")
        require(type(self.generation) is int and self.generation > 0, "generation must be a positive integer")


@dataclass(frozen=True)
class RecoveryReceipt:
    report_sha256: str
    evidence_ref: str
    checked_at: float
