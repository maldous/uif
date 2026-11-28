"""Render a fixed create-only maintenance action; never install or select a runtime."""
from hashlib import sha256
from pathlib import PurePosixPath
import re

from render_normal_install_receiver import SOURCE_MODULES, render_normal_install_receiver


DESTINATION = '/var/lib/uif-stokowski/idle-upgrade/normal-install-v1'
RECEIVER = 'private_windmill_normal_install_receiver.py'
ARTIFACTS = ('bundle.tar', 'selection.json', '90-uif-commissioned-normal.conf')


def render_normal_installer_provisioner(*, input_directory, provisioning_original_id,
                                       sources, selection_original_sha256, artifact_sha256):
    """Bind independently supplied owner pins into one reviewed maintenance action.

    Rendering supplies no original, package approval, root privilege or invocation.
    The carrier verifies these rendered bytes before executing them with -I -S -B.
    """
    def pin(value):
        return type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value)
    path = PurePosixPath(input_directory) if type(input_directory) is str else None
    if (path is None or not path.is_absolute() or str(path) != input_directory
            or any(part in ('.', '..') for part in path.parts) or str(path) in ('/', DESTINATION)
            or not pin(provisioning_original_id) or not pin(selection_original_sha256)
            or type(artifact_sha256) is not dict or artifact_sha256.keys() != set(ARTIFACTS)
            or not all(pin(value) for value in artifact_sha256.values())):
        raise ValueError('expected fixed custody path and independent provisioning/owner/artifact pins')
    receiver = render_normal_install_receiver(sources, selection_original_sha256)
    expected = {name+'.py':sha256(sources[name]).hexdigest() for name in SOURCE_MODULES}
    expected.update(artifact_sha256)
    expected['selection-original.json'] = selection_original_sha256
    expected[RECEIVER] = sha256(receiver).hexdigest()
    header = ('#!/usr/bin/python3.12 -ISB\n'
        '"""Digest-bound root provisioning only; no installer, selector or service invocation."""\n'
        f'INPUT = {input_directory!r}\nDESTINATION = {DESTINATION!r}\n'
        f'PROVISIONING_ORIGINAL = {provisioning_original_id!r}\n'
        f'SELECTION_ORIGINAL_SHA256 = {selection_original_sha256!r}\n'
        f'SOURCE_MODULES = {SOURCE_MODULES!r}\nRECEIVER = {RECEIVER!r}\n'
        f'RECEIVER_BYTES = {receiver!r}\nEXPECTED = {dict(sorted(expected.items()))!r}\n')
    rendered = (header + _ACTION).encode()
    compile(rendered, 'normal_installer_provisioner.py', 'exec', dont_inherit=True)
    return rendered


_ACTION = r'''
import sys

if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
    raise PermissionError('expected isolated provisioning flags -I -S -B')

from contextlib import contextmanager
import ctypes
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import ModuleType

ROOT_UID = 0
MAX_SOURCE = 128_000
MAX_ARCHIVE = 192 * 1024 * 1024
INTENT = '.normal-install-v1.provision-intent.json'
RECEIPT = '.normal-install-v1.provision-receipt.json'


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)+'\n').encode()


def identity(info):
    return (info.st_dev,info.st_ino,info.st_uid,info.st_mode,info.st_nlink,
            info.st_size,info.st_mtime_ns,info.st_ctime_ns)


@contextmanager
def directory(path, *, protected):
    path = Path(path)
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        for part in path.parts[1:]:
            if protected:
                info = os.fstat(fd)
                if info.st_uid != ROOT_UID or info.st_mode & 0o022:
                    raise PermissionError('unprotected provisioning ancestor')
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = child
        if protected:
            info = os.fstat(fd)
            if info.st_uid != ROOT_UID or info.st_mode & 0o022:
                raise PermissionError('unprotected provisioning directory')
        yield fd
    finally:
        os.close(fd)


def read_at(fd, name, maximum, *, protected=False, pin=None):
    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
    with os.fdopen(handle, 'rb') as stream:
        before = os.fstat(stream.fileno())
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or not 0 < before.st_size <= maximum or protected and
                (before.st_uid != ROOT_UID or before.st_mode & 0o022)):
            raise PermissionError('unqualified provisioning member')
        raw = stream.read(before.st_size + 1)
        if (len(raw) != before.st_size or identity(before) != identity(os.fstat(stream.fileno()))
                or identity(before) != identity(os.stat(name, dir_fd=fd, follow_symlinks=False))):
            raise PermissionError('provisioning member changed during read')
    if pin is not None and sha256(raw).hexdigest() != pin:
        raise PermissionError('provisioning member differs from reviewed pin')
    return raw


def publish(fd, source, target):
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = (ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(source), fd, os.fsencode(target), 1):
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number), target)
    os.fsync(fd)


def publish_record(fd, parent, name, raw):
    with TemporaryDirectory(prefix='.normal-provision-record-', dir=parent) as scratch:
        source = Path(scratch)/'record'
        with source.open('xb') as output:
            output.write(raw);output.flush();os.fchmod(output.fileno(),0o444);os.fsync(output.fileno())
        publish(fd, source, name)


def load_sources(values):
    loaded = {}
    for name in SOURCE_MODULES:
        module = ModuleType(name)
        module.__file__ = str(Path(DESTINATION)/(name+'.py'))
        sys.modules[name] = loaded[name] = module
        exec(compile(values[name+'.py'],module.__file__,'exec',dont_inherit=True),module.__dict__)
    return loaded


def validate_inputs(values):
    modules = load_sources(values)
    transaction = modules['commit_commissioned_normal_selection']
    original = transaction.decode_selection_original(values['selection-original.json'],SELECTION_ORIGINAL_SHA256)
    if original.operation_id == PROVISIONING_ORIGINAL or original.staged.operation_id == PROVISIONING_ORIGINAL:
        raise ValueError('provisioning original must be distinct from application originals')
    if (original.staged.archive_sha256 != EXPECTED['bundle.tar']
            or original.approved_normal_selector_sha256 != EXPECTED['selection.json']
            or original.approved_normal_dropin_sha256 != EXPECTED['90-uif-commissioned-normal.conf']):
        raise ValueError('canonical owner original names a different reviewed package')
    transaction._validated_target(original,values['selection.json'],values['90-uif-commissioned-normal.conf'])
    modules['stage_commissioned_normal_runtime']._members(values['bundle.tar'],original.staged)
    # Validation ends here: never invoke the installer or selection transaction.


def verify_destination(parent_fd, leaf):
    fd = os.open(leaf,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent_fd)
    try:
        info = os.fstat(fd)
        if info.st_uid != ROOT_UID or info.st_mode & 0o022 or set(os.listdir(fd)) != set(EXPECTED):
            raise PermissionError('provisioned installer closure or custody differs')
        for name,pin in EXPECTED.items():
            read_at(fd,name,MAX_ARCHIVE if name=='bundle.tar' else MAX_SOURCE,protected=True,pin=pin)
        named = os.stat(leaf,dir_fd=parent_fd,follow_symlinks=False)
        if (info.st_dev,info.st_ino,info.st_uid,info.st_mode) != (named.st_dev,named.st_ino,named.st_uid,named.st_mode):
            raise PermissionError('provisioned installer directory changed')
    finally:
        os.close(fd)


def main():
    if sys.argv[1:] or os.getresuid() != (ROOT_UID,ROOT_UID,ROOT_UID):
        raise PermissionError('expected fixed root provisioning action with no arguments')
    target = Path(DESTINATION)
    parent,leaf = target.parent,target.name
    intent = encode({'schema':'uif.normal-installer-provisioning/1','operation_id':PROVISIONING_ORIGINAL,
        'destination':DESTINATION,'selection_original_sha256':SELECTION_ORIGINAL_SHA256,'members':EXPECTED})
    receipt = encode({'schema':'uif.normal-installer-provisioned/1','operation_id':PROVISIONING_ORIGINAL,
        'destination':DESTINATION,'intent_sha256':sha256(intent).hexdigest(),
        'members_sha256':sha256(encode(EXPECTED)).hexdigest(),'status':'provisioned_not_selected'})
    with directory(parent,protected=True) as fd:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        def prior(name):
            try:return read_at(fd,name,MAX_SOURCE,protected=True)
            except FileNotFoundError:return None
        old,done = prior(INTENT),prior(RECEIPT)
        try:os.stat(leaf,dir_fd=fd,follow_symlinks=False);exists=True
        except FileNotFoundError:exists=False
        if (old not in (None,intent) or done not in (None,receipt)
                or old is None and (exists or done is not None) or done is not None and not exists):
            raise RuntimeError('provisioning original requires reconciliation')
        if not exists:
            with directory(INPUT,protected=False) as incoming:
                values = {name:read_at(incoming,name,MAX_ARCHIVE if name=='bundle.tar' else MAX_SOURCE,pin=pin)
                          for name,pin in EXPECTED.items() if name != RECEIVER}
            values[RECEIVER] = RECEIVER_BYTES
            validate_inputs(values)
            if old is None:publish_record(fd,parent,INTENT,intent)
            with TemporaryDirectory(prefix='.normal-installer-pending-',dir=parent) as scratch:
                candidate = Path(scratch)/'closure';candidate.mkdir(mode=0o700)
                for name,raw in values.items():
                    with (candidate/name).open('xb') as output:
                        output.write(raw);output.flush();os.fchmod(output.fileno(),0o444);os.fsync(output.fileno())
                inner = os.open(candidate,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                try:os.fsync(inner)
                finally:os.close(inner)
                publish(fd,candidate,leaf)
        verify_destination(fd,leaf)
        if done is None:publish_record(fd,parent,RECEIPT,receipt)
    return json.loads(receipt)


if __name__ == '__main__':
    sys.stdout.write(json.dumps(main(),sort_keys=True,separators=(',',':'))+'\n')
'''
