"""Check the enrolled Control and Native bindings for local retirement."""

from .handoff_store import Hold, require
from .stokowski_cloudflare.ordinary_foo_control_host_binding import _material as _control_material
from .stokowski_cloudflare.ordinary_foo_native_host_binding import (
    _SCHEMA as _NATIVE_SCHEMA, _material as _native_material,
)
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration


def validate_retirement_material(*, config, control, native, authority_endpoint):
    """Use the deployed host parsers on the independently pinned records."""
    require(type(config) is FooNormalOwnerConfiguration and type(control) is dict
            and type(native) is dict and native.get('schema') == _NATIVE_SCHEMA,
            'foo_retirement_material_shape')
    try:
        enrolled_control = _control_material(control)
        enrolled_native, control_completion, source_records = _native_material(native)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise Hold('foo_retirement_material_shape') from error

    require(type(authority_endpoint) is OwnerEndpoint and authority_endpoint.uid == 0
            and enrolled_control.local_authority_endpoint == authority_endpoint
            and enrolled_control.local_authority_directory_uid == 0,
            'foo_retirement_material_authority')
    expected = (config.installation_sha256, config.release_sha256,
                config.control_endpoint.uid, config.native_workspace_endpoint.uid, config.workspace_root)
    for material in (enrolled_control, enrolled_native):
        require((material.installation_sha256, material.release_binding_sha256,
                 material.control_uid, material.native_uid, material.workspace_roots.get('UIF')) == expected,
                'foo_retirement_material_binding')
    require(enrolled_control.native_workspace_endpoint == config.native_workspace_endpoint
            and control_completion == config.control_endpoint, 'foo_retirement_material_socket')
    return enrolled_control, enrolled_native, source_records
