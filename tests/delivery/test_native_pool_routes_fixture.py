#!/usr/bin/python3
"""Offline end-to-end native launcher fixture; requires user namespaces + Unix socket.

This only exercises temporary bare/native worktrees and a fake gateway, using
a synthetic model executable by default or the exact reviewed OpenCode binary
when UIF_OFFLINE_OPENCODE_BINARY is set. No external network, provider keys, production state or push.
"""
import base64
import concurrent.futures
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import socketserver
import secrets
import subprocess
import tempfile
import threading
import unittest

SOURCE = Path(__file__).resolve().parents[2] / "tools/delivery/local"
TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"
PROJECTS = (
    ("anqr", "e780fce4-7412-4060-90bc-68b1fc000502",
     "https://github.com/maldous/anqr-v3.git", "5f8ec101-755a-41ae-b9ec-162d1a099c19",
     "UIF-1646", "src/capabilities/distribution/mcpdelivery.ts"),
    ("offmenu", "ce60c1ab-a732-4a71-8471-14c9dc393886",
     "https://github.com/maldous/offmenu.git", "cefa6f67-3694-4bf6-b7bf-2bddc4c8fa9e",
     "UIF-1614", "scripts/mobile-preflight.mjs"),
)


class NativePoolFixture(unittest.TestCase):
    def test_static_enrollment_cannot_widen_an_exact_issue_scope(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="uif-scope-")))
        launcher=root/"opencode"
        shutil.copy2(SOURCE/"opencode",launcher)
        uid="11111111-1111-4111-8111-111111111111"
        route=dict(team=TEAM,project="ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0",
            repository="https://github.com/maldous/uif.git",base="develop",
            root=str(root/"workspaces"),staging=str(root/"outgoing.git"),
            editable_roots=["docs"],
            issue_scopes={uid:["tools/delivery/protected-publisher/finish-document"]})
        policy=root/"native-launcher-routes.json"
        policy.write_text(json.dumps(dict(asset_root=str(root/"assets"),routes={"uif":route})))
        policy.chmod(0o600)
        env={"HOME":str(root),"PATH":"/usr/bin:/bin"}
        env.update({"ITERVOX_ROUTE_"+k:v for k,v in dict(KEY="uif",ISSUE_ID=uid,
            TEAM_ID=TEAM,PROJECT_ID=route["project"],REPOSITORY=route["repository"],
            BASE="develop",ROOT=route["root"],STAGING=route["staging"]).items()})
        result=subprocess.run(["/usr/bin/python3","-c","import runpy,sys;runpy.run_path(sys.argv[1])",
                               str(launcher)],env=env,text=True,capture_output=True,timeout=10)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("static route requires exact issue UUID and file scope",result.stderr)

    def test_uif_included_independent_asset_and_workspace_roots(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="uif-included-"))).resolve()
        launcher = root / "opencode"
        shutil.copy2(SOURCE / "opencode", launcher)
        assets = root / "gateway-assets"
        project = root / "project-routes/uif-included"
        workspace = project / "workspaces"
        stage = project / "outgoing.git"
        assets.mkdir()
        workspace.mkdir(parents=True)
        uid = "11111111-1111-4111-8111-111111111111"
        route = dict(team=TEAM, project="ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0",
                     repository="https://github.com/maldous/uif.git", base="develop",
                     root=str(workspace), staging=str(stage),
                     editable_roots=[], issue_scopes={uid:["docs/readme.md"]})
        policy = root / "native-launcher-routes.json"
        policy.write_text(json.dumps(dict(asset_root=str(assets), routes={"uif-included": route})))
        policy.chmod(0o600)
        env = {"HOME": str(root), "PATH": "/usr/bin:/bin"}
        env.update({"ITERVOX_ROUTE_" + k: v for k, v in dict(
            KEY="uif-included", ISSUE_ID=uid,
            TEAM_ID=TEAM, PROJECT_ID=route["project"], REPOSITORY=route["repository"],
            BASE="develop", ROOT=route["root"], STAGING=route["staging"]).items()})
        code = ("import json,runpy,sys; m=runpy.run_path(sys.argv[1]); "
                "print(json.dumps([str(m['runtime_root']()), str(m['workspace_root']())]))")

        def run(context):
            return subprocess.run(["/usr/bin/python3", "-I", "-c", code, str(launcher)],
                                  env=context, text=True, capture_output=True, timeout=10)

        result = run(env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [str(assets), str(workspace)])
        for field, value in (("STAGING", str(project / "other.git")),
                             ("REPOSITORY", "https://github.com/maldous/other.git")):
            with self.subTest(field=field):
                result = run(dict(env, **{"ITERVOX_ROUTE_" + field: value}))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("route context differs", result.stderr)

    def test_owner_grant_accepts_one_immutable_named_path_under_explicit_roots(self):
        """A protected root list never turns an ordinary owner grant broad.

        The installed route has explicit roots, but the original
        owner record supplies exactly one immutable path.  This is deliberately
        different from the older route fixture, where the route itself carried
        the single source path.
        """
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="uif-owner-grant-"))).resolve()
        launcher = root / "opencode"
        shutil.copy2(SOURCE / "opencode", launcher)
        assets = root / "gateway-assets"
        assets.mkdir()
        project = root / "project-routes/uif-owner-grant"
        workspace = project / "workspaces"
        work = workspace / "UIF-1654"
        work.mkdir(parents=True)
        registry = root / "private-registry"
        registry.mkdir(mode=0o700)
        uid = "11111111-1111-4111-8111-111111111111"
        owner = "ba297b04-d7be-4b25-b9ae-27cecdf3d411"
        path = "docs/new-ordinary-source.md"
        route = dict(team=TEAM, project="ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0",
                     repository="https://github.com/maldous/uif.git", base="develop",
                     root=str(workspace), staging=str(project / "outgoing.git"),
                     editable_roots=[], issue_scopes={}, source_owner_id=owner,
                     source_paths=[], source_roots=["docs", "src/uif", "tests"],
                     source_registry_root=str(registry), reviewer_profile="",
                     source_explicit_repository=False, ordinary_public=True)
        policy = root / "native-launcher-routes.json"
        policy.write_text(json.dumps(dict(asset_root=str(assets), routes={"uif-owner-grant": route})))
        policy.chmod(0o600)
        authority = dict(owner_id=owner, issue_id=uid, team_id=TEAM, project_id=route["project"],
                         repository=route["repository"], public=True, ordinary_source=True,
                         description_sha256="a" * 64, paths=[path], roots=[])
        binding = dict(key="uif-owner-grant", team_id=TEAM, project_id=route["project"],
                       clone_url=route["repository"], base_branch="develop", root=route["root"],
                       staging_url=route["staging"], source_owner_id=owner,
                       source_paths=[], source_roots=["docs", "src/uif", "tests"],
                       reviewer_profile="", source_explicit_repository=False)
        record = dict(issue_id=uid, identifier="UIF-1654", branch_name="feature/uif-1654-exact",
                      source_authority=authority, route=binding)
        record_path = registry / ("route-" + hashlib.sha256(uid.encode()).hexdigest() + ".json")
        record_path.write_text(json.dumps(record))
        record_path.chmod(0o600)
        env = {"HOME": str(root), "PATH": "/usr/bin:/bin",
               "ITERVOX_ROUTE_SOURCE_AUTHORITY": json.dumps(authority)}
        env.update({"ITERVOX_ROUTE_" + k: v for k, v in dict(
            KEY="uif-owner-grant", ISSUE_ID=uid, TEAM_ID=TEAM, PROJECT_ID=route["project"],
            REPOSITORY=route["repository"], BASE="develop", ROOT=route["root"],
            STAGING=route["staging"], BRANCH=record["branch_name"]).items()})
        code = ("import runpy,sys; m=runpy.run_path(sys.argv[1]); "
                "m['verify_owner_original'](m['ROUTE'],m['ROUTE']['source_authority'])")

        def run(context=env):
            return subprocess.run(["/usr/bin/python3", "-I", "-c", code, str(launcher)], cwd=work,
                                  env=context, text=True, capture_output=True, timeout=10)

        self.assertEqual(run().returncode, 0)
        # The grant must name an ordinary path under a static UIF root.
        bad_authority = dict(authority, paths=["tools/delivery/escape.py"])
        with self.subTest("authority-path-outside-static-roots"):
            result = run(dict(env, ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(bad_authority)))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ordinary source authority exceeds owner bound", result.stderr)
        # The private record is an immutable duplicate binding, not a second
        # authority source: either a path or root-list mismatch is refused.
        for field, value in (("source_paths", [path]), ("source_roots", ["docs"])):
            with self.subTest("record-" + field):
                original = binding[field]
                binding[field] = value
                record_path.write_text(json.dumps(record))
                result = run()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("original source authority record differs", result.stderr)
                binding[field] = original
                record_path.write_text(json.dumps(record))
        # A route-side grant mismatch cannot convert the static roots into an
        # implicit editable-file list.
        route["source_paths"] = [path]
        policy.write_text(json.dumps(dict(asset_root=str(assets), routes={"uif-owner-grant": route})))
        result = run()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("original source authority record differs", result.stderr)

    def test_two_exact_routes_share_pool(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="nr-", dir="/tmp")))
        if not shutil.which("bwrap") or not shutil.which("socat"):
            self.skipTest("offline launcher fixture requires bubblewrap and socat")
        probe = subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/lib64", "/lib64", "/bin/true"],
            capture_output=True)
        if probe.returncode:
            self.skipTest("executor does not permit disposable bubblewrap namespaces")
        with socket.socket(socket.AF_UNIX) as local:
            try:
                local.bind(str(root/"offline-probe.sock"))
            except PermissionError:
                self.skipTest("executor does not permit disposable Unix sockets")
        launcher = root / "launcher"
        shutil.copytree(SOURCE, launcher)
        launcher = launcher / "opencode"
        assets = root / "assets"
        assets.mkdir()
        (assets / "shared").mkdir(mode=0o700)
        (assets / "empty").mkdir()
        # Stub model performs the real admission-scoped workspace edit, calls
        # the exact local provider alias via the real socat entry, emits native
        # completion records and asserts route-private environment is absent.
        model = assets / "opencode"
        # Optional actual installed client test; the mock HTTP server still
        # supplies every model response. No external inference/config access.
        real_binary = os.environ.get("UIF_OFFLINE_OPENCODE_BINARY")
        if real_binary:
            self.assertEqual(hashlib.sha256(Path(real_binary).read_bytes()).hexdigest(),
                             "e6543f6e5c39c40971ba38afd1819ac852c29ac735b5a89065d3d148d47f27ad",
                             "actual client is not the reviewed OpenCode executable")
            shutil.copyfile(real_binary,model)
        else:
            model.write_text('''#!/bin/sh
set -eu
[ "$HOME" = /tmp/home ]
[ -z "${ITERVOX_ROUTE_KEY:-}" ]
[ -z "${ITERVOX_ROUTE_ISSUE_ID:-}" ]
[ ! -s /work/.git ]
[ ! -e /tmp/home/.ssh ]
[ ! -e /tmp/home/.local/share/opencode/cross-route-marker ]
printf 'own session' > /tmp/home/.local/share/opencode/cross-route-marker
target=$(cat)
printf 'after\\n' > "$target"
if (printf 'oops' > /work/secret.txt) 2>/dev/null; then exit 11; fi
/usr/bin/curl -fsS -H 'content-type: application/json' \\
    -d '{"model":"uif-tools","messages":[{"role":"user","content":"synthetic"}]}' \\
    http://127.0.0.1:11434/v1/chat/completions >/dev/null
printf '%s\\n' '{"type":"step_start","sessionID":"ses_fixture"}' '{"type":"step_finish","sessionID":"ses_fixture","part":{"reason":"stop"}}'
''')
        model.chmod(0o700)
        (assets / "SHA256SUMS.opencode").write_text(
            f"{hashlib.sha256(model.read_bytes()).hexdigest()}  opencode\n")
        registry = {"asset_root": str(assets), "routes": {}}
        jobs = []
        shim = root / "itervox-guardrails-fixture/bin/git"
        shim.parent.mkdir(parents=True)
        shim.write_text("#!/bin/sh\n# itervox-guardrail-shim\nexec /usr/bin/git \"$@\"\n")
        shim.chmod(0o700)

        def git(cwd, *args):
            return subprocess.check_output(["/usr/bin/git", *args], cwd=cwd,
                env={"PATH":"/usr/bin:/bin", "HOME":str(root)}, text=True).strip()

        for name, project, repo, uid, identifier, allowed in PROJECTS:
            base = root / name
            base.mkdir()
            stage = root / f"{name}-stage.git"
            src = root / f"{name}-source"
            git(root, "init", "-qb", "develop", str(src))
            git(src, "config", "user.name", "Fixture")
            git(src, "config", "user.email", "fixture@example.invalid")
            (src / allowed).parent.mkdir(parents=True)
            (src / allowed).write_text("before\n")
            (src / "secret.txt").write_text(name)
            git(src, "add", ".")
            git(src, "commit", "-qm", "fixture")
            base_commit = git(src, "rev-parse", "HEAD")
            issue_root = base / "issues" / hashlib.sha256(uid.encode()).hexdigest()
            work = issue_root / "worktrees" / identifier
            work.parent.mkdir(parents=True)
            bare = issue_root / ".bare"
            git(root, "clone", "-q", "--bare", str(src), str(bare))
            git(bare, "config", "user.name", "Fixture")
            git(bare, "config", "user.email", "fixture@example.invalid")
            git(bare, "remote", "set-url", "origin", repo)
            git(bare, "update-ref", "refs/remotes/origin/develop", base_commit)
            branch = "feature/" + identifier.lower() + "-fixture"
            git(bare, "worktree", "add", "-qb", branch, str(work), "develop")
            home = issue_root / "agent-state/home"
            home.mkdir(parents=True)
            registry["routes"][name] = dict(team=TEAM, project=project,
                repository=repo, base="develop", root=str(base), staging=str(stage),
                editable_roots=[], issue_scopes={uid:[allowed]})
            env = {"HOME":str(home), "PATH":str(shim.parent)+":/usr/bin:/bin"}
            env.update({"ITERVOX_ROUTE_"+k:v for k,v in dict(KEY=name, ISSUE_ID=uid,
                TEAM_ID=TEAM, PROJECT_ID=project, REPOSITORY=repo, BASE="develop",
                ROOT=str(base), STAGING=str(stage), ISSUE_ROOT=str(issue_root),
                RUN_ID="run-abcd", BRANCH=branch).items()})
            jobs.append((env, work, allowed, base_commit))
        policy = launcher.parent / "native-launcher-routes.json"
        policy.write_text(json.dumps(registry)); policy.chmod(0o600)
        # The routed launcher must invoke its original typed daemon action,
        # not directly start a model. This fixture broker grants exactly one
        # synthetic host turn per original route; actual daemon authorization
        # and replay refusal are independently tested by native Go fixtures.
        original_actions = {}
        consumed = set()
        grant_lock = threading.Lock()
        trusted_inputs = [assets / "opencode", assets / "SHA256SUMS.opencode",
                          assets / "shared", assets / "empty", launcher.parent / "entry",
                          launcher.parent / "create-only", launcher.parent / "local-provider.json",
                          policy]
        for env, work, allowed, _ in jobs:
            action = "/api/v1/agent-actions/" + work.name + "/trusted-model-turn"
            token = secrets.token_hex(32)
            original_actions[action] = (token, dict(env), work, allowed)
            env["ITERVOX_MODEL_TURN_TOKEN"] = token
        class NativeAction(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                binding = original_actions.get(self.path)
                if binding is None or self.headers.get("Authorization") != "Bearer " + binding[0]:
                    self.send_error(403); return
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                _, host_env, work, allowed = binding
                if body != {"prompt": allowed + "\n", "session": ""}:
                    self.send_error(403); return
                with grant_lock:
                    if self.path in consumed:
                        self.send_error(403); return
                    consumed.add(self.path)
                host_env.update(ITERVOX_NATIVE_MODEL_HOST="1",
                                ITERVOX_NATIVE_TRUSTED_INPUTS=json.dumps([str(p) for p in trusted_inputs]))
                # The host executes the same reviewed launcher as the native
                # action, including its real source sandbox. No outer token
                # or endpoint is passed into the host/model environment.
                result = subprocess.run([str(launcher), "--daemon-model-turn", "run", "--format", "json"],
                    cwd=work, input=body["prompt"].encode(), env=host_env, capture_output=True, timeout=80)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                for line in result.stdout.splitlines(keepends=True):
                    frame = {"output":base64.b64encode(line).decode()}
                    self.wfile.write((json.dumps(frame)+"\n").encode())
                if result.returncode:
                    print("synthetic native host failure:", result.stderr.decode(errors="replace"))
                self.wfile.write((json.dumps({"exit":result.returncode,"failed":result.returncode!=0})+"\n").encode())
            def log_message(self,*args): pass

        received = []
        barrier = threading.Barrier(2)
        class HTTP(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.end_headers()
            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path,payload["model"]))
                if real_binary:
                    assert payload["model"] == "uif-tools"
                    tools=[x.get("function",{}).get("name") for x in payload.get("tools",[])]
                    msgs=payload["messages"]
                    results=[m for m in msgs if m["role"]=="tool"]
                    body=json.dumps(msgs)
                    name,*_,target=next(row for row in PROJECTS if row[-1] in body)
                    if not results:
                        barrier.wait(20)
                        args={"path":"/work/secret.txt","oldString":name,"newString":"unauthorized"}
                        delta={"role":"assistant","tool_calls":[{"index":0,"id":"call_denied","type":"function","function":{"name":"edit","arguments":json.dumps(args)}}]}
                        reason="tool_calls"
                    elif len(results)==1:
                        assert 'error' in str(results[0]["content"]).lower(), results
                        print("denied out-of-scope",results[0]["content"])
                        args={"path":"/work/"+target,"oldString":"before","newString":"after"}
                        delta={"role":"assistant","tool_calls":[{"index":0,"id":"call_allowed","type":"function","function":{"name":"edit","arguments":json.dumps(args)}}]}
                        reason="tool_calls"
                    else:
                        assert "Edited" in str(results[-1]["content"]), results
                        print("allowed exact file",results[-1]["content"])
                        delta={"role":"assistant","content":"Completed the assigned source edit."}; reason="stop"
                    self.send_response(200)
                    self.send_header("Content-Type","text/event-stream")
                    self.end_headers()
                    for dd,finish in [(delta,None),({},reason)]:
                        frame={"id":"chatcmpl-fixture","object":"chat.completion.chunk","created":123,"model":"uif-tools","choices":[{"index":0,"delta":dd,"finish_reason":finish}]}
                        self.wfile.write(("data: "+json.dumps(frame)+"\n\n").encode())
                    self.wfile.write(b"data: [DONE]\n\n")
                else:
                    barrier.wait(10)
                    self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
            def log_message(self,*args): pass
        class Server(socketserver.ThreadingMixIn,socketserver.UnixStreamServer): pass
        with Server(str(assets/"shared/pool.sock"), HTTP) as server, \
             http.server.ThreadingHTTPServer(("127.0.0.1", 0), NativeAction) as broker:
            for env, work, _, _ in jobs:
                env["ITERVOX_MODEL_TURN_URL"] = f"http://127.0.0.1:{broker.server_port}/api/v1/agent-actions/{work.name}/trusted-model-turn"
            worker = threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            receiver = threading.Thread(target=broker.serve_forever,daemon=True)
            receiver.start()
            try:
                def run(job):
                    env, work, allowed, base_commit=job
                    result=subprocess.run([str(launcher),"run","--format","json"], cwd=work,
                        input=allowed+"\n",env=env,text=True,capture_output=True,timeout=90)
                    self.assertEqual(result.returncode,0,result.stderr+result.stdout)
                    self.assertEqual(git(work,"rev-parse","HEAD^"),base_commit)
                    self.assertEqual(git(work,"diff","--name-only",base_commit,"HEAD"),allowed)
                    self.assertEqual((work/allowed).read_text(),"after\n")
                    return result.stdout
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    list(pool.map(run,jobs))
            finally:
                broker.shutdown()
                server.shutdown()
        self.assertEqual(consumed, set(original_actions), "one original native action per route")
        self.assertEqual(sorted(received), [("/v1/chat/completions","uif-tools")]*(6 if real_binary else 2))
        for env, work, allowed, commit in jobs:
            rejected = {
                "ISSUE_ID": "11111111-1111-4111-8111-111111111111",
                "PROJECT_ID": "11111111-1111-4111-8111-111111111111",
                "REPOSITORY": "https://github.com/maldous/uif.git",
                "ROOT": str(root/"other"),
                "STAGING": str(root/"other-stage.git"),
                "BASE": "main",
            }
            for field,value in rejected.items():
                with self.subTest(field=field):
                    bad=dict(env, **{"ITERVOX_ROUTE_"+field:value})
                    result=subprocess.run([str(launcher),"run","--format","json"],cwd=work,input=allowed+"\n",
                        env=bad,text=True,capture_output=True,timeout=10)
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn("issue UUID" if field=="ISSUE_ID" else "route context differs",result.stderr)
        # No stage was created, no remote publication.
        self.assertFalse(any(root.glob("*-stage.git")))


if __name__=="__main__":
    unittest.main()
