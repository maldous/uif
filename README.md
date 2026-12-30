# UIF autonomous delivery

UIF coordinates new, authorized Linear work for this repository on a nonprivileged Linux account. One Python process owns polling, local operation receipts and protected GitHub publication. The source tree contains no live enrollment or credentials.

Read the [operating procedure](docs/operating-procedure.md) before installing or enabling the service. [Architecture](docs/architecture.md) explains why the coordinator holds uncertain operations and how to verify completion. [Product qualification](docs/stock-products.md) records the upstream comparison. Agents start with [AGENTS.md](AGENTS.md).

## Check a clean checkout

Use Python 3.12 and Git. The App integration uses the distribution's Python cryptography package. Run the deterministic checks in a disposable environment without credentials.

```sh
python3 -B tools/check_bindings.py
bash tools/agents/docs/check.sh .
PYTHONPATH=src python3 -B -m unittest discover -s tests -v
python3 -B -m unittest discover -s tools/agents/docs
```

These checks exercise fixtures. Installing a reviewed release, observing unattended intake, and verifying real deliveries and recovery are separate acceptance steps.

On the qualified Linux executor, also run the source-route suite directly
as the ordinary checkout owner. The command exercises the actual read-only
Bubblewrap sandbox, including isolation and early-exit cases. The default
suite runs the fixed synthetic test modules and completion protocol without
requiring nested namespaces.

```sh
UIF_TEST_ROUTE_SANDBOX=1 PYTHONPATH=src python3 -B -m unittest discover -s tests -p test_route_unittest.py -v
```
