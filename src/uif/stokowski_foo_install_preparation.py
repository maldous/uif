"""Read-only, operation-bound preparation for the fixed dynamic release helper."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_production_readbacks import bind_foo_live_destination_observer
from .stokowski_foo_release_owner import FooReleaseOwner, ReleaseInputs
from .stokowski_foo_normal_install_handoff import (
    Active, DeploymentOwnerIdentity, Intent, Locator, Prepared,
)
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity


@dataclass(frozen=True)
class PreparationPins:
    """Independent owner pins; settlement bytes are distinct from bundle rollback.

    Source attestations bind effective overlay provenance, not a future PID or
    an install receipt. Their canonical digests are independently enrolled.
    Review, rollback and settlement pins hash retained original bytes.
    """
    review_path: Path
    review_sha256: str
    rollback_path: Path
    rollback_sha256: str
    enrollment_path: Path
    enrollment_sha256: str
    source_path: Path
    source_sha256: str
    successor_source_sha256: str
    successor_source_path: Path
    checkpoint_path: Path
    checkpoint_sha256: str

    def __post_init__(self):
        require(self.successor_source_sha256 != self.source_sha256, 'foo_preparation_source_pin')
        paths = []
        for name in ('review', 'rollback', 'enrollment', 'source', 'successor_source', 'checkpoint'):
            path = getattr(self, name + '_path')
            require(isinstance(path, Path) and path.is_absolute() and path != Path('/')
                    and '..' not in path.parts, 'foo_preparation_path')
            paths.append(path)
            pinned_sha(getattr(self, name + '_sha256'))
        require(len(set(paths)) == len(paths), 'foo_preparation_separation')


def bind_foo_install_preparation(*, inputs, pins, destination, originals,
                                 observe_owner):
    """Bind read-only ports; no helper apply/live/journal or receipt issuance."""
    require(type(inputs) is ReleaseInputs and type(pins) is PreparationPins
            and callable(observe_owner), 'foo_preparation_dependencies')
    live = bind_foo_live_destination_observer(destination)

    def enrollment():
        row = protected_record(pins.enrollment_path)
        owner = observe_owner()
        require(digest(row) == pins.enrollment_sha256
                and type(owner) is DeploymentOwnerIdentity
                and owner.enrollment_sha256 == pins.enrollment_sha256,
                'foo_preparation_enrollment')
        return row, owner

    loader = FooReleaseOwner(originals=originals, inputs=inputs,
        verify_prepared=lambda *_: False, verify_sealed_claim=lambda *_: False,
        observe_active=lambda: observe_active())

    def read_prepared(locator=None):
        enrolled = enrollment()
        helper = loader._helper()

        def read(path, pin, maximum=1024 * 1024):
            helper.protected_parents(path)
            raw = helper.read(path, root=True, maximum=maximum)
            require(sha256(raw).hexdigest() == pin, 'foo_preparation_original_pin')
            return raw

        review_raw = read(pins.review_path, pins.review_sha256)
        review = json.loads(review_raw)
        binding = dict(inputs={k: str(v) if isinstance(v, Path) else v
                               for k, v in asdict(inputs).items()},
            enrollment_sha256=pins.enrollment_sha256,
            source_sha256=pins.source_sha256,
            successor_source_sha256=pins.successor_source_sha256,
            rollback_sha256=pins.rollback_sha256,
            checkpoint_sha256=pins.checkpoint_sha256)
        require(type(review) is dict and set(review) == {*binding, 'locator', 'prepared'}
                and all(review[k] == v for k, v in binding.items()),
                'foo_preparation_review_binding')
        selected_locator = Locator(**review['locator'])
        require(type(selected_locator.operation) is str
                and re.fullmatch(r'[0-9a-f]{32}', selected_locator.operation),
                'foo_preparation_operation')
        pinned_sha(selected_locator.continuation_sha256)
        pinned_sha(selected_locator.canonical_sha256)
        require(locator is None or type(locator) is Locator and locator == selected_locator,
                'foo_preparation_locator')
        fields = review['prepared']
        require(type(fields) is dict and set(fields) ==
                set(Prepared.__dataclass_fields__) - {'approval_sha256'},
                'foo_preparation_review')
        prior = dict(fields['prior'])
        prior['process'] = ControlProcessIdentity(**prior['process'])
        prepared = Prepared(**{**fields, 'prior': Active(**prior),
                               'approval_sha256': pins.review_sha256})
        require(prepared.checkpoint_sha256 == pins.checkpoint_sha256,
                'foo_preparation_checkpoint_binding')
        rollback = read(pins.rollback_path, pins.rollback_sha256)
        checkpoint = read(pins.checkpoint_path, pins.checkpoint_sha256)
        baseline = read(inputs.baseline, inputs.baseline_sha256, 65536)
        require(json.loads(baseline)['schema'] == 'uif.foo-dynamic-baseline/1',
                'foo_preparation_baseline')
        helper.protected_parents(inputs.bundle / 'manifest.json')
        rows = helper.bundle(inputs.bundle, inputs.manifest_sha256)
        selections = [forward for _, path, forward, _ in rows if path == helper.SELECTION]
        entries = [forward for _, path, forward, _ in rows if path == destination.entry_path]
        require(len(selections) == len(entries) == 1
                and sha256(selections[0]).hexdigest() == prepared.selection_sha256
                and sha256(entries[0]).hexdigest() == prepared.entry_sha256,
                'foo_preparation_payload_binding')
        helper.protected_sources(rows, 'apply')
        helper.protected_sources(rows, 'rollback')
        require(read(pins.review_path, pins.review_sha256) == review_raw
                and read(pins.rollback_path, pins.rollback_sha256) == rollback
                and read(pins.checkpoint_path, pins.checkpoint_sha256) == checkpoint
                and read(inputs.baseline, inputs.baseline_sha256, 65536) == baseline
                and helper.bundle(inputs.bundle, inputs.manifest_sha256) == rows
                and enrollment() == enrolled, 'foo_preparation_changed')
        return prepared, helper, rows

    def observe_active():
        enrolled = enrollment()
        process, argv, entry = live(destination)
        prepared, helper, rows = read_prepared()
        # The fixed helper cannot rotate a caller-defined provenance file.
        # Select between two independently reviewed, immutable records, and
        # require every actual file and process pin for the chosen side.
        successor = process != prepared.prior.process
        path = pins.successor_source_path if successor else pins.source_path
        row = protected_record(path)
        source_pin = digest(row)
        require(source_pin == (pins.successor_source_sha256 if successor else pins.source_sha256)
                and type(row) is dict and set(row) == {'schema', 'repository', 'unit',
                    'source_commit', 'release_sha256', 'argv_sha256', 'entry_sha256',
                    'selection_sha256', 'manifest_sha256', 'baseline_sha256'}
                and row['schema'] == 'uif.foo-preparation-source/1'
                and row['repository'] == destination.repository and row['unit'] == destination.unit
                and row['manifest_sha256'] == inputs.manifest_sha256
                and row['baseline_sha256'] == inputs.baseline_sha256,
                'foo_preparation_source_pin')
        expected = prepared if successor else prepared.prior
        require((row['source_commit'], row['release_sha256'], row['argv_sha256'], row['entry_sha256'])
                == (expected.source_commit, expected.release_sha256, argv, entry)
                and (argv, entry) == (expected.argv_sha256, expected.entry_sha256),
                'foo_preparation_source_binding')
        action = 'apply' if successor else 'rollback'
        selected = [forward if successor else rollback for _, path, forward, rollback in rows
                    if path == helper.SELECTION]
        require(len(selected) == 1 and selected[0] is not None
                and sha256(selected[0]).hexdigest() == row['selection_sha256'],
                'foo_preparation_selection_binding')
        helper.selected_postimages(rows, action)
        helper.protected_sources(rows, action)
        # Prior final evidence is a different selector from the raw helper pin.
        # Its absence is valid before the first deployment evidence publication.
        def final_selection():
            try:
                return digest(protected_record(destination.selection_path))
            except FileNotFoundError:
                return None
        selection = prepared.selection_sha256 if successor else final_selection()
        require(successor or selection == prepared.prior.selection_sha256,
                'foo_preparation_prior_selection')
        helper.selected_postimages(rows, action)
        helper.protected_sources(rows, action)
        require(protected_record(path) == row
                and live(destination) == (process, argv, entry)
                and (successor or final_selection() == selection)
                and enrollment() == enrolled, 'foo_preparation_active_changed')
        return Active(process, row['source_commit'], row['release_sha256'], selection, argv, entry)

    def prepare(locator, canonical, prior):
        require(type(locator) is Locator, 'foo_preparation_locator')
        prepared, _, _ = read_prepared(locator)
        require(canonical == prepared.source_commit, 'foo_preparation_source')
        require(type(prior) is Active and prepared.prior == prior == observe_active(),
                'foo_preparation_prior')
        return prepared

    def verify_protected_prepared(locator, prepared):
        require(type(locator) is Locator and type(prepared) is Prepared,
                'foo_preparation_prepared')
        require(read_prepared(locator)[0] == prepared, 'foo_preparation_review_changed')
        return True

    def verify_release_inputs(intent, selected_inputs):
        require(type(intent) is Intent and selected_inputs == inputs,
                'foo_preparation_release_inputs')
        return verify_protected_prepared(intent.locator, intent.prepared)

    return dict(inputs=inputs, prepare=prepare,
                verify_protected_prepared=verify_protected_prepared,
                verify_release_inputs=verify_release_inputs, observe_active=observe_active)
