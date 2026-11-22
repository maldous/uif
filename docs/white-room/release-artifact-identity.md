# Offline release artifact identity check

A Git commit names tracked source, not every binary used by an installed
workflow. This check compares independently supplied expected commit/tree and
artifact name against both release metadata and actual local artifact bytes.
It does not look up or authenticate the supplier, verify a signature, rebuild
or install the binary, change anything on the runtime, or admit work.

Run focused qualification with synthetic inputs, before using any separately
authorized comparison:

    python3 -m unittest discover -s tests/delivery -p test_verify_release_artifact.py -v

For a trusted local checkout and a separately acquired artifact in an isolated,
read-only artifact directory, call:

    python3 tools/delivery/verify_release_artifact.py --repo /path/to/checkout \
      --commit FULL_COMMIT --tree FULL_TREE --artifact-name external.bin \
      --artifact-root /path/to/artifacts --evidence /path/to/provenance.json

Provide a strict external artifact SHA-256, supplier, immutable release/version
identifier, and a credential-free HTTPS provenance reference. The reference is
recorded in the input but never contacted. Metadata schema:

    {
      "schema": "uif.release-artifact-provenance/1",
      "source_commit": "<exact commit>",
      "source_tree": "<exact tree>",
      "artifact": {
        "name": "external.bin",
        "supplier": "<supplier>",
        "version": "<immutable release/version>",
        "provenance_reference": "<credential-free release HTTPS link>",
        "sha256": "<64 lowercase hexadecimal characters>"
      }
    }

The check fails closed when the package is absent, even if source matches.
It refuses symlink artifact paths and does not run the artifact. A result of
identity-matched only proves that supplied identities and bytes agree.
Before retiring a release, independently verify trusted provenance, reproducible
acquisition, installed dependency binding, and rollback for the exact successor.
Do not publish protected artifacts or real evidence with this verifier.
