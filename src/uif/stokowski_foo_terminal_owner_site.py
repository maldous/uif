"""Select the retired-result reader in the protected Foo Native site."""
from dataclasses import dataclass
from pathlib import Path
import re

from .handoff_store import decode, require
from .stokowski_cloudflare.native_composition import _handoff_directory, _retained_handoff_bytes
from .stokowski_foo_retired_terminal_reader import bind_foo_retired_owner_inputs, bind_foo_retired_terminal_observer

_RECORD = re.compile(r'[0-9a-f]{64}[.][0-9]')
_LIMIT = 1024 * 1024
_LINEAR = 'https://api.linear.app/graphql'


@dataclass(frozen=True)
class FooTerminalOwnerEvidence:
    """Protected startup inputs; the site does not load or export credentials."""
    journal: Path
    project_id: str
    team_id: str
    linear_reader: object
    resolve_policy: object
    read_deployed_acceptance: object


@dataclass(frozen=True)
class FooTerminalPolicySelection:
    directory: Path
    selected_sha256: str
    installation_sha256: str



def bind_foo_terminal_original_journal(directory):
    require(isinstance(directory, Path) and directory.is_absolute() and '..' not in directory.parts,
            'foo_terminal_owner_journal')

    def read(name):
        require(type(name) is str and _RECORD.fullmatch(name), 'foo_terminal_owner_original')
        with _handoff_directory(directory) as fd:
            try:
                raw = _retained_handoff_bytes(fd, name, _LIMIT)
            except FileNotFoundError:
                return None
        record = decode(raw, limit=_LIMIT)
        require(type(record) is dict, 'foo_terminal_owner_original')
        return record

    return read


def bind_foo_terminal_owner_site(*, evidence, publication, candidate_site):
    """Layer a read-only observer over the already selected candidate site."""
    from stokowski.linear import LinearClient

    require(type(evidence) is FooTerminalOwnerEvidence
            and type(evidence.linear_reader) is LinearClient
            and evidence.linear_reader.endpoint == _LINEAR
            and callable(candidate_site), 'foo_terminal_owner_site_enrollment')
    read_journal = bind_foo_terminal_original_journal(evidence.journal)
    resolve_policy = evidence.resolve_policy
    policy_selection = None
    if type(resolve_policy) is FooTerminalPolicySelection:
        from .stokowski_foo_linear_terminal_policy import bind_foo_linear_terminal_policy

        policy_selection = resolve_policy
        _, resolve_policy = bind_foo_linear_terminal_policy(directory=policy_selection.directory,
            selected_sha256=policy_selection.selected_sha256, installation_sha256=policy_selection.installation_sha256,
            project_id=evidence.project_id, team_id=evidence.team_id, read_journal=read_journal)
    read = bind_foo_retired_owner_inputs(publication=publication, query_owner=evidence.linear_reader._graphql,
        project_id=evidence.project_id, team_id=evidence.team_id, resolve_policy=resolve_policy,
        read_journal=read_journal, read_deployed_acceptance=evidence.read_deployed_acceptance)

    def selected(*, assembly, stop, composition):
        from .stokowski_foo_normal_terminal_transport import bind_foo_native_retired_terminal_ingress

        require(policy_selection is None or policy_selection.installation_sha256 == assembly.installation_sha256,
                'foo_terminal_owner_site_installation')
        inputs = candidate_site(assembly=assembly, stop=stop, composition=composition)

        def native(hint):
            require(hint.project == 'UIF', 'foo_terminal_owner_project')
            return composition.ordinary_native_broker()._owner(hint.project)

        observe = bind_foo_retired_terminal_observer(composition=composition, publication=publication,
            owner=lambda hint: native(hint)[0], owner_loop=lambda hint: native(hint)[1],
            read_retired_terminal=read)
        return {**inputs, 'evidence_ingress': bind_foo_native_retired_terminal_ingress(
            native_uid=assembly.uid, control_uid=dict(assembly.peer_uids)['workspace-read'],
            release_sha256=assembly.release_sha256, observe=observe, prior=inputs['evidence_ingress'])}

    return selected
