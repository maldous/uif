"""Run the ordinary no-write OpenRouter reviewer from its owner's pinned release input."""

from dataclasses import replace
from pathlib import Path
import os
import re
import sys

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_ordinary_openrouter import exact_free_model
from .stokowski_trial_hosted_site import serve
from .stokowski_trial_hosted_transport import OrdinaryHostedReviewBinding


_CONFIG = Path("/etc/uif-stokowski/ordinary-openrouter-review.json")
_PIN_ENV = "UIF_ORDINARY_OPENROUTER_REVIEW_SHA256"
_CREDENTIAL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,126}\.cred")
_ARCHIVE = re.compile(r"/opt/uif-stokowski/[A-Za-z0-9_-]+/runtime\.zip")


def review_bindings(config, expected_sha256):
    """Project independently pinned, nonsecret owner input for Core and the receiver."""
    require(type(config) is dict and digest(config) == pinned_sha(expected_sha256)
            and set(config) == {"schema", "encrypted_credential", "routes"}
            and config["schema"] == "uif.ordinary-openrouter-review/1"
            and type(config["encrypted_credential"]) is str
            and _CREDENTIAL_NAME.fullmatch(config["encrypted_credential"])
            and type(config["routes"]) is list and 1 <= len(config["routes"]) <= 128,
            "ordinary_hosted_review_config")
    bindings = []
    seen = set()
    for entry in config["routes"]:
        require(type(entry) is dict and entry.get("roles") == ["review"],
                "ordinary_hosted_review_route")
        route = ProviderRoute(**{**entry, "roles": frozenset({"review"})})
        pinned_sha(route.client_build_sha256)
        pinned_sha(route.adapter_route_sha256)
        require(exact_free_model(route.model)
                and all(type(v) is str and v for v in (route.route_id, route.workspace_id, route.project_id))
                and route.route_id not in seen, "ordinary_hosted_review_route")
        # Bind the protected recipient and this route. Commissioning an
        # unrelated route in the same pinned file must not orphan a capture.
        source_pin = digest({"schema": config["schema"], "encrypted_credential": config["encrypted_credential"],
                             "route": entry})
        bindings.append(OrdinaryHostedReviewBinding(route, source_pin))
        seen.add(route.route_id)
    # One mounted key belongs to one account and one authentication epoch.
    require(len({(b.route.workspace_id, b.route.project_id, b.route.account_sha256,
                  b.route.credential_epoch_sha256) for b in bindings}) == 1
            and len({b.route.adapter_route_sha256 for b in bindings}) == len(bindings),
            "ordinary_hosted_review_recipient")
    return tuple(bindings)


def prepare_foo_hosted_reviews(base, *, config, config_sha256, catalogue, max_prompt_bytes):
    """Register the same owner-pinned recipients on Core before preparing its writer."""
    from .openrouter_catalogue import OpenRouterCatalogueReader
    from .stokowski_mixed_routing import MixedRoutingRelease
    from .stokowski_ordinary_hosted_ports import bind_ordinary_stock_reviewer_port
    from .stokowski_ordinary_route_owner import OrdinaryRouteOwner

    require(type(base) is MixedRoutingRelease and type(base.observe_owner) is OrdinaryRouteOwner
            and type(catalogue) is OpenRouterCatalogueReader
            and base.openrouter_catalogue in (None, catalogue)
            and base.stock_author is None and not base.ordinary_hosted_reviews,
            "ordinary_hosted_review_base")
    owner = base.observe_owner
    require(owner.native_roles is not None and "review" not in owner.native_roles,
            "ordinary_hosted_review_configured_native_role")
    bindings = review_bindings(config, config_sha256)
    ports = tuple(bind_ordinary_stock_reviewer_port(
        b.route, enrollment=b, max_prompt_bytes=max_prompt_bytes,
    ) for b in bindings)
    routes = tuple(b.route for b in bindings)
    ids = {r.route_id for r in routes}
    require(all((r.workspace_id, r.project_id, r.repository)
                == (owner.workspace_id, owner.project_id, owner.repository) for r in routes)
            and not ids.intersection(r.route_id for r in owner.routes)
            and not ids.intersection(r.route_id for r, _ in base.hosted)
            and not ids.intersection(a.route.route_id for a in base.discovery.adapters),
            "ordinary_hosted_review_owner")
    enrolled = replace(owner, routes=(*owner.routes, *routes))
    stock_assessment = base.stock_assessment
    if stock_assessment is not None:
        require(stock_assessment.owner is owner, "ordinary_hosted_review_assessment_owner")
        stock_assessment = replace(stock_assessment, owner=enrolled)
    return replace(base, observe_owner=enrolled, ordinary_hosted_reviews=ports,
                   openrouter_catalogue=catalogue, stock_assessment=stock_assessment)


def render_review_unit(archive, archive_sha256, config, config_sha256):
    """Render only from the issuer-approved ordinary recipient and pinned archive."""
    review_bindings(config, config_sha256)
    pinned_sha(archive_sha256)
    require(type(archive) is str and _ARCHIVE.fullmatch(archive), "ordinary_hosted_review_archive")
    # Zipimport uses the same protected inode that was hashed, even if the
    # release path changes between startup and a module's first lazy import.
    bootstrap = (
        "import hashlib,os,runpy,stat,sys; "
        f"f=os.fdopen(os.open('{archive}',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb'); "
        "s=os.fstat(f.fileno()); "
        "(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022) or sys.exit(78); "
        f"hashlib.file_digest(f,'sha256').hexdigest()=='{archive_sha256}' or sys.exit(78); "
        "sys.path.insert(0,'/proc/self/fd/'+str(f.fileno())); "
        "runpy.run_module('uif.stokowski_ordinary_hosted_review_site',run_name='__main__')"
    )
    return f"""[Unit]
Description=UIF ordinary hosted review

[Service]
User=uif-review
Group=user
RuntimeDirectory=uif-ordinary-hosted/review
RuntimeDirectoryMode=0750
StateDirectory=uif-ordinary-hosted-completions/review
StateDirectoryMode=0700
UMask=0007
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
PrivateTmp=yes
CapabilityBoundingSet=
InaccessiblePaths=-/var/lib/uif-stokowski/native-core-workspaces
LoadCredentialEncrypted=openrouter-api-key:/etc/credstore.encrypted/{config["encrypted_credential"]}
Environment={_PIN_ENV}={config_sha256}
ExecStart=/usr/bin/python3 -I -B -S -c "{bootstrap}"
""".encode("ascii")


def main():
    try:
        require(len(sys.argv) == 1 and sys.flags.isolated and sys.flags.no_site
                and sys.dont_write_bytecode and os.getresuid() == (883, 883, 883),
                "ordinary_hosted_review_process")
        bindings = review_bindings(protected_record(_CONFIG), os.environ.get(_PIN_ENV))
        serve("review", ordinary=True, ordinary_enrollment=bindings)
    except (Hold, TypeError, ValueError, OSError, KeyError):
        sys.exit("Ordinary hosted reviewer could not verify its protected release input.")


if __name__ == "__main__":
    main()
