set -eu
cd /fixture
for module in quota.py owner_quota_receipt.py groq_overflow_retry.py external_free.py; do
    if [ ! -f "$module" ]; then
        echo "Required gateway module missing: $module" >&2
        exit 1
    fi
done
mkdir -p /tmp/home shared
node plan.mjs & a=$!; python3 direct.py & q=$!
venv=/home/user/.local/share/uif/stock-1348/gateway/.venv
trap 'kill "$q" "$a" "${b:-}" "${c:-}" "${s:-}" 2>/dev/null || true' EXIT
env -i HOME=/tmp/home PATH=/usr/bin:/bin CONFIG_FILE_PATH=/fixture/config.yaml UIF_PLAN_URL=http://127.0.0.1:19877/v1/ LITELLM_MASTER_KEY=sk-synthetic-fixture LITELLM_LOCAL_MODEL_COST_MAP=True LITELLM_DISABLE_TELEMETRY=True "$venv/bin/uvicorn" litellm.proxy.proxy_server:app --uds /fixture/backend.sock --no-access-log >/fixture/proxy.log 2>&1 & b=$!
for i in $(seq 1 200); do [ -S backend.sock ] && break; sleep .1; done
if [ ! -S backend.sock ]; then
    echo 'LiteLLM startup timed out: required Unix socket absent' >&2
    exit 1
fi
env -i HOME=/tmp/home PATH=/usr/bin:/bin LITELLM_MASTER_KEY=sk-synthetic-fixture /caddy run --config /fixture/Caddyfile >/fixture/caddy.log 2>&1 & c=$!
for i in $(seq 1 100); do [ -S shared/pool.sock ] && break; sleep .1; done
if [ ! -S shared/pool.sock ]; then
    echo 'Caddy startup timed out: required Unix socket absent' >&2
    exit 1
fi
socat TCP-LISTEN:19879,bind=127.0.0.1,reuseaddr,fork UNIX-CONNECT:/fixture/shared/pool.sock >/fixture/socat.log 2>&1 & s=$!; sleep .2
python3 native.py run-0123456789abcdef 0d5d808d-a7f6-4268-807d-1bb4df3e7f5b original
sleep .2
# Synthetic metadata now makes independent account eligible; no restart,
# provider hold unchanged and inherited eligibility runs on fresh request.
touch /fixture/enable-independent
python3 native.py run-0123456789abcdee 1d5d808d-a7f6-4268-807d-1bb4df3e7f5b fresh
sleep .2
python3 - <<'PY'
import json,pathlib
p=pathlib.Path('/fixture');original=[json.loads(l) for l in (p/'original.jsonl').read_text().splitlines()];fresh=[json.loads(l) for l in (p/'fresh.jsonl').read_text().splitlines()];errors=[e for e in original if e.get('type')=='error'];assert len(errors)==1,original
err=errors[0];body=json.loads(err['error']['response']['body']);call=body['error']['litellm_call_id'];receipt=json.loads((p/('account-quota-'+call+'.json')).read_text());rows=[json.loads(l) for l in (p/'requests.jsonl').read_text().splitlines()];row=[x for x in rows if x.get('request_id')==call];assert len(row)==1;row=row[0];assert row['call']==call==receipt['call_id'] and row['run']==receipt['run_id'] and row['issue_id']==receipt['issue_id'] and row['session']==err['sessionID']==receipt['native_session_id'] and row['status']==receipt['status']==429
assert len((p/'plan-provider-calls.txt').read_text().splitlines())==1, 'held account got duplicate upstream call';assert (p/'hold.json').exists();assert len((p/'direct-provider-calls.txt').read_text().splitlines())>=1;assert not [e for e in fresh if e.get('type')=='error'],fresh; assert any(e.get('type')=='text' for e in fresh),fresh
print('Actual native original terminal quota and exact owner readback; original account one upstream request; fresh independent native turn succeeded from same shared gateway with held account still excluded')
PY
