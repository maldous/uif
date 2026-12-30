"""A startup witness is rebound to the real successor, including on rollback."""

from hashlib import sha256
import json
import unittest

from uif.ops_binding import render_sampler


def digest(value):
    return sha256(value).hexdigest()


def target(release, start):
    return dict(repository="example/coordinator", branch="develop", revision=release * 40,
                artifact=digest(release.encode()), deployment="foo-" + digest(start.encode()))


def sampler(identity, observer, pid, unit):
    # Exercise non-ASCII text before a binding, CRLF, and coincident numbers.
    return (
        "# read-only health sample\r\n"
        f"PIN = '{digest(observer)}'\r\n"
        f"TARGET = {identity!r}  # reader\r\n"
        f"UNIT = '{unit}'\r\n"
        f"props = dict(label='libéré', MainPID='{pid}')\r\n"
        "timeout = 1234\r\n"
        "raise AssertionError('must never execute')\r\n"
    ).encode()


class SamplerBindingTests(unittest.TestCase):
    def setUp(self):
        self.before = target("a", "old")
        self.after = target("b", "new")
        self.unit = digest(b"same unit")
        self.template = sampler(self.before, b"prior", 1234, self.unit)
        self.inputs = dict(
            expected_sha256=digest(self.template),
            previous=json.loads(json.dumps(self.before, sort_keys=True)),
            desired=json.loads(json.dumps(self.after, sort_keys=True)),
            previous_observer=b"prior", desired_observer=b"next",
            previous_pid=1234, desired_pid=4321, unit_sha256=self.unit,
        )

    def test_file_order_and_private_json_order_are_independent_in_both_directions(self):
        self.assertNotEqual(list(self.before), list(self.inputs["previous"]))
        rebased = render_sampler(self.template, **self.inputs)
        self.assertEqual(rebased, sampler(self.after, b"next", 4321, self.unit))
        restored = target("a", "actual rollback")
        inverse = render_sampler(
            rebased, expected_sha256=digest(rebased), previous=self.after, desired=restored,
            previous_observer=b"next", desired_observer=b"observed rollback",
            previous_pid=4321, desired_pid=1234, unit_sha256=self.unit,
        )
        self.assertEqual(inverse, sampler(restored, b"observed rollback", 1234, self.unit))
        self.assertNotEqual(inverse, self.template)

    def test_same_release_restart_uses_fresh_deployment_and_pin(self):
        actual = target("a", "new invocation")
        result = render_sampler(self.template, **dict(self.inputs, desired=actual))
        self.assertEqual(result, sampler(actual, b"next", 4321, self.unit))

    def test_stale_or_different_identity_is_rejected(self):
        for overrides in (
            dict(expected_sha256="0" * 64), dict(unit_sha256="0" * 64),
            dict(previous_pid=2), dict(previous_observer=b"other"),
            dict(previous=self.after), dict(desired=self.before),
            dict(desired=dict(self.before, deployment=self.after["deployment"], artifact="2"*64)),
            dict(desired=dict(self.after, repository="example/different")),
            dict(desired=dict(self.after, branch="main")), dict(desired_pid=True),
            dict(desired=dict(self.after, deployment="foo-other")),
            dict(desired=dict(self.after, authority=True)), dict(desired_observer=b"prior"),
            dict(desired=dict(self.after, revision="C" * 40)),
            dict(previous=dict(self.before, revision=7)), dict(desired={}),
        ):
            with self.subTest(fields=sorted(overrides)), self.assertRaises(ValueError):
                render_sampler(self.template, **(self.inputs | overrides))

    def test_missing_ambiguous_or_computed_slots_are_refused_even_if_file_hash_matches(self):
        bad = (
            self.template + b"TARGET = {}\n",
            self.template + b"if False:\n    PIN = 'other'\n",
            self.template + b"UNIT = 'other'\n",
            self.template + b"also = dict(MainPID='1234')\n",
            self.template.replace(b"TARGET = {", b"TARGET = {'branch':'develop',"),
            self.template.replace(b"TARGET = {", b"TARGET = {**{},"),
            self.template.replace(b"TARGET = ", b"TARGET = copy = "),
            self.template.replace(b"MainPID='1234'", b"MainPID=str(1234)"),
            self.template.replace(b"MainPID", b"OldPID"),
            self.template.replace(b"'branch':", b"'other':"),
            self.template.replace(b"PIN = ", b"if True:\n  PIN = "),
            self.template.replace(b"UNIT = ", b"UNIT: str = "),
            b"\xff", b"incomplete(", b"",
        )
        for index, content in enumerate(bad):
            with self.subTest(index=index), self.assertRaises(ValueError):
                render_sampler(content, **dict(self.inputs, expected_sha256=digest(content)))
