from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_actor_choice_store import (
    bind_actor_choice_reader, decode_actor_choice, default_actor_choice, next_actor_choice,
)


class ActorChoiceStoreTests(unittest.TestCase):
    def setUp(self):
        self.installation = '1' * 64
        self.projects = ('UIF', 'OffMenu')
        self.defaults = {'UIF': 'foo', 'OffMenu': 'foo'}
        self.first = {'schema': 'uif.ordinary-actor-choice/1',
                      'installation_sha256': self.installation, 'generation': 1,
                      'choices': {'UIF': 'both', 'OffMenu': 'morgan'}}
        self.second = deepcopy(self.first)
        self.second['generation'] = 2
        self.second['choices']['UIF'] = 'foo'

    def advance(self, current, incoming, **extra):
        args = dict(
            expected_current_sha256=digest(current) if current else None,
            reviewed_sha256=digest(incoming), installation_sha256=self.installation,
            projects=self.projects)
        return next_actor_choice(current, incoming, **(args | extra))

    def test_generation_cas_replay_and_conflict_are_independent_of_issue_approval(self):
        self.assertEqual(self.advance(None, self.first), self.first)
        self.assertEqual(self.advance(self.first, self.first), self.first)
        self.assertEqual(self.advance(self.first, self.second), self.second)
        with self.assertRaisesRegex(Hold, 'generation_conflict'):
            self.advance(self.second, self.first)
        with self.assertRaisesRegex(Hold, 'generation_conflict'):
            self.advance(self.first, self.second, expected_current_sha256='9' * 64)

    def test_reader_uses_fixed_default_only_when_optional_revision_is_absent(self):
        with patch('uif.stokowski_cloudflare.ordinary_actor_choice_store.protected_record',
                   side_effect=FileNotFoundError):
            read = bind_actor_choice_reader(snapshot_path=Path('/protected/actors.json'),
                installation_sha256=self.installation, projects=self.projects, defaults=self.defaults)
            selected = read()
        self.assertEqual(selected.generation, 0)
        self.assertEqual(selected.choices, self.defaults)
        self.assertEqual(selected, default_actor_choice(installation_sha256=self.installation,
                         projects=self.projects, choices=self.defaults))

    def test_reader_refuses_incomplete_or_wrong_installation_revision(self):
        with self.assertRaisesRegex(Hold, 'choice_shape'):
            decode_actor_choice({**self.first, 'choices': {'UIF': 'foo'}},
                installation_sha256=self.installation, projects=self.projects)
        with self.assertRaisesRegex(Hold, 'choice_shape'):
            decode_actor_choice({**self.first, 'installation_sha256': '2' * 64},
                installation_sha256=self.installation, projects=self.projects)
