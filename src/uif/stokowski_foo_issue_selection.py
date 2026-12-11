"""Provider-neutral hints for existing Foo Native ordinary owner admission."""
from dataclasses import dataclass

from .handoff_store import require


@dataclass(frozen=True)
class FooFreshIssueSelection:
    """Protected launch configuration, not a claim or a list of issue IDs.

    Operator-defined aliases allow an installed tracker's additional ready
    states. The workflow and Core eligibility still own the actual state,
    blocker, pause and reservation checks.
    """

    project: str
    ready_aliases: tuple[str, ...] = ()

    def __post_init__(self):
        require(type(self.project) is str and bool(self.project)
                and self.project == self.project.strip()
                and type(self.ready_aliases) is tuple
                and all(type(name) is str and bool(name) and name == name.strip()
                        for name in self.ready_aliases), 'foo_fresh_issue_selection')

    def allows_status(self, owner, issue, *, state_key, include_active=True):
        if owner.project_name != self.project:
            return False
        cfg = owner.cfg
        names = cfg.linear_states
        eligible_names = (names.todo, *self.ready_aliases)
        if include_active:
            eligible_names += (names.active,)
        ready = {state_key(name) for name in eligible_names if name}
        active = {state_key(name) for name in cfg.active_linear_states()}
        not_fresh = {
            state_key(name) for name in (*cfg.terminal_linear_states(), names.backlog,
                                         names.blocked, names.review, names.gate_approved)
            if name
        }
        status = state_key(issue.state)
        return bool(status) and status in ready & active and status not in not_fresh

    def allows_stage(self, stage):
        return (stage is not None and stage.type == 'agent' and stage.session == 'fresh'
                and not stage.admission_review and not stage.publication
                and not getattr(stage.hooks, 'on_stage_enter', None))
