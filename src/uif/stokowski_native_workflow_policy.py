"""Bind explicit managed model policies to Core's real reload boundary."""
from dataclasses import dataclass
from functools import wraps
from types import MappingProxyType

from .native_model_adapter import Unavailable
from .stokowski_native_provider_runner import NATIVE_STAGE_POLICIES, validate_native_stage_policies


@dataclass
class ManagedWorkflowBinding:
    policies: object
    ready: bool = False

    def activate(self):
        self.ready = True


def install_managed_workflow_policies(orchestration, *, policies=None, project="UIF"):
    """Validate every parsed workflow on reload; close dispatch until roster binds.

    Core remains the parser and owns workflow selection/pins. This validates its
    selected project view, including alternatives retained for pinned issues.
    Other projects retain their existing owner-controlled execution contract.
    """
    declared = dict(NATIVE_STAGE_POLICIES if policies is None else policies)
    validate_native_stage_policies({}, declared)
    if any(policy.legacy for policy in declared.values()) or type(project) is not str or not project:
        raise ValueError("Managed workflow requires explicit non-legacy policies")
    owner_type = orchestration.Orchestrator
    if hasattr(owner_type, "_uif_managed_workflow_binding"):
        raise ValueError("Managed workflow policy already installed")
    binding = ManagedWorkflowBinding(MappingProxyType(declared))
    load = owner_type._load_workflow
    worker = owner_type._run_worker

    @wraps(load)
    def checked_load(owner):
        before = owner.workflow, owner.project
        errors = load(owner)
        if errors or owner.project_name != project:
            return errors
        try:
            config = owner.workflow.config
            validate_native_stage_policies(config.states, binding.policies)
            for workflow in config.workflows.values():
                validate_native_stage_policies(workflow.states, binding.policies)
        except (Unavailable, TypeError, ValueError, AttributeError) as exc:
            owner.workflow, owner.project = before
            # Core holds this poll when its loader returns errors. Do not accept
            # the new invalid configuration or silently use a native runner.
            return ["Managed workflow policy rejected: " + str(exc)]
        return errors

    @wraps(worker)
    async def checked_worker(owner, *args, **kwargs):
        if owner.project_name == project and not binding.ready:
            raise Unavailable("Managed workflow roster installation is incomplete")
        return await worker(owner, *args, **kwargs)

    owner_type._load_workflow = checked_load
    owner_type._run_worker = checked_worker
    owner_type._uif_managed_workflow_binding = binding
    return binding
