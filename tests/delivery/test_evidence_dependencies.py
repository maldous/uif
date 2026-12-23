import unittest
from copy import deepcopy
from dataclasses import FrozenInstanceError

from src.uif.evidence_dependencies import (
    EvidenceObservation,
    resolve_evidence_dependencies,
)


class TestEvidenceDependencies(unittest.TestCase):
    def test_observation_is_immutable(self):
        observation = EvidenceObservation(
            "r1", "s1", "alpha", True, (("a", "b"),)
        )

        with self.assertRaises(FrozenInstanceError):
            observation.scope = "beta"

    def test_verified_empty_observations(self):
        observations = [
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "alpha",
                "complete": True,
                "dependencies": [],
            }
        ]

        result = resolve_evidence_dependencies(
            "r1", "s1", observations, scope="alpha", limit=10
        )

        self.assertEqual(result["status"], "verified_empty")
        self.assertEqual(result["scope"], "alpha")
        self.assertEqual(result["direct"], [])
        self.assertEqual(result["reverse"], [])
        self.assertFalse(result["truncated"])

    def test_missing_observations(self):
        result = resolve_evidence_dependencies(
            "r1", "s1", [], scope="alpha", limit=10
        )

        self.assertEqual(result["status"], "missing")
        self.assertEqual(result["scope"], "alpha")
        self.assertEqual(result["direct"], [])
        self.assertEqual(result["reverse"], [])
        self.assertFalse(result["truncated"])

    def test_partial_observations(self):
        observations = [
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "alpha",
                "complete": False,
                "dependencies": [{"source": "x", "target": "y", "scope": "alpha"}],
            }
        ]

        result = resolve_evidence_dependencies(
            "r1", "s1", observations, scope="alpha", limit=10
        )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["direct"], [("x", "y")])
        self.assertEqual(result["reverse"], [("y", "x")])

    def test_stale_observations(self):
        observations = [
            {
                "source_revision": "r0",
                "snapshot": "s1",
                "scope": "alpha",
                "complete": True,
                "dependencies": [{"source": "x", "target": "y", "scope": "alpha"}],
            },
            {
                "source_revision": "r1",
                "snapshot": "s0",
                "scope": "alpha",
                "complete": True,
                "dependencies": [{"source": "a", "target": "b", "scope": "alpha"}],
            },
        ]

        result = resolve_evidence_dependencies(
            "r1", "s1", observations, scope="alpha", limit=10
        )

        self.assertEqual(result["status"], "stale")
        self.assertEqual(result["scope"], "alpha")
        self.assertEqual(result["direct"], [])
        self.assertEqual(result["reverse"], [])

    def test_stable_direct_reverse_results_and_deduplication(self):
        observations = [
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "alpha",
                "complete": True,
                "dependencies": [
                    {"source": "b", "target": "c", "scope": "alpha"},
                    {"source": "a", "target": "b", "scope": "alpha"},
                    {"source": "b", "target": "c", "scope": "alpha"},
                ],
            }
        ]

        result = resolve_evidence_dependencies(
            "r1", "s1", observations, scope="alpha", limit=10
        )

        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["direct"], [("a", "b"), ("b", "c")])
        self.assertEqual(result["reverse"], [("b", "a"), ("c", "b")])
        self.assertFalse(result["truncated"])

    def test_truncation_bounds_direct_and_reverse_results(self):
        observations = [
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "alpha",
                "complete": True,
                "dependencies": [
                    {"source": f"node{i:03d}", "target": f"target{i:03d}", "scope": "alpha"}
                    for i in range(12)
                ],
            }
        ]

        result = resolve_evidence_dependencies(
            "r1", "s1", observations, scope="alpha", limit=5
        )

        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["direct"]), 5)
        self.assertEqual(len(result["reverse"]), 5)
        self.assertEqual(result["direct"][0], ("node000", "target000"))
        self.assertEqual(result["reverse"][0], ("target000", "node000"))

    def test_scope_isolation_filters_observations_and_edges(self):
        observations = [
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "alpha",
                "complete": True,
                "dependencies": [
                    {"source": "a", "target": "b", "scope": "alpha"},
                    {"source": "leak", "target": "ignored", "scope": "beta"},
                ],
            },
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "beta",
                "complete": True,
                "dependencies": [{"source": "b", "target": "c", "scope": "beta"}],
            },
        ]

        result = resolve_evidence_dependencies(
            "r1", "s1", observations, scope="alpha", limit=10
        )

        self.assertEqual(result["scope"], "alpha")
        self.assertEqual(result["direct"], [("a", "b")])
        self.assertEqual(result["reverse"], [("b", "a")])

    def test_ambiguous_scope_without_explicit_scope(self):
        observations = [
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "alpha",
                "complete": True,
                "dependencies": [],
            },
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "beta",
                "complete": True,
                "dependencies": [],
            },
        ]

        result = resolve_evidence_dependencies("r1", "s1", observations)

        self.assertEqual(result["status"], "scope_ambiguous")
        self.assertIsNone(result["scope"])
        self.assertEqual(result["direct"], [])
        self.assertEqual(result["reverse"], [])

    def test_cycle_handling_does_not_expand_edges(self):
        observations = [
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "alpha",
                "complete": True,
                "dependencies": [
                    {"source": "a", "target": "b", "scope": "alpha"},
                    {"source": "b", "target": "a", "scope": "alpha"},
                ],
            }
        ]

        result = resolve_evidence_dependencies(
            "r1", "s1", observations, scope="alpha", limit=10
        )

        self.assertEqual(result["direct"], [("a", "b"), ("b", "a")])
        self.assertEqual(result["reverse"], [("a", "b"), ("b", "a")])

    def test_no_inferred_transitive_edges(self):
        observations = [
            {
                "source_revision": "r1",
                "snapshot": "s1",
                "scope": "alpha",
                "complete": True,
                "dependencies": [
                    {"source": "a", "target": "b", "scope": "alpha"},
                    {"source": "b", "target": "c", "scope": "alpha"},
                ],
            }
        ]

        result = resolve_evidence_dependencies(
            "r1", "s1", observations, scope="alpha", limit=10
        )

        self.assertEqual(result["direct"], [("a", "b"), ("b", "c")])
        self.assertNotIn(("a", "c"), result["direct"])
        self.assertNotIn(("c", "a"), result["reverse"])

    def test_mapping_inputs_are_not_mutated_and_results_are_detached(self):
        observation = {
            "source_revision": "r1",
            "snapshot": "s1",
            "scope": "alpha",
            "complete": True,
            "dependencies": [{"source": "a", "target": "b"}],
        }
        before = deepcopy(observation)
        result = resolve_evidence_dependencies("r1", "s1", observation)
        self.assertEqual(observation, before)
        observation["dependencies"][0]["target"] = "changed"
        self.assertEqual(result["direct"], [("a", "b")])

    def test_missing_or_malformed_edges_are_not_verified_empty(self):
        for dependencies in (None, "", {}, [None], [{"source": "a"}]):
            with self.subTest(dependencies=dependencies):
                result = resolve_evidence_dependencies(
                    "r1", "s1",
                    {"source_revision": "r1", "snapshot": "s1", "scope": "alpha",
                     "complete": True, "dependencies": dependencies},
                )
                self.assertEqual(result["status"], "partial")
                self.assertEqual(result["direct"], [])
        result = resolve_evidence_dependencies(
            "r1", "s1",
            {"source_revision": "r1", "snapshot": "s1", "scope": "alpha",
             "complete": True},
        )
        self.assertEqual(result["status"], "partial")

    def test_other_scopes_do_not_establish_staleness(self):
        result = resolve_evidence_dependencies(
            "r1", "s1",
            EvidenceObservation("old", "old", "beta", True, ()),
            scope="alpha",
        )
        self.assertEqual(result["status"], "missing")

    def test_exact_evidence_overrides_stale_but_not_partial_evidence(self):
        records = [
            EvidenceObservation("old", "s1", "alpha", True, (("x", "y"),)),
            EvidenceObservation("r1", "s1", "alpha", True, (("a", "b"),)),
        ]
        result = resolve_evidence_dependencies("r1", "s1", records)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["direct"], [("a", "b")])
        records.append(EvidenceObservation("r1", "s1", "alpha", False, ()))
        result = resolve_evidence_dependencies("r1", "s1", records)
        self.assertEqual(result["status"], "partial")

    def test_bounds_are_applied_after_dedup_and_independently_sorted(self):
        observation = EvidenceObservation(
            "r1", "s1", "alpha", True,
            (("a", "z"), ("b", "c"), ("a", "z")),
        )
        result = resolve_evidence_dependencies("r1", "s1", observation, limit=1)
        self.assertEqual(result["direct"], [("a", "z")])
        self.assertEqual(result["reverse"], [("c", "b")])
        self.assertTrue(result["truncated"])
        exact = resolve_evidence_dependencies("r1", "s1", observation, limit=2)
        self.assertFalse(exact["truncated"])
        zero = resolve_evidence_dependencies("r1", "s1", observation, limit=0)
        self.assertEqual(zero["direct"], [])
        self.assertEqual(zero["reverse"], [])
        self.assertTrue(zero["truncated"])
        self.assertEqual(zero["status"], "verified")
        reversed_input = EvidenceObservation(
            "r1", "s1", "alpha", True, tuple(reversed(observation.dependencies))
        )
        self.assertEqual(
            result,
            resolve_evidence_dependencies("r1", "s1", reversed_input, limit=1),
        )

    def test_default_bound_and_invalid_limits(self):
        observation = EvidenceObservation(
            "r1", "s1", "alpha", True,
            tuple((f"n{i:03d}", "target") for i in range(101)),
        )
        result = resolve_evidence_dependencies("r1", "s1", observation)
        self.assertEqual(len(result["direct"]), 100)
        self.assertEqual(len(result["reverse"]), 100)
        self.assertTrue(result["truncated"])
        for limit in (-1, True, 1.5, None):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                resolve_evidence_dependencies("r1", "s1", observation, limit=limit)

    def test_identity_is_required(self):
        for field in ("source_revision", "snapshot", "scope"):
            record = {"source_revision": "r1", "snapshot": "s1", "scope": "alpha",
                      "complete": True, "dependencies": []}
            del record[field]
            with self.subTest(field=field):
                result = resolve_evidence_dependencies("r1", "s1", record)
                self.assertEqual(result["status"], "missing")
        with self.assertRaises(ValueError):
            resolve_evidence_dependencies(None, "s1", [])
        with self.assertRaises(ValueError):
            EvidenceObservation("r1", "s1", "alpha", True, [["a", "b"]])


if __name__ == "__main__":
    unittest.main()
