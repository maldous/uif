"""Exact protected owner packets for the selected normal delivery edition.

No registration endpoint or default approval. The authorized installer keeps
the existing root custody and independently selected original request hashes.
Unlisted issues, routes, bodies and callers keep their existing refusals.
"""
import hashlib
import json
import os
from pathlib import Path
import stat

POLICY = Path('/var/lib/uif-local-authority-candidate/normal-delivery-originals.json')
ROLES = {
    '/v1/ordinary/delivery/initial-original': frozenset({983}),
    '/v1/ordinary/delivery/original': frozenset({983}),
    '/v1/ordinary/delivery/current': frozenset({983}),
    '/v1/ordinary/delivery/read': frozenset({1000}),
    '/v1/grant': frozenset({983}),
    '/v1/claim': frozenset({1000}),
    '/v1/claim/observe': frozenset({1000}),
    '/v1/ordinary/delivery/continue': frozenset({983}),
    '/v1/transition/original': frozenset({983, 1000}),
    '/v1/claim/attempt': frozenset({1000}),
    '/v1/review/bind': frozenset({983}),
    '/v1/review/read': frozenset({1000}),
    '/v1/attempt/attest': frozenset({983}),
}

def pinned_normal_delivery_original(path, uid, data, *, policy=POLICY):
    if uid not in ROLES.get(path, ()):
        return False
    try:
        fd = os.open(policy, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            meta = os.fstat(stream.fileno())
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_nlink != 1
                    or stat.S_IMODE(meta.st_mode) != 0o600 or not 0 < meta.st_size <= 65536):
                return False
            packet = json.loads(stream.read(65537))
        if (type(packet) is not dict or set(packet) != {'schema', 'issue', 'original_sha256'}
                or packet['schema'] != 'uif.foo-normal-delivery-originals/1'
                or type(packet['issue']) is not str or len(packet['issue']) != 36
                or type(packet['original_sha256']) is not dict
                or set(packet['original_sha256']) - set(ROLES)):
            return False
        pins = packet['original_sha256'].get(path)
        if type(pins) is not list or not 0 < len(pins) <= 32:
            return False
        if hashlib.sha256(data).hexdigest() not in pins:
            return False
        request = json.loads(data)
        if path == '/v1/ordinary/delivery/continue':
            scope, source = request['grant']['scope'], request['grant']['source']
            return (scope['key']['issue_id'] == packet['issue']
                and scope['repository_id'] == '1447590493'
                and scope['key']['project_id'] == 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
                and source['repository'] == 'maldous/uif' and source['branch'] == 'develop')
        return True
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False

def normal_delivery_standing(envelope):
    value = envelope.get('normal_delivery')
    return (type(value) is dict and set(value) == {'schema','installation_sha256','release_sha256',
            'native_session','control_session'}
        and value['schema'] == 'uif.foo-normal-delivery-standing/1'
        and all(type(value[k]) is str and len(value[k]) == 64
                and all(c in '0123456789abcdef' for c in value[k])
                for k in ('installation_sha256','release_sha256'))
        and type(value['native_session']) is str and type(value['control_session']) is str
        and value['native_session'] != value['control_session'])
