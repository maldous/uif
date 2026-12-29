import json
import unittest
from base64 import b64decode

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from uif.ops_guest import sign, verify


class GuestTests(unittest.TestCase):
    def test_approved_projection_only(self):
        key = Ed25519PrivateKey.generate()
        counts = dict(
            projects=4,
            completed=7,
            active=1,
            days=list(range(7)),
            raw="PRIVATE",
            provider="SECRET",
        )
        with self.assertRaises(PermissionError):
            sign(counts, key, approved=False, at=10, now=20)
        packet = sign(counts, key, approved=True, at=10, now=20)
        payload = b64decode(json.loads(packet)["payload"])
        self.assertNotIn(b"SECRET", payload)
        self.assertNotIn(b"PRIVATE", payload)
        self.assertEqual(
            verify(packet, key.public_key(), now=20)["days"], counts["days"]
        )
        with self.assertRaises(InvalidSignature):
            verify(packet, Ed25519PrivateKey.generate().public_key(), now=20)
        for now in (9, 310, 311):
            with self.assertRaises(ValueError):
                verify(packet, key.public_key(), now=now)
        for invalid in (True, -1, 1.2, "SECRET", ["PRIVATE"], 10**8):
            with self.assertRaises(ValueError):
                sign(dict(counts, active=invalid), key, approved=True, at=10, now=20)
