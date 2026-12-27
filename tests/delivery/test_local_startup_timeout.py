"""The local gateway liveness check must not indefinitely retain a worker."""
from pathlib import Path
import shlex
import unittest


ENTRY = Path(__file__).resolve().parents[2] / "tools/delivery/local/entry"


class LocalStartupTimeoutTest(unittest.TestCase):
    def test_liveliness_request_has_bounded_connect_and_total_retry_time(self):
        command = next(
            line for line in ENTRY.read_text().splitlines()
            if line.startswith("curl ")
        )
        continuation = ENTRY.read_text().splitlines()
        start = continuation.index(command)
        command = " ".join(line.rstrip(" \\").strip() for line in continuation[start:start + 3])
        arguments = shlex.split(command)

        self.assertEqual(arguments[0], "curl")
        self.assertEqual(arguments[arguments.index("--connect-timeout") + 1], "2")
        self.assertEqual(arguments[arguments.index("--max-time") + 1], "5")
        self.assertEqual(arguments[arguments.index("--retry") + 1], "3")
        self.assertEqual(arguments[arguments.index("--retry-max-time") + 1], "15")
        self.assertIn("--retry-connrefused", arguments)
        self.assertIn("http://127.0.0.1:11434/health/liveliness", arguments)

    def test_entrypoint_is_valid_shell(self):
        import subprocess
        result = subprocess.run(["sh", "-n", str(ENTRY)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
