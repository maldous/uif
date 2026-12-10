from pathlib import Path as _GuardedPath
from sys import argv as _GuardedArgv, flags as _GuardedFlags

_GuardedMarker = _GuardedPath('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/ACTIVATION_AUTHORIZED')
_GuardedAdminFlag = '--administrative-status'

# Bootstrap capability, not a per-issue lease or permission to perform later effects.
_GuardedStartSchema = 'uif.stokowski.native-start/1'
_GuardedStartUnit = 'stokowski-foo.service'
_GuardedStartMaximumNs = 5_000_000_000


def _guarded_binding_shape(binding):
    # (unit, stage, authority ID, owner session, owner epoch, deployment SHA, policy SHA)
    if type(binding) is not tuple or len(binding) != 7:
        return False
    unit, stage, authority, owner, epoch, deployment, policy = binding
    if any(type(field) is not str for field in (unit, stage, authority, owner, deployment, policy)):
        return False
    if unit != _GuardedStartUnit or stage != _GuardedMarker.parent.name:
        return False
    if type(epoch) is not int or not 0 < epoch <= 9_007_199_254_740_991:
        return False
    if any(not 1 <= len(field) <= 128
           or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.'
                  for c in field) for field in (authority, owner)):
        return False
    return all(len(field) == 64 and all(c in '0123456789abcdef' for c in field)
               for field in (deployment, policy))


def _guarded_startup_authorized(binding, verify, expected_state):
    # Only the deliberately assembled, digest-bound host invoker can inject these.
    # Never load a verifier, expected identity, or success flag from environment, argv, or stdin.
    if (not (_GuardedFlags.isolated and _GuardedFlags.no_site and _GuardedFlags.dont_write_bytecode)
            or not _guarded_binding_shape(binding) or not callable(verify)):
        return False
    from inspect import CORO_CREATED, getcoroutinestate, iscoroutinefunction
    from time import monotonic_ns
    from types import CoroutineType

    if iscoroutinefunction(verify):
        return False
    began = monotonic_ns()
    deadline = began + _GuardedStartMaximumNs
    # The trusted adapter may issue this in-process receipt only *after* it
    # independently authenticated the current installed authority/owner scope.
    # Requiring the same immutable request object rejects an old cached receipt.
    request = (_GuardedStartSchema, binding, deadline)
    try:
        receipt = verify(request)
    except Exception:
        return False
    if type(receipt) is CoroutineType:
        if getcoroutinestate(receipt) == CORO_CREATED:
            receipt.close()
        return False
    observed = monotonic_ns()
    if type(receipt) is not tuple or len(receipt) != 4:
        return False
    reply_to, observed_binding, state, valid_until = receipt
    if (reply_to is not request or not _guarded_binding_shape(observed_binding)
            or observed_binding != binding or type(state) is not str or state != expected_state
            or type(valid_until) is not int or not began <= observed < valid_until <= deadline):
        return False
    _VerifyCommissionedSelection()
    # The final commissioned selection read can itself block past the deadline.
    return observed <= monotonic_ns() < valid_until


def guarded_staged_entry(*, startup_binding=None, startup_verifier=None, idle_reason=None, commissioned_no_route=False):
    _GuardedArgs = _GuardedArgv[1:]
    if any(arg.partition('=')[0] == _GuardedAdminFlag for arg in _GuardedArgs):
        import json as _GuardedJson
        import stat as _GuardedStat

        _marker = 'not_observed'
        _valid = _GuardedArgs == [_GuardedAdminFlag]
        if _valid:
            try:
                _marker_info = _GuardedMarker.lstat()
            except FileNotFoundError:
                _marker = 'absent'
            except OSError:
                _marker = 'unavailable'
            else:
                _marker = ('present_regular' if _GuardedStat.S_ISREG(_marker_info.st_mode)
                           else 'invalid_type')
        print(_GuardedJson.dumps({
            'schema': 'uif.stokowski.staged-administrative-status/1',
            'mode': 'administrative',
            'stage': _GuardedMarker.parent.name,
            'disposition': 'not_started' if _valid else 'invalid_arguments',
            'activation_marker': _marker,
            'native_runtime_started': False,
            'native_authority': 'not_evaluated',
            'systemd_effective_state': 'not_observed',
        }, sort_keys=True, separators=(',', ':')))
        raise SystemExit(0 if _valid and _marker in {'absent', 'present_regular'} else 2)

    _VerifyCommissionedSelection()

    if (type(commissioned_no_route) is not bool or idle_reason is not None
            or (_RemoteComposition is None) != commissioned_no_route):
        raise SystemExit(78)
    import sys
    from uif.handoff_store import Hold
    from uif.stokowski_cloudflare.launcher import wait_for_normal_authority
    from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable

    def _commissioned_verify():
        original_error = None

        def observe(request):
            nonlocal original_error
            try:
                return startup_verifier(request)
            except Exception as error:
                original_error = error
                raise

        try:
            authorized = _guarded_startup_authorized(startup_binding, observe, 'mounted')
        except Exception as error:
            if error is not original_error:
                raise
            authorized = False
        if original_error is None:
            return authorized is True
        if isinstance(original_error, AuthorityUnavailable):
            return False
        if isinstance(original_error, Hold) and len(original_error.args) == 1:
            reason = original_error.args[0]
            if type(reason) is str and (
                    reason in ('authority_start_expired', 'authority_http_401', 'authority_http_403',
                               'authority_http_408', 'authority_http_409', 'authority_http_429')
                    or reason.startswith('authority_http_5') and len(reason) == 18
                    and reason[-3:].isdigit()):
                return False
        print("Stokowski commissioned normal authority configuration is not verified.",
              file=sys.stderr)
        raise SystemExit(78) from None

    wait_for_normal_authority(_commissioned_verify)
    if commissioned_no_route:
        from uif.stokowski_cloudflare.launcher import (
            no_route_provider_discovery, serve_commissioned_no_route_idle)
        return serve_commissioned_no_route_idle(_commissioned_verify,
            provider_discovery=no_route_provider_discovery())

    import hashlib as _GuardedHash, sys as _GuardedSys
    _GuardedSys.path.insert(0, '/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages')
    import uif.stokowski_cloudflare.launcher as _GuardedAdmission
    if (_GuardedPath(_GuardedAdmission.__file__).resolve() != _GuardedPath('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages/uif/stokowski_cloudflare/launcher.py')
            or _GuardedHash.sha256(_GuardedPath(_GuardedAdmission.__file__).read_bytes()).hexdigest()
            != "3a8ff3ee60c6ba760d76c17195a3d2663859dacb3460c77aa18661a4bde098cb"):
        raise SystemExit("Stokowski installed admission module does not match the verified pin.")
    from pathlib import Path
    import os,sys,runpy
    key=sys.stdin.read().strip()
    if not key:raise RuntimeError("Existing Linear credential is unavailable")
    os.close(0);os.open("/dev/null",os.O_RDONLY)
    # Scope standard native checkpoint verification to the canonical URL for this repository.
    git_config_count = int(os.environ.get("GIT_CONFIG_COUNT", "0"))
    os.environ[f"GIT_CONFIG_KEY_{git_config_count}"] = "url.https://github.com/maldous/offmenu.git.insteadOf"
    os.environ[f"GIT_CONFIG_VALUE_{git_config_count}"] = "git@github.com:maldous/offmenu.git"
    os.environ["GIT_CONFIG_COUNT"] = str(git_config_count + 1)
    import stokowski.config as config
    # Existing native credential resolver, held only in controller memory.
    config.ProjectConfig.resolved_api_key=lambda self:key
    native_env=config.ProjectConfig.agent_env
    def agent_env(self):
        env=native_env(self)
        env.pop("LINEAR_API_KEY",None)
        env.pop("CREDENTIALS_DIRECTORY",None)
        return env
    config.ProjectConfig.agent_env=agent_env

    sys.path.insert(0, '/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages')
    from stokowski import runner, orchestrator, publication
    from uif.stokowski_cloudflare.launcher import configure
    if _CHash.sha256(_CRaw(Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages/stokowski/ledger.py'), 4*1024*1024)).hexdigest() != '879e97270cb584419b0129c456dc44a387b82fed2ee99a4a89d5fc38e94c3529':
        raise SystemExit(78)
    if _CHash.sha256(_CRaw(Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/prompts/offmenu-global.md'), 4*1024*1024)).hexdigest() != '678328cbe2ccf4685bb37402825959b239e85dd06ebc1fe4703e8577ff959ff2':
        raise SystemExit(78)
    if _CHash.sha256(_CRaw(Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/prompts/shared-assess.md'), 4*1024*1024)).hexdigest() != '6d029b3a275fa3ee470e323b096b3288ab4af097c68ffa04e57dea84132962c8':
        raise SystemExit(78)
    if _CHash.sha256(_CRaw(Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/prompts/shared-global.md'), 4*1024*1024)).hexdigest() != '1a1e8fffba01ae8ff69287bac6e0ccd14404a02e01a18d53fbbcd9ea563a7612':
        raise SystemExit(78)
    if _CHash.sha256(_CRaw(Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/prompts/shared-investigate.md'), 4*1024*1024)).hexdigest() != '408eaee3c079ec50273530efe4c018bf6c7ef6c7e9ed273c4560bbe780f1caf8':
        raise SystemExit(78)
    if _CHash.sha256(_CRaw(Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/prompts/shared-publish.md'), 4*1024*1024)).hexdigest() != 'b27e889830701d48ef5fbe8d4d5055d3b86eff7eb9261f3930fecc99248a0b1b':
        raise SystemExit(78)
    if _CHash.sha256(_CRaw(Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/prompts/shared-review.md'), 4*1024*1024)).hexdigest() != '5ee80206a2320b4b5e93d46f1658f25cd2fb55b91af16f9e70569c568e30c6f9':
        raise SystemExit(78)
    if _CHash.sha256(_CRaw(Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/workflow.yaml'), 4*1024*1024)).hexdigest() != '1e935acbc35325b727033d6a192609abc2125c1562f1c04841d6ff29b1f253e1':
        raise SystemExit(78)
    _ordinary_admit, _ordinary_complete = _BuildOrdinaryPorts()
    _NativeSinks(orchestrator, _RemoteComposition, ordinary_completion_signal=_ordinary_complete)
    from uif.openrouter_catalogue import OpenRouterCatalogueReader
    from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
    from uif.provider_discovery import NormalProviderDiscovery
    from uif.stokowski_cloudflare.launcher import no_route_provider_discovery
    _launch_options = _RemoteComposition.options()
    _discovery = _launch_options.get("provider_discovery") or no_route_provider_discovery()
    _catalogue = OpenRouterCatalogueReader(clock=_discovery.clock,
        planner=ProviderCatalogueRefresh("openrouter", 1800))
    _launch_options["provider_discovery"] = NormalProviderDiscovery(
        _discovery.adapters, clock=_discovery.clock, interval=_discovery.interval,
        timeout=_discovery.timeout, diagnostics=(*_discovery.diagnostics,
            _catalogue.metadata_adapter("openrouter-public-catalogue")))
    _maint = Path("/opt/uif-stokowski/uif1359-local-maintenance-7d054c2")
    def _module_bytes(name, digest):
        member = _maint / name
        raw = _CRaw(member, 131072)
        if _CHash.sha256(raw).hexdigest() != digest:
            raise ValueError("Ordinary assessment helper pin changed")
        ns = {"__name__": "_uif_production_assessment_site", "__file__": str(member)}
        exec(compile(raw, str(member), "exec"), ns)
        return ns
    _author_runtime = None
    _author_site_pin = None
    if _author_site_pin is not None:
        try:
            _bridge_path = _GuardedPath(__file__).parent / "venv/lib/python3.12/site-packages/uif/stokowski_foo_author_runtime.py"
            if _CHash.sha256(_CRaw(_bridge_path, 131072)).hexdigest() != None:
                raise ValueError("Foo Author bridge differs from its approved pin")
            from uif.stokowski_foo_author_runtime import FooAuthorStartup
            _author_site = _module_bytes("ordinary_author_runtime_site.py", _author_site_pin)
            _author_runtime = FooAuthorStartup(_author_site["build_author_ports"](
                composition=_RemoteComposition, orchestration=orchestrator, publication=publication,
            ))
        except (FileNotFoundError, OSError, ValueError, TypeError, KeyError, TimeoutError, ImportError) as _author_error:
            print("UIF Author owner not enrolled; Assess remains mounted: "
                  + type(_author_error).__name__, flush=True)
    _author_options = _author_runtime.launcher_ports() if _author_runtime is not None else {}
    configure(runner, orchestrator, publication, **_launch_options, assess_only=True, **_author_options,
              ordinary_owner_admission=_ordinary_admit,
              policy=Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/selector-v1/workers-ai-parked.json'),
              database=Path("/var/lib/uif-stokowski/runtime/workers-ai.sqlite"))
    print("UIF mounted OpenRouter public model discovery; catalogue metadata does not authorize dispatch", flush=True)
    try:
        _lineage = _module_bytes("ordinary_assess_lineage.py", "f3460ab76b3db90b13e7b07e302171cc79e6b17e0791a0108ff81592b5b4f652")
        _site = _module_bytes("ordinary_assessment_site.py", "f594a40c1755d854feb4f48b9a96ae4c9ddd9e5fd1b24a144cb600b1efefe3ca")
        _mixed_site = _module_bytes('ordinary_assessment_site.assess-author-v8.py', '9973269b43287c3387602c10f9673dea04bffd6cd20cfbb62171ad0bae1efe29')
        _site = _mixed_site
        _assessment_options = {"composition": _RemoteComposition}
        if _author_runtime is not None:
            _assessment_options["author_runtime"] = _author_runtime
        try:
            _dedicated = _module_bytes("stock_assess_owner.py", "ea2f1c9c45aea24399743c0c9bbad0e46ba2ad931129f122863680000e5b29e6")
            _dedicated_binding, _assess_inputs = _dedicated["build_assessor"](
                _RemoteComposition.managed_codex, _lineage["existing_lineage"](), max_turn_seconds=60)
            _site = _mixed_site
            _assessment_options.update(managed_codex=_dedicated_binding, stock_assessment_inputs=_assess_inputs)
        except (OSError, ValueError, ImportError, TimeoutError, AttributeError) as _dedicated_error:
            print("UIF dedicated Codex assessor not bound: " + type(_dedicated_error).__name__, flush=True)
        _enrolled = _site["install_assessment"](
            derive=_lineage["assemble_hosted_assessment_only"], lineage=_lineage["existing_lineage"],
            discovery=_discovery, orchestrator=orchestrator, publication=publication, **_assessment_options)
        if "managed_codex" in _assessment_options:
            print("UIF dedicated Codex assessment bound through included-quota adapter", flush=True)
        print(f"UIF ordinary OpenRouter assessment bound: {_enrolled} exact routes; current account checks remain in Core", flush=True)
    except (TimeoutError, OSError, ImportError, ValueError) as _assessment_error:
        print("UIF ordinary OpenRouter assessment not bound: " + type(_assessment_error).__name__
              + ": " + str(_assessment_error)[:160], flush=True)

    from stokowski import ledger as _BoundLedger
    _ledger_class = _BoundLedger.Ledger
    _ledger_descriptor = vars(_ledger_class)['for_workflow']
    _native_ledger = _ledger_class.for_workflow
    _owner_type = orchestrator.Orchestrator
    _native_owner_start = _owner_type.start

    def _bound_ledger(cls, workflow_path, configured=None):
        if configured is None and Path(workflow_path) == Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/workflow.yaml'):
            configured = '/opt/uif-stokowski/native-core-20261113-a1/.stokowski/ledger.jsonl'
        return _native_ledger(workflow_path, configured)

    async def _bound_owner_start(owner):
        # Native pause only blocks claim capacity, not startup cleanup,
        # tracker polling or reconciliation. Unstarted owners still appear
        # in the configured roster but perform none of those effects.
        if owner.workflow_path == Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/workflow.yaml') and owner.project_name not in ('UIF',):
            return
        # Orchestrator.start() is the single authoritative first workflow load.
        # Register only after that load succeeds, because Native's broker reads
        # owner.cfg.tracker.  Restore the unwrapped loader before start
        # continues so later reloads remain the conductor's normal behavior.
        _ordinary_load_workflow = owner._load_workflow
        _ordinary_registered = False
        def _ordinary_load_then_register():
            nonlocal _ordinary_registered
            errors = _ordinary_load_workflow()
            if not errors and not _ordinary_registered:
                _ordinary_registered = True
                owner._load_workflow = _ordinary_load_workflow
                _restore_retained_startup(owner)
                _RemoteComposition.register_ordinary_native_owner(owner)
            return errors
        owner._load_workflow = _ordinary_load_then_register
        try:
            from uif.stokowski_cloudflare.assess_observer_lifecycle import mount_native_assess_observers
            import subprocess as _observer_process

            def _owner_pid(service):
                return int(_observer_process.check_output(
                    ('/usr/bin/systemctl', 'show', '-p', 'MainPID', '--value', service),
                    text=True, timeout=3).strip())

            with mount_native_assess_observers(
                    composition=_RemoteComposition, publication=publication, owner=owner,
                    control_pid=lambda: _owner_pid('uif1348-control.service'),
                    broker_pid=lambda: _owner_pid('uif-local-authority-candidate.service')):
                if _author_runtime is None:
                    return await _native_owner_start(owner)
                with _author_runtime.owner_running(owner):
                    return await _native_owner_start(owner)
        finally:
            owner._load_workflow = _ordinary_load_workflow

    _saved_argv = sys.argv[:]
    _ledger_class.for_workflow = classmethod(_bound_ledger)
    _owner_type.start = _bound_owner_start
    try:
        sys.argv[:] = [sys.argv[0], '/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/workflow.yaml']
        import os as _ordinary_role_os
        _ordinary_role_os.environ['UIF_FOO_NATIVE_CONFIG_SHA256'] = 'f3eeeeb436f71fa27eeba86cdee8d6d7a538b25b6671726ee0ce5836d860f9f5'
        from uif.stokowski_cloudflare.retained_retry_holds import bind_retained_startup
        _restore_retained_startup = bind_retained_startup('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/retained-startup.json', 'b755fdf96bb11e2c182f843c721a2a108c743fb8f95f043ba8e1a923bbec277b')
        from uif.stokowski_cloudflare.ordinary_role_launch import serve_selected_native_role
        with serve_selected_native_role(composition=_RemoteComposition, **{'manifest': '/etc/uif/ordinary-uif1348/native-role.json', 'manifest_sha256': '11ed9f9ec292027774e02f56568031f63b3c7cf8745801b209c98a2d79a9022f', 'site': '/etc/uif/ordinary-uif1348/native-site.py', 'site_sha256': 'a4141745f4001c60020b3ee9d7687520c45a052b6f22dbd951e4a68b434cb9dc', 'recovery_interval': 30}):
            runpy.run_module("stokowski",run_name="__main__")
    finally:
        sys.argv[:] = _saved_argv
        _owner_type.start = _native_owner_start
        _ledger_class.for_workflow = _ledger_descriptor


if __name__ == "__main__":
    import hashlib as _CHash, json as _CJson, os as _COs, pwd as _CPwd, stat as _CStat, sys as _CSys
    def _CDuplicate(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate commissioned record key")
            result[key] = value
        return result
    def _CRaw(path, maximum):
        parts = path.parts
        fd = _COs.open("/", _COs.O_RDONLY | _COs.O_DIRECTORY)
        try:
            for part in parts[1:-1]:
                child = _COs.open(part, _COs.O_RDONLY | _COs.O_DIRECTORY | _COs.O_NOFOLLOW, dir_fd=fd)
                _COs.close(fd)
                fd = child
                info = _COs.fstat(fd)
                if info.st_uid != 0 or info.st_mode & 0o022:
                    raise ValueError("unprotected commissioned parent")
            leaf = _COs.open(parts[-1], _COs.O_RDONLY | _COs.O_NOFOLLOW | _COs.O_NONBLOCK, dir_fd=fd)
            with _COs.fdopen(leaf, "rb") as stream:
                info = _COs.fstat(stream.fileno())
                if (not _CStat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                        or info.st_mode & 0o022 or not 0 < info.st_size <= maximum):
                    raise ValueError("unprotected commissioned member")
                raw = stream.read(maximum + 1)
                after = _COs.fstat(stream.fileno())
                if (len(raw), after.st_mtime_ns, after.st_ctime_ns) != (info.st_size, info.st_mtime_ns, info.st_ctime_ns):
                    raise ValueError("commissioned member changed")
                return raw
        finally:
            _COs.close(fd)
    def _VerifyCommissionedSelection():
        try:
            _CService = _CPwd.getpwnam("user")
            if (_CSys.argv[1:] or not (_CSys.flags.isolated and _CSys.flags.no_site and _CSys.dont_write_bytecode)
                    or _CService.pw_uid == 0 or _COs.getresuid() != (_CService.pw_uid,) * 3
                    or _COs.getresgid() != (_CService.pw_gid,) * 3):
                raise ValueError("commissioned process context")
            _CStage = _GuardedPath('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2')
            _CLauncher = _CStage / "launch.py"
            _CInterpreter = _CStage / "venv/bin/python3.12"
            _CConfig = _CStage / "selector-v1/remote-authority.json"
            if _GuardedPath(__file__) != _CLauncher or _GuardedPath(_CSys.executable) != _CInterpreter:
                raise ValueError("commissioned process path")
            _CRec = _CJson.loads(_CRaw(_GuardedPath('/var/lib/uif-stokowski/commissioned-normal/selection.json'), 16384), object_pairs_hook=_CDuplicate)
            _CFields = {"schema", "mode", "unit", "stage", "source_head", "source_tree",
                        "release_sha256", "launcher_sha256", "interpreter_sha256", "authority_config_sha256"}
            if (type(_CRec) is not dict or _CRec.keys() != _CFields
                    or (_CRec["schema"], _CRec["mode"], _CRec["unit"], _CRec["stage"],
                        _CRec["source_head"], _CRec["source_tree"]) !=
                       ("uif.stokowski-commissioned-normal/1", "normal", 'stokowski-foo.service', '/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2', '7d054c2c37038da8ad6b1723a7a343b0c36cd758', '36dbce0f850140253f8cb523efd3b3472a00e311')):
                raise ValueError("commissioned selection mismatch")
            for _CPin in ("release_sha256", "launcher_sha256", "interpreter_sha256", "authority_config_sha256"):
                _CValue = _CRec[_CPin]
                if type(_CValue) is not str or len(_CValue) != 64 or any(c not in "0123456789abcdef" for c in _CValue):
                    raise ValueError("commissioned digest wrong")
            for _CPath, _CPin, _CLimit in ((_CLauncher, "launcher_sha256", 4*1024*1024),
                                          (_CInterpreter, "interpreter_sha256", 128*1024*1024),
                                          (_CConfig, "authority_config_sha256", 4*1024*1024)):
                _CData = _CRaw(_CPath, _CLimit)
                if _CHash.sha256(_CData).hexdigest() != _CRec[_CPin]:
                    raise ValueError("commissioned member digest mismatch")
            _CAuthority = _CJson.loads(_CData, object_pairs_hook=_CDuplicate)
            if (type(_CAuthority) is not dict
                    or _CAuthority.get("schema") != "uif.stokowski-local-authority/1"
                    or _CAuthority.get("unit") != 'stokowski-foo.service'
                    or _CAuthority.get("stage") != 'uif1313-normal-local-authority-7d054c2'
                    or "origin" in _CAuthority or "access_credential" in _CAuthority
                    or type(_CAuthority.get("coordinator_epoch")) is not int
                    or _CAuthority["coordinator_epoch"] <= 0):
                raise ValueError("commissioned local authority configuration required")
            _CSocket = _CAuthority.get("local_socket")
            if (type(_CSocket) is not dict or _CSocket != {'path': '/run/uif-local-authority-candidate/native.sock', 'peer_uid': 0, 'directory_uid': 0}
                    or any(type(_CSocket[key]) is not int for key in ("peer_uid", "directory_uid"))):
                raise ValueError("commissioned local Native socket differs from pin")
            # release_sha256 is the independently reviewed installed closure
            # identity; it is not derived from the config or a fresh CLI request.
        except (OSError, UnicodeError, ValueError, AttributeError, TypeError, KeyError):
            print("Stokowski commissioned normal selection is not verified.", file=_CSys.stderr)
            raise SystemExit(78) from None
    _VerifyCommissionedSelection()
    if not (_GuardedFlags.isolated and _GuardedFlags.no_site and _GuardedFlags.dont_write_bytecode):
        raise SystemExit("Native authority requires the isolated installed interpreter")
    import hashlib as _StartupHash, sys as _StartupSys
    _Site = _GuardedPath('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2') / "venv/lib/python3.12/site-packages"
    try:
        for _Source in ("__init__", "__main__", "config", "runner", "orchestrator", "publication"):
            _CRaw(_Site / "stokowski" / (_Source + ".py"), 4*1024*1024)
    except (OSError, ValueError):
        print("Stokowski commissioned native source is unavailable.", file=_StartupSys.stderr)
        raise SystemExit(78) from None
    for _Name, _Pin in (("native_composition", '17a376c59c15689b204d6a510462a508c96fb60a19ae04630295d6862d707d15'), ("remote_authority", '601a2e9f917806b1ac5f63dcd1486d2b7a41d15a03a658ecdd95bba7ef22ace4'),
                         ("remote_source", '09b20b85d3f36daaba0ed570cf816c23c2b301f059e1007608fdb1792c2aa90c'), ("native", 'b6ae2573eae640087de47a7aeea7955b0287cdbe2ced6e7f04c3ac4885914bf1'),
                         ("turn", '1f574ae456dd3b9eb1f1478d900f6d6e3ba82232503ec352de6033e548227a1a'), ("launcher", '3a8ff3ee60c6ba760d76c17195a3d2663859dacb3460c77aa18661a4bde098cb')):
        _Member = _Site / "uif/stokowski_cloudflare" / (_Name + ".py")
        try:
            if _StartupHash.sha256(_CRaw(_Member, 4*1024*1024)).hexdigest() != _Pin:
                raise ValueError("installed adapter pin")
        except (OSError, ValueError):
            print("Stokowski commissioned normal adapter is not verified.", file=_StartupSys.stderr)
            raise SystemExit(78) from None
    _StartupSys.path.insert(0, str(_Site))
    from uif.stokowski_cloudflare.native_composition import load_guarded_startup as _Load, install_sinks as _NativeSinks
    from types import ModuleType as _StartupModule
    _OwnerName = "uif.stokowski_cloudflare.managed_codex_owner"
    _OwnerPath = _Site / "uif/stokowski_cloudflare/managed_codex_owner.py"
    def _BuildManagedCodex(path, unit, stage):
        try:
            raw = _CRaw(_OwnerPath, 4*1024*1024)
            if _StartupHash.sha256(raw).hexdigest() != '7c1b79040465bae783e9922de366f2c631806a263e6495ff5b041d00cccfc264':
                raise ValueError("installed managed Codex member pin")
            module = _StartupModule(_OwnerName)
            module.__file__ = str(_OwnerPath)
            module.__package__ = _OwnerName.rpartition(".")[0]
            _StartupSys.modules[_OwnerName] = module
            exec(compile(raw, str(_OwnerPath), "exec"), module.__dict__)
            return module.build_binding(path=path, unit=unit, stage=stage)
        except (Exception, SystemExit):
            print("Stokowski commissioned managed Codex binding is not verified.", file=_StartupSys.stderr)
            raise SystemExit(78) from None
    _RemoteComposition, _StartupArgs = _Load(
        _GuardedPath('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2') / "selector-v1/remote-authority.json",
        _GuardedStartUnit, 'uif1313-normal-local-authority-7d054c2',
        managed_codex_factory=_BuildManagedCodex,
        expected_local_socket=('/run/uif-local-authority-candidate/native.sock', 0, 0),
    )
    def _BuildOrdinaryPorts():
        from inspect import iscoroutinefunction as _is_async
        _module_name = "uif.stokowski_cloudflare.ordinary_owner_ports"
        _port_path = _GuardedPath('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages/uif/stokowski_cloudflare/ordinary_owner_ports.py')
        try:
            raw = _CRaw(_port_path, 4*1024*1024)
            if _StartupHash.sha256(raw).hexdigest() != '7c0c589b457f169314d16e86b764ff748fad55ca911d284105367dd0ae41a512':
                raise ValueError("ordinary owner ports pin")
            module = _StartupModule(_module_name)
            module.__file__ = str(_port_path)
            module.__package__ = _module_name.rpartition(".")[0]
            _StartupSys.modules[_module_name] = module
            try:
                exec(compile(raw, str(_port_path), "exec"), module.__dict__)
                admission, completion = module.build_ports(unit=_GuardedStartUnit,
                                                            stage='uif1313-normal-local-authority-7d054c2')
                def _async(port):
                    return _is_async(port) or _is_async(getattr(port, "__call__", None))
                if not callable(admission) or not _async(admission):
                    raise ValueError("invalid ordinary admission client port")
                if not callable(completion) or _async(completion):
                    raise ValueError("invalid ordinary completion client port")
                return admission, completion
            except BaseException:
                _StartupSys.modules.pop(_module_name, None)
                raise
        except (Exception, SystemExit):
            print("Stokowski commissioned ordinary owner ports are not verified.", file=_StartupSys.stderr)
            raise SystemExit(78) from None
    guarded_staged_entry(**_StartupArgs)
