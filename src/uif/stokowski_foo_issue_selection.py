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


def preserve_foo_startup_custody(orchestration, project):
    """Preserve retained UIF workspaces without filtering tracker or scheduler reads."""
    from contextvars import ContextVar
    from functools import wraps
    from stat import S_ISLNK

    owner_type = orchestration.Orchestrator
    cleanup = owner_type._startup_cleanup
    retains = owner_type._retains_recipient_entry
    require(not getattr(cleanup, "_uif_retained_custody", False), "foo_startup_custody_already_bound")
    in_cleanup = ContextVar("foo_startup_custody", default=None)

    @wraps(cleanup)
    async def protected_cleanup(owner, *args, **kwargs):
        marker = in_cleanup.set(owner if owner.project_name == project else None)
        try:
            return await cleanup(owner, *args, **kwargs)
        finally:
            in_cleanup.reset(marker)

    @wraps(retains)
    def retained(owner, root, identifier):
        if in_cleanup.get() is owner:
            work = root / orchestration.sanitize_key(identifier)
            for parent, child in ((work / ".stokowski", "settlement.json"),
                                  (work / ".git", "uif-original-effects")):
                try:
                    if any(S_ISLNK(path.lstat().st_mode) for path in (work, parent)):
                        return True
                    (parent / child).lstat()
                    return True
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError:
                    return True   # Not proven absent; never delete on uncertainty.
        return retains(owner, root, identifier)

    protected_cleanup._uif_retained_custody = True
    owner_type._retains_recipient_entry = retained
    owner_type._startup_cleanup = protected_cleanup
