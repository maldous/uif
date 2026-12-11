"""Render the protected v8 Assess site into an optional-provider successor.

The input is the actual independently pinned owner file, never the redacted
historical snapshot. No provider, credential, owner or source pin is invented.
"""
from hashlib import sha256
from pathlib import Path
import argparse
import os
import re


def _replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError("Selected Assess site does not match the reviewed v8 contract")
    return source.replace(before, after, 1)


def _guard(source, start, end, *, prefix, failure):
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError("Selected Assess site block differs from reviewed v8 contract")
    first = source.index(start)
    last = source.index(end, first)
    block = source[first:last]
    return source[:first] + prefix + "    try:\n" + "".join(
        "    " + line if line.strip() else line for line in block.splitlines(keepends=True)
    ) + "    except Exception as _optional_failure:\n" + failure + source[last:]


def bind_shared_openrouter_review_owner(payload):
    """Use the independently pinned lineage member for both Assess inputs.

    Applied only to an already authenticated selected site. The selected
    launcher supplies the descriptor path and expected canonical digest from
    its pinned lineage member. The descriptor cannot bless its own bytes.
    """
    source = payload.decode("utf-8")
    source = _replace(
        source, "native_stage_policies=None, project_scope=None):\n",
        "native_stage_policies=None, project_scope=None, review_owner):\n",
    )
    argument_pair = re.compile(
        r'(?m)^(?P<indent> +)review_config=json\.loads\(Path\("'
        r'/etc/uif-stokowski/ordinary-openrouter-review\.json"\)\.read_bytes\(\)\),\n'
        r'(?P=indent)review_config_sha256="[0-9a-f]{64}",\n'
    )
    matches = list(argument_pair.finditer(source))
    if len(matches) != 1:
        raise ValueError("Expected one protected OpenRouter Assess descriptor reference")
    match = matches[0]
    indent = match.group("indent")
    authority = indent[:-4] + "authority=OrdinaryAssessmentAuthority.from_protected_inputs(\n"
    if not source[:match.start()].endswith(authority):
        raise ValueError("Shared OpenRouter descriptor must bind the exact Assess authority")
    source = source[:match.start()] + (
        indent + "review_config=_read_shared_review_owner(review_owner[0]),\n"
        + indent + "review_config_sha256=review_owner[1],\n"
    ) + source[match.end():]
    source = _replace(source, authority, indent[:-4] +
        "from uif.stokowski_cloudflare.remote_authority import protected_record as _read_shared_review_owner\n"
        + authority)
    compile(source, "<shared OpenRouter Assess owner>", "exec")
    return source.encode()


_PACKAGE_PINS = {
    "provider_pool.py": "94d8694b7733ab2e52b71d95fd4370f02d4ecf7c009cc0119886709cb26375e3",
    "stokowski_mixed_routing.py": "a8bd3c0a9c707cd0bd4aef9d13d1e0156e20845a8000dab2685fd6915c8edcbc",
    "stokowski_foo_openai_assess_feed.py": "63c72a5a7f543ea47bb794a0d51f5fd36e38ce932a1641cd26f8c9f3b75f4a0f",
    "stokowski_foo_stock_catalogue.py": "39b91f71bfeb87127eb33c03c619ec54ed75812269b58447aeb5fc7d64732fe4",
    "stokowski_native_assess_recovery.py": "657e67e2f33f70f3fe203acd3ffa47638f51dff5c7cb82f7ec1942cdffbc60c6",
}


def render_site(payload: bytes, expected_sha256: str, *, successor_sources=None) -> bytes:
    """Produce a complete successor, failing closed on an unreviewed predecessor."""
    if (type(payload) is not bytes or len(payload) > 128 * 1024
            or type(expected_sha256) is not str
            or re.fullmatch(r"[0-9a-f]{64}", expected_sha256) is None
            or sha256(payload).hexdigest() != expected_sha256):
        raise ValueError("Protected Assess predecessor pin differs")
    source = payload.decode("utf-8")
    if "OWNER_CREDENTIAL_EPOCH" in source or "OWNER_OPENAI_ORG" in source or "OWNER_OPENAI_PROJECT" in source:
        raise ValueError("Historical redacted snapshots are not installation inputs")
    if successor_sources is not None:
        if (type(successor_sources) is not dict or not successor_sources.keys() <= _PACKAGE_PINS.keys()
                or any(type(value) is not bytes or not value or len(value) > 1024 * 1024
                       for value in successor_sources.values())):
            raise ValueError("Expected exact reviewed successor package source bytes")
        for name, body in sorted(successor_sources.items()):
            # These bytes must be the same immutable package members selected by
            # the enclosing release renderer. Missing members preserve old pins.
            source = _replace(source, _PACKAGE_PINS[name], sha256(body).hexdigest())
    source = _replace(source, "                       author_runtime=None):\n", """                       author_runtime=None, native_stage_policies=None, project_scope=None):
    from uif.stokowski_native_workflow_policy import install_managed_workflow_policies
    _managed_workflow = install_managed_workflow_policies(
        orchestrator, policies=native_stage_policies, project="UIF")
    if project_scope is not None:
        if (type(project_scope) is not dict
                or set(project_scope) != {"workspace_id", "project_id", "repository"}
                or project_scope["project_id"] != "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
                or project_scope["repository"] != "maldous/uif"
                or type(project_scope["workspace_id"]) is not str
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", project_scope["workspace_id"]) is None):
            raise ValueError("Expected exact protected UIF project scope only")
""")
    source = _replace(source, "    known = lineage()\n", """    try:
        known = lineage()
    except Exception as _lineage_failure:
        # Project scope establishes no provider enrollment or account rights.
        if stock_assessment_inputs is not None:
            known = stock_assessment_inputs["stock_route"]
        elif project_scope is not None:
            from types import SimpleNamespace
            known = SimpleNamespace(**project_scope)
        else:
            raise ValueError("No protected assessment project enrollment") from _lineage_failure
        print("UIF OpenRouter assessment lineage unavailable: " + type(_lineage_failure).__name__, flush=True)
    if project_scope is not None and any(
            getattr(known, key, None) != value for key, value in project_scope.items()):
        raise ValueError("Provider enrollment differs from protected project scope")
""")
    source = _replace(source, """    snapshot = asyncio.run(initial_snapshot())
    release = derive(base=MixedRoutingRelease(discovery,owner), catalogue=catalogue,
                     snapshot=snapshot, now=discovery.clock())
""", """    release = MixedRoutingRelease(discovery, owner)
    try:
        snapshot = asyncio.run(initial_snapshot())
        release = derive(base=release, catalogue=catalogue,
                         snapshot=snapshot, now=discovery.clock())
    except Exception as _catalogue_failure:
        print("UIF OpenRouter assessment catalogue unavailable: " + type(_catalogue_failure).__name__, flush=True)
""")
    source = _guard(source, "    authority=OrdinaryAssessmentAuthority.from_protected_inputs(",
                    "    # UIF Workers Free policy:", prefix="", failure="""        # Refuse only this account's hosted routes when its owner cannot verify.
        from uif.stokowski_ordinary_assessment_generation import ordinary_assessment
        _owner = release.observe_owner
        release = replace(release, observe_owner=replace(_owner, routes=tuple(
            route for route in _owner.routes if not ordinary_assessment(route))),
            refresh_ordinary_assessment=None, ordinary_assessment_authority=None)
        print("UIF OpenRouter assessment authority unavailable: " + type(_optional_failure).__name__, flush=True)
""")
    source = _guard(source, "    _free_path = Path(",
                    "    from uif.stokowski_dynamic_roster import QualifiedModelRoster",
                    prefix="    _free_module = None\n    _previous_free_module = _sys.modules.get('uif.stokowski_workers_ai_free_cutoff')\n", failure="""        if _sys.modules.get('uif.stokowski_workers_ai_free_cutoff') is _free_module:
            if _previous_free_module is None:
                _sys.modules.pop('uif.stokowski_workers_ai_free_cutoff', None)
            else:
                _sys.modules['uif.stokowski_workers_ai_free_cutoff'] = _previous_free_module
        _free_module = None
        print("UIF Workers Free assessment source unavailable: " + type(_optional_failure).__name__, flush=True)
""")
    source = _guard(source, "    release = _free_module.mount_owner_model_set(",
                    "    # This release retains", prefix="    _workers_live = False\n", failure="""        print("UIF Workers Free assessment feed unavailable: " + type(_optional_failure).__name__, flush=True)
""")
    source = _replace(source, "    try:\n        release = _free_module.mount_owner_model_set(",
                      "    try:\n        if _free_module is None:\n            raise ValueError(\"Workers owner source unavailable\")\n        release = _free_module.mount_owner_model_set(")
    source = _replace(source, "    # This release retains", "    else:\n        _workers_live = True\n    # This release retains")
    source = _replace(source, "    _openai_live = False\n",
                      "    _openai_live = False\n    _openai_observer = None\n")
    source = _replace(source, "        _epoch = ", """        # Recovery observes enrolled originals even when new-route mounting fails.
        def _openai_observer(**kwargs):
            return _contract.observe_metered_assess_original(
                socket_path=_cap._SOCKET, owner_uid=981,
                current_owner_pid=_cap._owner_pid, **kwargs)
        _epoch = """)
    source = _replace(source, """    _openai_observe = (partial(_contract.observe_metered_assess_original,
        socket_path=_cap._SOCKET, owner_uid=981, current_owner_pid=_cap._owner_pid)
        if _openai_live else None)
""", "    _openai_observe = _openai_observer\n")
    source = _guard(source, "    from uif import stokowski_foo_stock_catalogue as _stock_catalogue",
                    "    from functools import partial", prefix="", failure="""        print("UIF stock assessment catalogue unavailable: " + type(_optional_failure).__name__, flush=True)
""")
    source = _replace(source, "orchestrator, composition, workers=partial(_free_module.observe_original, 980),",
                      "orchestrator, composition, workers=(partial(_free_module.observe_original, 980)\n            if _free_module is not None else None),")
    source = _replace(source, '    print("UIF Workers Free Assess model-set feed mounted", flush=True)',
                      '    if _workers_live:\n        print("UIF Workers Free Assess model-set feed mounted", flush=True)')
    # Dropping optional hosted routes changes the shared immutable owner object.
    # Keep the protected stock port joined to the final owner before binding.
    source = _replace(source, "    if author_runtime is None:\n", """    if release.stock_assessment is not None:
        release = replace(release, stock_assessment=replace(
            release.stock_assessment, owner=release.observe_owner))
    release = replace(release, native_stage_policies=dict(_managed_workflow.policies),
                      native_managed_projects=frozenset({"UIF"}))
    if author_runtime is None:
""")
    source = _replace(source, '    print("UIF provider-neutral roster installed; existing enrolled bindings retained", flush=True)',
                      '    _managed_workflow.activate()\n    print("UIF provider-neutral roster installed; existing enrolled bindings retained", flush=True)')
    compile(source, "ordinary_assessment_site.optional-v9.py", "exec")
    return ("# Rendered optional-provider successor; predecessor sha256: "
            + expected_sha256 + "\n" + source).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predecessor", type=Path, required=True)
    parser.add_argument("--predecessor-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = render_site(args.predecessor.read_bytes(), args.predecessor_sha256)
    # No overwrite and private output: owner inputs remain in existing custody.
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(result)
    print(sha256(result).hexdigest())


if __name__ == "__main__":
    main()
