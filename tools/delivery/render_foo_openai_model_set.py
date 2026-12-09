"""Render only the metered OpenAI model-set leaf splice from exact site bytes."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

_OWNER_PREIMAGE = "3e7e04f7fe85b61ca74a519237f47475ee07fe3e4184a3aa68bfaad64679ab5c"
_LEGACY = "_contract.read_metered_budget("


def render(raw, owner_raw, expected_site_digest):
    if sha256(raw).hexdigest() != expected_site_digest:
        raise ValueError("Site preimage does not match expected pin")
    site = raw.decode("utf-8")
    if (site.count(_OWNER_PREIMAGE) != 3 or site.count(_LEGACY) != 1
            or "model_scope=frozenset(_contract.PRICE_BOUNDS)" not in site
            or "read_owner=_read_openai_owner" not in site):
        raise ValueError("Expected approved rolling Assess owner site anchors")
    compile(owner_raw, "<owner candidate>", "exec")
    site = site.replace(_OWNER_PREIMAGE, sha256(owner_raw).hexdigest())
    site = site.replace(_LEGACY, "_contract.read_metered_model_set(")
    compile(site, "<Assess site candidate>", "exec")
    return site.encode("utf-8")


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("--site", required=True, type=Path)
    p.add_argument("--site-digest", required=True)
    p.add_argument("--owner", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args()
    result = render(a.site.read_bytes(), a.owner.read_bytes(), a.site_digest)
    with a.output.open("xb") as f:
        f.write(result)
    print(sha256(result).hexdigest())


if __name__ == "__main__":
    main()
