"""Protected fixed-path normal upgrade adapter. No CLI, reload, start or control.

The existing maintenance owner supplies an independently pinned original and
both exact release closures. Root transport alone cannot select these inputs.
"""
import os
from pathlib import Path
import re
import shutil
from tempfile import mkdtemp, mkstemp

import commit_commissioned_normal_upgrade as transaction
import guarded_service_upgrade as guard
import install_commissioned_normal_selection as first
import read_normal_effective_state as effective
import stage_commissioned_normal_runtime as staging
from install_guarded_idle_bootstrap import _publish_once, _rename_noreplace, _sync_parent


class _FixedUpgradeOwner(first._FixedOwner):
    def __init__(self, original, archive, prior_original, prior_archive, prior_selector, prior_dropin):
        super().__init__(original, archive)
        self.previous, self.previous_selected, self.previous_receipt, self.previous_suffix = (
            transaction.predecessor(original, prior_original, prior_selector, prior_dropin))
        self.previous_raw = prior_original
        self.previous_members = staging._members(prior_archive, self.previous.staged)

    def _prior_journal(self, suffix):
        return guard.RECEIPTS / (self.previous.operation_id + self.previous_suffix + suffix)

    def verify_predecessor(self):
        self._locked()
        guard.require(self._read(self._prior_journal('-intent.json'), (0o400,)) == self.previous_raw
                      and self._read(self._prior_journal('-committed.json'), (0o400,)) == self.previous_receipt,
                      'prior immutable normal selection receipts differ')
        receipt = guard.encode({'schema': 'uif.foo-normal-runtime-staged/1', **vars(self.previous.staged)})
        staging._verify_directory(guard.STAGES / self.previous.staged.stage_leaf,
                                  {**self.previous_members, staging.RECEIPT: (receipt, 0o400)})
        for key, name in (('launcher_sha256', 'launch.py'), ('interpreter_sha256', guard.INTERPRETER),
                          ('authority_config_sha256', guard.IDLE_CONFIG)):
            guard.require(self.previous_selected[key] == guard.digest(self.previous_members[name][0]),
                          'prior selector closure pins differ')
        self._locked()
        return True

    def _normal_stage_preimage(self):
        return (self.original.staged.prior_selection_sha256, self.original.staged.prior_dropin_sha256) == (
            self.original.prior_selector_sha256, self.original.prior_normal_dropin_sha256)

    def _verify_stage_approval(self):
        if not self._normal_stage_preimage():
            guard.require(first.transaction._pin(self.guarded_dropin()) == self.original.staged.prior_dropin_sha256
                          and first.transaction._pin(self.read_guarded_selector()) ==
                              self.original.staged.prior_selection_sha256,
                          'pre-staged guarded anchor approval differs')

    def verify_staged(self, receipt, selected):
        self._verify_stage_approval()
        return super().verify_staged(receipt, selected)

    def verify_prior_effective(self, original):
        self._locked()
        # The independently pinned effective command remains old until a separate
        # owner reload. Disk may be the journal-bound selector intermediate.
        observed = effective.observe_normal_effective(original)
        self._locked()
        return observed['status'] == 'effective_normal_stopped_same_original_observation'

    def _replace(self, path, prior, raw):
        self._locked()
        guard.require(guard.hash_pin(prior) and first.transaction._pin(self._read(path, (0o444,))) == prior,
                      'upgrade fixed leaf compare failed')
        parent = guard.lock_identity(path.parent.lstat())
        descriptor, temporary = mkstemp(prefix='.normal-upgrade-', dir=path.parent)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                os.fchmod(stream.fileno(), 0o444)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            self._locked()
            guard.require(guard.lock_identity(path.parent.lstat()) == parent
                          and first.transaction._pin(self._read(path, (0o444,))) == prior,
                          'upgrade fixed leaf changed before replacement')
            guard.require(self.verify_prior_effective(self.original.prior_effective),
                          'prior manager changed before fixed replacement')
            expected = (self.original.prior_selector_sha256, self.original.prior_normal_dropin_sha256)
            if path == self.dropin:
                expected = self.original.approved_normal_selector_sha256, expected[1]
            guard.require(guard.lock_identity(path.parent.lstat()) == parent
                          and (first.transaction._pin(self.read_selector()),
                               first.transaction._pin(self.read_normal_dropin())) == expected,
                          'upgrade pair changed during final manager observation')
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
        self._locked()

    def publish_selector(self, prior, raw):
        self._replace(self.selector, prior, raw)

    def publish_normal_dropin(self, prior, raw):
        self._replace(self.dropin, prior, raw)

    def _journal(self, operation, suffix):
        return super()._journal(operation, suffix.replace('.normal-select-', '.normal-upgrade-'))

    def stage(self):
        """Create-only exact closure; already staged same original is read-only."""
        stage = guard.STAGES / self.original.staged.stage_leaf
        receipt = guard.encode({'schema': 'uif.foo-normal-runtime-staged/1', **vars(self.original.staged)})
        expected = {**self.members, staging.RECEIPT: (receipt, 0o400)}
        with self.selector_lock():
            self.verify_predecessor()
            pair = first.transaction._pin(self.read_selector()), first.transaction._pin(self.read_normal_dropin())
            prior = self.original.prior_selector_sha256, self.original.prior_normal_dropin_sha256
            self._verify_stage_approval()
            if not stage.exists() and not stage.is_symlink():
                guard.require(self._normal_stage_preimage(),
                              'independently approved guarded-anchor stage must already exist')
                guard.require(pair == prior and self.verify_prior_effective(self.original.prior_effective),
                              'upgrade stage prior manager/pair differs')
                guard.protected_parents(stage)
                temporary = Path(mkdtemp(prefix='.normal-upgrade-stage-', dir=stage.parent))
                try:
                    for name, (raw, mode) in sorted(expected.items()):
                        leaf = temporary / name
                        leaf.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                        _publish_once(leaf, mode, lambda out, raw=raw: out.write(raw))
                    for folder, _, _ in os.walk(temporary, topdown=False):
                        path = Path(folder)
                        path.chmod(0o755)
                        _sync_parent(path / '.metadata-sync')
                    staging._verify_directory(temporary, expected)
                    self.verify_predecessor()
                    guard.require((first.transaction._pin(self.read_selector()),
                                   first.transaction._pin(self.read_normal_dropin())) == prior
                                  and self.verify_prior_effective(self.original.prior_effective),
                                  'upgrade stage preimage changed')
                    _rename_noreplace(temporary, stage)
                finally:
                    if temporary.exists():
                        shutil.rmtree(temporary)
            staging._verify_directory(stage, expected)
            _sync_parent(stage)


def _stage_and_select_from_trusted_owner(resolve_protected_original):
    """Fixed authenticated owner seam, never bind resolver to request fields.

    Resolver returns upgrade original, new archive/selector/dropin, exact prior
    original/archive/selector/dropin. It does not authorize a manager action.
    """
    guard.require(guard._private_webhook_root(), 'requires existing root maintenance owner context')
    original, archive, selector, dropin, previous, old_archive, old_selector, old_dropin = (
        resolve_protected_original())
    guard.require(type(original) is transaction.UpgradeOriginal
                  and type(original.staged.stage_leaf) is str
                  and re.fullmatch(r'uif1313-normal-[a-z0-9][a-z0-9.-]{1,65}', original.staged.stage_leaf),
                  'expected protected fixed normal upgrade original')
    selected = transaction._target(original, selector, dropin)
    owner = _FixedUpgradeOwner(original, archive, previous, old_archive, old_selector, old_dropin)
    owner.verify_archive_target(selected)
    owner.stage()
    result = transaction.commit_normal_upgrade(original, selector, dropin, owner)
    manager = result['manager']['status']
    guard.require(manager in first._MANAGER_RESULTS, 'unexpected normal upgrade manager receipt')
    stage_receipt = guard.encode({'schema': 'uif.foo-normal-runtime-staged/1', **vars(original.staged)})
    return {'status': 'normal_pair_committed_on_disk', 'operation_id': original.operation_id,
            'release_sha256': original.staged.members_sha256,
            'staging_receipt_sha256': guard.digest(stage_receipt),
            'selection_receipt_sha256': result['receipt_sha256'], 'manager_status': manager,
            'installation_accepted': False, 'native_startup_verified': False}
