"""Derive a typed-review helper broker from its exact protected legacy source."""
import argparse
from hashlib import sha256
from pathlib import Path


PIN = '692a8297c2d38276655391aabd327d4cfe40b9b1258c30ce48bed1088b00cc0a'

OLD = '''        if name == "neutral":
            _dir(root, role["execution_uid"], 0o022)
            runner = _dir(_path(role["runner_control"]), role["runner_uid"], 0o077)
            if (_overlap(runner, root) or _overlap(runner, control)
                    or runner.stat().st_gid != role["runner_gid"]
                    or any(type(role[field]) is not int or role[field] <= 0
                           for field in ("execution_uid", "runner_uid", "runner_gid", "timeout_seconds"))
                    or role["runner_uid"] in {item["uid"] for item in roles.values()}
                    or role["runner_gid"] in {item["gid"] for item in roles.values()}
                    or any(type(role[field]) is not int or role[field] < 0
                           for field in ("memory_reserve_bytes", "disk_reserve_bytes"))
                    or any(not _sha(role[pin]) for pin in ("registration_sha256", "policy_fingerprint",
                               "descriptor_sha256", "runner_sha256", "capacity_policy_sha256"))):
                raise LaunchHold("neutral_launch_registration")
        else:
            _dir(root, 0, 0o022)
        for parent in root.parents:
            owner = parent.lstat().st_uid
            if name != "neutral" or owner != role["execution_uid"]:
                owner = 0
            _dir(parent, owner, 0o022)
'''

NEW = '''        if name == "neutral":
            # Typed review cannot execute a neutral request.  Preserve the
            # neutral record's static identity/pin checks, but do not make a
            # separate neutral runtime's mutable operational custody a
            # prerequisite for an authenticated review observation.
            if not typed_only:
                _dir(root, role["execution_uid"], 0o022)
                runner = _dir(_path(role["runner_control"]), role["runner_uid"], 0o077)
                if (_overlap(runner, root) or _overlap(runner, control)
                        or runner.stat().st_gid != role["runner_gid"]
                        or any(type(role[field]) is not int or role[field] <= 0
                               for field in ("execution_uid", "runner_uid", "runner_gid", "timeout_seconds"))
                        or role["runner_uid"] in {item["uid"] for item in roles.values()}
                        or role["runner_gid"] in {item["gid"] for item in roles.values()}
                        or any(type(role[field]) is not int or role[field] < 0
                               for field in ("memory_reserve_bytes", "disk_reserve_bytes"))
                        or any(not _sha(role[pin]) for pin in ("registration_sha256", "policy_fingerprint",
                                   "descriptor_sha256", "runner_sha256", "capacity_policy_sha256"))):
                    raise LaunchHold("neutral_launch_registration")
            elif (any(type(role[field]) is not int or role[field] <= 0
                      for field in ("execution_uid", "runner_uid", "runner_gid", "timeout_seconds"))
                  or role["runner_uid"] in {item["uid"] for item in roles.values()}
                  or role["runner_gid"] in {item["gid"] for item in roles.values()}
                  or any(type(role[field]) is not int or role[field] < 0
                         for field in ("memory_reserve_bytes", "disk_reserve_bytes"))
                  or any(not _sha(role[pin]) for pin in ("registration_sha256", "policy_fingerprint",
                             "descriptor_sha256", "runner_sha256", "capacity_policy_sha256"))):
                raise LaunchHold("neutral_launch_registration")
        else:
            _dir(root, 0, 0o022)
        if name != "neutral" or not typed_only:
            for parent in root.parents:
                owner = parent.lstat().st_uid
                if name != "neutral" or owner != role["execution_uid"]:
                    owner = 0
                _dir(parent, owner, 0o022)
'''


def transform(raw):
    if sha256(raw).hexdigest() != PIN:
        raise ValueError('unexpected typed review broker source pin')
    text = raw.decode()
    if text.count(OLD) != 1:
        raise ValueError('unexpected typed review broker anchor')
    return text.replace(OLD, NEW).encode()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    out = transform(args.input.read_bytes())
    with args.output.open('xb') as stream:
        stream.write(out)
    print(sha256(out).hexdigest())


if __name__ == '__main__':
    main()
