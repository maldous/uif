"""Composition for the pinned role launchers during an isolated Foo replacement.

Only the local installer supplies ports. Nothing here issues a stop, creates
a successor admission, or converts old owner data to a new observation.
"""
from dataclasses import dataclass
from collections.abc import Callable

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_cutover import HeldOverlayIntent
from .stokowski_foo_held_transport import HeldNativePort, HeldReadBinding
from .stokowski_foo_production_readbacks import bind_foo_live_destination_observer
from .stokowski_foo_writer_barrier import DeferredSuccessor, SuccessorSendReadback


@dataclass(frozen=True)
class IsolatedRoleLaunch:
    """Per-process inputs from the reviewed wrapper, never from the incoming job."""

    binding: HeldReadBinding
    intent: HeldOverlayIntent
    manifest_sha256: str
    projects: tuple[str, ...]
    read_successor: Callable
    verify_writer_scope: Callable
    resume: object = None

    def __post_init__(self):
        b = self.binding
        pinned_sha(self.manifest_sha256)
        require(type(b) is HeldReadBinding and type(self.intent) is HeldOverlayIntent
                and type(self.projects) is tuple and len(self.projects) == 6
                and self.projects == tuple(sorted(set(self.projects))) and 'UIF' in self.projects
                and callable(self.read_successor) and callable(self.verify_writer_scope)
                and self.read_successor != self.verify_writer_scope,
                'foo_isolation_role_enrollment')
        self._check()

    def _check(self):
        b, intent = self.binding, self.intent
        row = protected_record(b.path)
        direction = row.get('isolated_direction')
        require(direction in ('forward', 'rollback') and digest(row) == b.pin == digest(b.row)
                and row['operation_sha256'] == intent.operation_sha256
                and row['installation_sha256'] == intent.installation_sha256
                and row['release_sha256'] == (intent.successor_release_sha256 if direction == 'forward'
                                              else intent.inverse_release)
                and b.barrier.sealed(intent, self.manifest_sha256), 'foo_isolation_role_changed')
        return direction

    def _deferred(self):
        b, intent = self.binding, self.intent
        if self._check() == 'rollback':
            return None
        selection = pinned_sha(b.row['selection_sha256'])

        def readers():
            observe = bind_foo_live_destination_observer(b.destination)

            def verify():
                return self._check() == 'forward' and self.verify_writer_scope() is True

            def current():
                require(verify(), 'foo_isolation_role_scope')
                identity, argv, entry = observe(b.destination)
                value = self.read_successor()
                selected = protected_record(b.destination.selection_path)
                require(type(value) is SuccessorSendReadback and value.identity == identity
                        and selected['launcher_sha256'] == entry and digest(selected) == selection
                        and selected['release_sha256'] == intent.successor_release_sha256
                        and selected['mode'] == 'normal' and selected['unit'] == b.units[0]
                        and observe(b.destination) == (identity, argv, entry) and verify(),
                        'foo_isolation_role_selection')
                return value
            return current, verify

        return DeferredSuccessor(b.barrier, intent, self.manifest_sha256, selection, self.projects, readers)

    def native(self, *, profile_path, profile_sha256, read_custody, resume_handoff=None):
        from .stokowski_foo_configured_normal_launcher import bind_configured_normal_launcher
        if self.resume is not None:
            require(resume_handoff is None, 'foo_isolation_role_resume_override')
            resume_handoff = self.resume
        if resume_handoff is not None:
            from .stokowski_foo_held_loop import NativeResumeHandoff
            require(type(resume_handoff) is NativeResumeHandoff and self._check() == 'forward'
                    and self.binding.row.get('schema') == 'uif.foo-isolated-readers/3'
                    and resume_handoff.intent == self.intent
                    and resume_handoff.manifest_sha256 == self.manifest_sha256
                    and resume_handoff.projects == self.projects
                    and resume_handoff.binding_sha256 == self.binding.pin,
                    'foo_isolation_role_resume')
        return bind_configured_normal_launcher(profile_path=profile_path, profile_sha256=profile_sha256,
            held_native=HeldNativePort(self.binding, read_custody=read_custody, resume_handoff=resume_handoff),
            successor_writer=self._deferred())

    def probe(self, entry):
        if self.resume is not None:
            require(self._check() == 'forward' and self.binding.row.get('schema') == 'uif.foo-isolated-readers/3',
                    'foo_isolation_role_resume')
            with self.resume as ready:
                require(ready() is True,'foo_isolation_probe_listener')
                return entry(held_binding=self.binding, successor_writer=self._deferred())
        return entry(held_binding=self.binding, successor_writer=self._deferred())

    def writer(self, entry, **kwargs):
        """Control get_inputs, Source main, or the custody/admission socket main."""
        pending = self._deferred()
        return entry(successor=(self.binding, pending), **kwargs)
