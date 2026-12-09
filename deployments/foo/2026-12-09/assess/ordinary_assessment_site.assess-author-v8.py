from pathlib import Path
import asyncio
import subprocess
import json
from dataclasses import replace
from uif.stokowski_ordinary_assessment_generation import OrdinaryAssessmentAuthority
import re
from uif.openrouter_catalogue import OpenRouterCatalogueReader
from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner

def install_assessment(*, derive, lineage, discovery, orchestrator, publication,
                       managed_codex=None, stock_assessment_inputs=None, composition=None,
                       author_runtime=None):
    known = lineage()
    if (known.project_id, known.repository) != ("ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0", "maldous/uif"):
        raise ValueError("Wrong UIF account lineage scope")
    owner = OrdinaryRouteOwner(
        Path("/var/lib/uif-stokowski/native-core-workspaces/uif"),
        known.workspace_id, known.project_id, known.repository,
        "7d054c2c37038da8ad6b1723a7a343b0c36cd758", (),
        frozenset({"assess","author","review","publish"}),
    )
    catalogue = OpenRouterCatalogueReader(clock=discovery.clock,
        planner=ProviderCatalogueRefresh("openrouter", 1800), endpoint_batch=16)
    def ordered_due(now):
        due = []
        for key, row in catalogue._models.items():
            if key not in catalogue._fresh_models or key == "openrouter/auto":
                continue
            previous = catalogue._attempts.get(key)
            changed = previous is None or previous[0] != row["model_fingerprint"]
            if not changed and now - previous[1] < (
                catalogue._endpoint_seconds if previous[2] in ("observed", "empty")
                else catalogue._aggregate_seconds
            ):
                continue
            canonical = (row.get("canonical_slug") or "").removesuffix(":free")
            assess_candidate = (key.endswith(":free")
                 and re.search(r"-[0-9]{8}$", canonical) is not None
                 and "text" in (row.get("input_modalities") or ())
                 and "text" in (row.get("output_modalities") or ())
                 and not row.get("exclusion") and not row.get("alias_target"))
            due.append((not assess_candidate, float("-inf") if changed else previous[1], key))
        return [key for _, _, key in sorted(due)[:catalogue._endpoint_batch]]
    catalogue._endpoint_due = ordered_due
    async def initial_snapshot():
        return await asyncio.wait_for(catalogue.read(), timeout=16)
    snapshot = asyncio.run(initial_snapshot())
    release = derive(base=MixedRoutingRelease(discovery,owner), catalogue=catalogue,
                     snapshot=snapshot, now=discovery.clock())
    if stock_assessment_inputs is not None:
        from uif.stokowski_foo_assessment_site import commission_foo_assessment
        if type(stock_assessment_inputs) is not dict or set(stock_assessment_inputs) != {
            "stock_route", "credential_epoch", "assert_isolated", "limit_id", "max_turn_seconds",
            "assessment_peer_uid", "assessment_binary_matches", "prepare_plan_cwd"
        }:
            raise ValueError("Expected protected stock assessment inputs")
        release = commission_foo_assessment(
            MixedRoutingRelease(discovery, owner), stock=managed_codex,
            hosted_routes=release.observe_owner.routes, catalogue=catalogue,
            **stock_assessment_inputs,
        )
    def assess_worker_pid():
        out = subprocess.run(
            ("/usr/bin/systemctl", "show", "uif1359-openrouter-assess-candidate.service",
             "-p", "MainPID", "--value"),
            env={"PATH":"/usr/bin:/bin", "LANG":"C"},
            capture_output=True, timeout=3, check=True, text=True,
        )
        return int(out.stdout.strip())
    authority=OrdinaryAssessmentAuthority.from_protected_inputs(
        review_config=json.loads(Path("/etc/uif-stokowski/ordinary-openrouter-review.json").read_bytes()),
        review_config_sha256="b08b61fcbbe4d9e02ed87a79672eed5a54c79fec80c0d978d610e43185786e56",
        worker_runtime=Path("/opt/uif-stokowski/uif1359-ordinary-site-fe6dc21/runtime.zip").read_bytes(),
        worker_runtime_sha256="67e18df536600f6127f7c6b2bc849071eb72d5f9d4b925acf1653d7c9e1d2323",
        worker_pid=assess_worker_pid,
    )
    from uif.stokowski_ordinary_assessment_generation import ordinary_assessment
    def refresh_assessment(next_snapshot, now):
        result=derive(base=MixedRoutingRelease(discovery,owner), catalogue=catalogue,
            snapshot=next_snapshot, now=now)
        return tuple(r for r in result.observe_owner.routes if ordinary_assessment(r))
    release=replace(release, refresh_ordinary_assessment=refresh_assessment,
                   ordinary_assessment_authority=authority)
    # UIF Workers Free policy: the provider stops at its free account limit;
    # the dedicated owner separately reserves all local liability.
    import hashlib as _hash, sys as _sys
    from types import ModuleType as _Module
    _free_path = Path("/opt/uif-stokowski/uif-workers-free-assess-v1/stokowski_workers_ai_free_cutoff.py")
    _free_bytes = _free_path.read_bytes()
    if _hash.sha256(_free_bytes).hexdigest() != "3ba80b94ed7f054cdd68a5c1318dca4c1dbcf1aff169081c51a4578a595c155a":
        raise ValueError("UIF Workers Free contract pin changed")
    _name = "uif.stokowski_workers_ai_free_cutoff"
    _free_module = _Module(_name)
    _free_module.__file__ = str(_free_path)
    _free_module.__package__ = "uif"
    _sys.modules[_name] = _free_module
    exec(compile(_free_bytes, str(_free_path), "exec"), _free_module.__dict__)
    from uif.stokowski_dynamic_roster import QualifiedModelRoster
    provider_roster = QualifiedModelRoster(clock=release.discovery.clock)
    _openai_live = False
    try:
        if composition is None:
            raise ValueError("OpenAI capped assessment requires the Native owner context")
        def _read_openai_module(_path, _digest, _short_name):
            _payload = _path.read_bytes()
            if _hash.sha256(_payload).hexdigest() != _digest:
                raise ValueError("OpenAI assessment source pin changed")
            _fullname = "uif." + _short_name
            _instance = _Module(_fullname)
            _instance.__file__ = str(_path)
            _instance.__package__ = "uif"
            _sys.modules[_fullname] = _instance
            exec(compile(_payload, str(_path), "exec"), _instance.__dict__)
            return _instance
        _owner_path = Path('/opt/uif-stokowski/uif1324-openai-assessor-owner-v1')
        from uif import provider_pool as _pool
        if _hash.sha256(Path(_pool.__file__).read_bytes()).hexdigest() != '94d8694b7733ab2e52b71d95fd4370f02d4ecf7c009cc0119886709cb26375e3':
            raise ValueError("OpenAI capped provider policy pin changed")
        from uif import stokowski_mixed_routing as _mixed
        if _hash.sha256(Path(_mixed.__file__).read_bytes()).hexdigest() != 'a8bd3c0a9c707cd0bd4aef9d13d1e0156e20845a8000dab2685fd6915c8edcbc':
            raise ValueError("OpenAI capped integration pin changed")
        for _short, _dig in (('stokowski_openai_responses_owner', '52f50fd23cf86af10bcd8d7f51d44dc7476e01b85ab38ca11448a74140577d84'), ('stokowski_openai_assess_owner_store', 'c4dc8051c6eaebbc4d882213817e3dfe6e8c1261890aa77bedf4d8c60f86a62c'), ('stokowski_openai_assess_owner_transport', '0217762fb8be7288552d69bdd1339c0bd6459ae6e045903d7479daf1a04c59b7'), ('stokowski_openai_metered_assess', 'af5921107d6f2e3cf7298413c75679a1fff965bdad03647dcf978cf8d7a2023f')):
            _contract = _read_openai_module(_owner_path / (_short + ".py"), _dig, _short)
        _cap = _read_openai_module(Path('/opt/uif-stokowski/uif1359-local-maintenance-7d054c2/stokowski_openai_capped_assessment_site.assess-recovery-v6.py'), '4acc0fafb670c4a3a88afefce4a1dfc8888817b8c2ccb67be60a15592c19f478', "stokowski_openai_capped_assessment_site")
        _epoch = "OWNER_CREDENTIAL_EPOCH"
        from uif import stokowski_foo_openai_assess_feed as _openai_feed
        if _hash.sha256(Path(_openai_feed.__file__).read_bytes()).hexdigest() != "63c72a5a7f543ea47bb794a0d51f5fd36e38ce932a1641cd26f8c9f3b75f4a0f":
            raise ValueError("OpenAI rolling Assess feed pin changed")
        _compose_base = release
        async def _read_openai_owner():
            return await _contract.read_metered_model_set(
                socket_path=_cap._SOCKET, owner_uid=981, current_owner_pid=_cap._owner_pid)
        def _compose_openai(base, models):
            return _cap.compose(base, composition=composition, publication=publication,
                contract=_contract, credential_epoch=_epoch,
                owner_sha='af5921107d6f2e3cf7298413c75679a1fff965bdad03647dcf978cf8d7a2023f',
                organization="OWNER_OPENAI_ORG", project="OWNER_OPENAI_PROJECT",
                models=models, max_output_tokens=_contract.MAX_OUTPUT_TOKENS, peer_uid=981)
        release = _openai_feed.mount_openai_assess_owner(
            _compose_base, roster=provider_roster, compose_capped=_compose_openai,
            read_owner=_read_openai_owner, price_upper=_contract.metered_max_microusd,
            price_digest=_contract.PRICE_EVIDENCE_SHA256, model_scope=frozenset(_contract.PRICE_BOUNDS),
            owner_sha='af5921107d6f2e3cf7298413c75679a1fff965bdad03647dcf978cf8d7a2023f',

            organization="OWNER_OPENAI_ORG",
            credential_epoch=_epoch, max_output_tokens=_contract.MAX_OUTPUT_TOKENS)
        _openai_live = True
    except Exception as _openai_unavailable:
        print("UIF capped OpenAI assessment unavailable: " + type(_openai_unavailable).__name__, flush=True)
    if release.stock_assessment is not None:
        release = replace(release, stock_assessment=replace(
            release.stock_assessment, owner=release.observe_owner))
    release = _free_module.mount_owner_model_set(
        release, roster=provider_roster, uid=980,
        credential_epoch="OWNER_CREDENTIAL_EPOCH",
        owner_sha="2a6dd806d397af55891f707d25017545d0c40a8c08162665e6b5eb22d7d98559",
    )
    # This release retains the existing authenticated provider owners. Additional
    # provider sources must be supplied by their enrolled runtime integration.
    async def authorize_enrolled_route(publication, stage, candidates):
        return candidates
    release = replace(release, model_roster=provider_roster,
                      authorize_dynamic_routes=authorize_enrolled_route)
    from uif import stokowski_foo_stock_catalogue as _stock_catalogue
    if _hash.sha256(Path(_stock_catalogue.__file__).read_bytes()).hexdigest() != "39b91f71bfeb87127eb33c03c619ec54ed75812269b58447aeb5fc7d64732fe4":
        raise ValueError("Codex rolling catalogue pin changed")
    release = _stock_catalogue.mount_current_stock_assess_catalogue(release)
    from functools import partial
    from uif import stokowski_native_assess_recovery as _assess_recovery
    if _hash.sha256(Path(_assess_recovery.__file__).read_bytes()).hexdigest() != '657e67e2f33f70f3fe203acd3ffa47638f51dff5c7cb82f7ec1942cdffbc60c6':
        raise ValueError('Assess recovery package pin changed')
    _openai_observe = (partial(_contract.observe_metered_assess_original,
        socket_path=_cap._SOCKET, owner_uid=981, current_owner_pid=_cap._owner_pid)
        if _openai_live else None)
    _assess_recovery.bind_native_assess_original_recovery(
        orchestrator, composition, workers=partial(_free_module.observe_original, 980),
        openai=_openai_observe)
    if author_runtime is None:
        bind_mixed_routing(release)(orchestrator,publication)
    else:
        author_runtime.install_roster(release, orchestrator, publication, preserve_assess=True)
    print("UIF provider-neutral roster installed; existing enrolled bindings retained", flush=True)
    if _openai_live:
        print("UIF OpenAI capped assessment feed mounted (USD 1/day local)", flush=True)
    print("UIF Workers Free Assess model-set feed mounted", flush=True)
    return sum(ordinary_assessment(route) for route in release.observe_owner.routes)
