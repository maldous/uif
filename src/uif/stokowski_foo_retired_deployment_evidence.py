"""Reobserve the independently qualified deployment for a retired original."""
from dataclasses import asdict
import re

from .effect_authority import pinned_sha
import time
from .stokowski_diagnostics import record_diagnostic
from .handoff_store import digest, require
from .stokowski_native_terminal_settlement import NativeTerminalOriginal


def _canonical_identity(original, value):
    require(type(value) is dict and type(value.get('binding')) is dict and type(value.get('pr')) is dict,
            'foo_retired_deployment_canonical')
    binding, pr = value['binding'], value['pr']
    require((binding.get('issue_id'), binding.get('scope_sha256'), binding.get('repo'),
             binding.get('candidate'), binding.get('run'))
            == (original.issue_id, original.scope_sha256, original.repository, original.candidate, original.run)
            and pr.get('state') == 'MERGED' and type(pr.get('number')) is int and pr['number'] > 0
            and pr.get('url') == f'https://github.com/{original.repository}/pull/{pr["number"]}'
            and type(pr.get('mergedAt')) is str and bool(pr['mergedAt'])
            and pr.get('headRefOid') == original.candidate and pr.get('baseRefName') == binding.get('base')
            and pr.get('headRefName') == binding.get('branch')
            and type(pr.get('headRepository')) is dict
            and pr['headRepository'].get('nameWithOwner') == original.repository
            and type(pr.get('mergeCommit')) is dict
            and type(pr['mergeCommit'].get('oid')) is str and re.fullmatch('[0-9a-f]{40}', pr['mergeCommit']['oid']),
            'foo_retired_deployment_canonical')
    return {'schema':'uif.canonical-merged-publication-identity/1', 'binding':binding,
            'pr':{key:pr[key] for key in ('number','url','state','mergedAt','headRefOid','headRefName','baseRefName')},
            'merge_commit':pr['mergeCommit']['oid'], 'head_repository':pr['headRepository']['nameWithOwner']}


def bind_foo_retired_deployment_evidence(*, observe_canonical, observe_deployment, read_qualified_probe):
    """Use enrolled readers; no probe execution, deployment, or acceptance issuance here."""
    require(all(callable(fn) for fn in (observe_canonical, observe_deployment, read_qualified_probe)),
            'foo_retired_deployment_bind')

    async def read(original):
        started = time.monotonic()
        require(type(original) is NativeTerminalOriginal and original.project == 'UIF'
                and original.repository == 'maldous/uif', 'foo_retired_deployment_original')
        canonical = _canonical_identity(original, await observe_canonical(original))
        merge = canonical['merge_commit']

        async def deployment():
            observed = await observe_deployment(original)
            require(type(observed) is dict and set(observed) == {'installation_sha256', 'release_sha256',
                    'source_commit', 'verification_sha256'} and observed['source_commit'] == merge,
                    'foo_retired_deployment_source')
            for key in ('installation_sha256', 'release_sha256', 'verification_sha256'):
                pinned_sha(observed[key])
            return observed

        selected = await deployment()
        probe = await read_qualified_probe(original, selected)
        require(type(probe) is dict and set(probe) == {'schema','issue_id','candidate','source_commit',
                    'outcome','model_calls','live_effects','receipt_sha256','deployment_sha256'}
                and (probe['schema'], probe['issue_id'], probe['candidate'], probe['source_commit'],
                     probe['outcome'], probe['deployment_sha256']) ==
                ('uif.native-issue-readback/1', original.issue_id, original.candidate,
                 merge, 'passed', digest(selected))
                and type(probe['model_calls']) is int and probe['model_calls'] == 0
                and probe['live_effects'] is False, 'foo_retired_deployment_probe')
        pinned_sha(probe['receipt_sha256'])
        require(await deployment() == selected
                and _canonical_identity(original, await observe_canonical(original)) == canonical,
                'foo_retired_deployment_changed')
        record_diagnostic("control", "deployment", "verified", "stable-canonical-deployment-probe", started, operation=original.operation)
        witness = {'schema':'uif.foo-normal-deployment-witness/1', 'original':asdict(original),
                   'deployment':selected, 'probe':probe, 'canonical_sha256':digest(canonical)}
        return {'schema':'uif.retired-terminal-deployment-evidence/1',
                'acceptance':{'issue_id':original.issue_id,'candidate':original.candidate,'accepted':True,
                              'witness_sha256':digest(witness)},'canonical_sha256':digest(canonical)}

    return read
