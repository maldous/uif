"""Render the Author settlement addition against exact deployed receiver bytes."""
import argparse
from hashlib import sha256
from pathlib import Path
import re


def render(raw, previous_sha, release_sha):
    if (sha256(raw).hexdigest() != previous_sha
            or re.fullmatch(r'[0-9a-f]{64}', release_sha) is None):
        raise ValueError('author receiver preimage or release pin')
    source = raw.decode()

    def before(marker, addition, count=1):
        nonlocal source
        if source.count(marker) != count:
            raise ValueError('author receiver anchor changed')
        source = source.replace(marker, addition + marker)

    def replace(old, new, count=1):
        nonlocal source
        if source.count(old) != count:
            raise ValueError('author receiver anchor changed')
        source = source.replace(old, new)

    before('ASSESS_REGISTER = ', '''from foo_author_settlement_pins import ATTEST as AUTHOR_ATTEST, REGISTER as AUTHOR_REGISTER
from foo_author_settlement_pins import SCHEMA as AUTHOR_SETTLEMENT
''')
    replace('ASSESS_ATTEST,ASSESS_REGISTER} and path', 'ASSESS_ATTEST,ASSESS_REGISTER,AUTHOR_ATTEST,AUTHOR_REGISTER} and path')
    replace('if path == ASSESS_REGISTER:',
            'if path in (ASSESS_REGISTER,AUTHOR_REGISTER):', 2)
    replace('prepared_pin=assess_pins.prepare(data,uid=self.server.caller_uid,',
            'pins = author_pins if path == AUTHOR_REGISTER else assess_pins\n'
            '                    prepared_pin=pins.prepare(data,uid=self.server.caller_uid,')
    replace("('/v1/completion/read','/v1/release',ASSESS_ATTEST):",
            "('/v1/completion/read','/v1/release',ASSESS_ATTEST,AUTHOR_ATTEST):")
    replace('or assess_pins.lookup(path, self.server.caller_uid, data, self.server.role_session))',
            'or assess_pins.lookup(path, self.server.caller_uid, data, self.server.role_session)\n'
            '                            or author_pins.lookup(path, self.server.caller_uid, data, self.server.role_session))', 2)
    # The registration pin is reached only from the current Control PID. Keep
    # checking that same PID for Author's effect and Control receipt read.
    before("            if path == '/v1/native/assignment/read'",
           """            if path == AUTHOR_ATTEST or (settlement is not None
                    and settlement.get('schema') == AUTHOR_SETTLEMENT and self.server.caller_uid == 983):
                try:
                    if (struct.unpack('3i',self.request.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[0]
                            != service_pid('uif1348-control.service')):
                        return self.fail(403,'author_settlement_peer')
                except (OSError,ValueError,subprocess.SubprocessError):
                    return self.fail(403,'author_settlement_peer')
""")
    replace("pin=assess_pins.publish(prepared_pin,\n                        observe_claim=lambda doc:native_read('/v1/claim/read',doc),\n"
            "                        observe_no_write=lambda doc:native_read('/v1/claim/no-write',doc))",
            "observe_claim=lambda doc:native_read('/v1/claim/read',doc)\n"
            "                    pin=(author_pins.publish(prepared_pin,observe_claim=observe_claim)\n"
            "                         if path == AUTHOR_REGISTER else assess_pins.publish(prepared_pin,\n"
            "                             observe_claim=observe_claim,\n"
            "                             observe_no_write=lambda doc:native_read('/v1/claim/no-write',doc)))")
    replace("settlement['schema'] == ASSESS_SETTLEMENT", "settlement['schema'] in (ASSESS_SETTLEMENT, AUTHOR_SETTLEMENT)")
    replace("(ASSESS_ATTEST, '/v1/transition/original')", "(ASSESS_ATTEST, AUTHOR_ATTEST, '/v1/transition/original')")
    before("    lock_fd=os.open", '''    from dataclasses import asdict
    from foo_author_settlement_pins import AuthorSettlementPins
    from uif.stokowski_cloudflare.author_terminal_transport import bind_native_author_observation_client
    author_index=state_dir/'author-original-pins'
    author_index.mkdir(mode=0o700,exist_ok=True)
    strict_dir(author_index,0o700)
    observe_author=bind_native_author_observation_client(
        endpoint=Path('/run/uif-1348-7cf1f8ae/native/author-original-root.sock'), caller_uid=0,
        native_pid=lambda:service_pid('stokowski-foo.service'), release_sha256='__AUTHOR_RELEASE__')
    def read_author_pin(attempt, original):
        evidence=observe_author(attempt, original)
        return None if evidence is None else asdict(evidence)
    author_pins=AuthorSettlementPins(author_index,native_uid=roles['native']['uid'],
        control_uid=roles['control']['uid'],native_session=peers[roles['native']['peer']]['session_id'],
        control_session=peers[roles['control']['peer']]['session_id'],realm=SETTLEMENT_REALM,
        read_retained_native=read_author_pin)
'''.replace('__AUTHOR_RELEASE__', release_sha))
    return source


def main():
    p=argparse.ArgumentParser()
    p.add_argument('preimage',type=Path)
    p.add_argument('preimage_sha')
    p.add_argument('release_sha')
    p.add_argument('output',type=Path)
    a=p.parse_args()
    result=render(a.preimage.read_bytes(),a.preimage_sha,a.release_sha)
    compile(result,str(a.output),'exec')
    with a.output.open('x') as output:
        output.write(result)


if __name__ == '__main__':
    main()
