"""Launch the pinned native service with the approved publication continuation."""

import argparse
from hashlib import sha256
from pathlib import Path
import runpy
import sys


CORE = Path("/opt/uif-stokowski/native-core-20261113-a1")
PREDECESSOR = Path("/opt/uif-stokowski/uif1359-native-codex-20261203-v1")
SITE_PACKAGES = Path("/opt/uif-stokowski/uif1313-normal-stock-codex-scope-2c81c1eb/venv/lib/python3.12/site-packages")
PINNED = {
    PREDECESSOR / "native-entry.py": "53e060a1e8bd41aab82891ce7ee65cffc3b1839775d49b3442971b26f5ca9ab8",
    CORE / "python/stokowski/orchestrator.py": "610cbf97a5f36c9dd305cfe456245a9efc29625287b44211adbd5cea77c3511f",
    CORE / "python/stokowski/publication.py": "7d2007cc7993e496e11a0da30152278951b31f2c4f42c9dcacd0582619aca48b",
    CORE / "python/stokowski/runner.py": "2492210a8d43cae9b2e0ebae256f8d37298fc75c0f2c65c3fdbd66a925c6b351",
}


def install_pause_polling(orchestrator_type) -> None:
    """Skip intake for paused lanes while registered originals settle."""
    native_tick = orchestrator_type._tick
    native_startup_cleanup = orchestrator_type._startup_cleanup

    def paused(owner):
        return owner.pool is not None and owner.pool.is_paused(owner.project_name or "")

    async def tick(owner):
        if not paused(owner):
            return await native_tick(owner)
        if owner.running:
            owner._load_workflow()
            await owner._reconcile()

    async def startup_cleanup(owner):
        if not paused(owner):
            return await native_startup_cleanup(owner)

    orchestrator_type._tick = tick
    orchestrator_type._startup_cleanup = startup_cleanup


def main(*, install_model_runner=None, preflight=False) -> None:
    """Start the pinned service with the caller's enrolled runner, if supplied."""
    if preflight and install_model_runner is None:
        raise ValueError("Runner preflight requires a pinned installer")
    for path, digest in PINNED.items():
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"Native release pin changed: {path}")

    sys.path[0:0] = [str(CORE / "python"), str(CORE / "web-deps"), str(SITE_PACKAGES),
                      str(Path(__file__).resolve().parent)]
    from stokowski import orchestrator, publication, runner
    from stokowski.orchestrator import Orchestrator
    from stokowski.tracking import parse_latest_tracking
    from stokowski_native_offmenu_author_runner import install_prepared_offmenu_author
    from stokowski_native_publication_recovery import install_publication_recovery
    from stokowski_native_publisher_runner import install_publisher_network
    from stokowski_native_uif93_recovery import install_uif93_recovery
    from stokowski_native_uif93_run16_retry import install_uif93_run16_retry
    from stokowski_native_uif1315_workspace_hold import install_uif1315_workspace_hold

    install_publication_recovery(Orchestrator, publication, parse_latest_tracking)
    install_publisher_network(runner)
    install_uif93_recovery(orchestrator, publication, parse_latest_tracking)
    install_prepared_offmenu_author(orchestrator, publication)
    install_uif93_run16_retry(orchestrator, publication, parse_latest_tracking)
    install_uif1315_workspace_hold(orchestrator)
    install_pause_polling(Orchestrator)
    if install_model_runner is not None:
        install_model_runner(orchestrator, publication)
    if preflight:
        print("native_runner_installer_bound=true")
        return
    runpy.run_path(str(PREDECESSOR / "native-entry.py"), run_name="__main__")


def cli(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model-runner", nargs=2, metavar=("RELEASE_FILE", "SHA256"),
        help="load the enrolled installer from an exact reviewed release file",
    )
    parser.add_argument(
        "--model-runner-preflight", action="store_true",
        help="bind the pinned installer to Core in this process without starting intake",
    )
    args, native_argv = parser.parse_known_args(argv)
    if args.model_runner_preflight and not args.model_runner:
        parser.error("--model-runner-preflight requires --model-runner")
    installer = None
    if args.model_runner:
        filename, expected = args.model_runner
        path = Path(filename)
        if not path.is_absolute():
            parser.error("model runner release file must have an absolute path")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != expected:
            parser.error("model runner release file digest differs")
        # Execute the bytes verified above, without reopening the release file.
        namespace = {"__file__": str(path), "__name__": "_enrolled_model_runner"}
        exec(compile(raw, str(path), "exec"), namespace)
        installer = namespace.get("install_model_runner")
        if not callable(installer):
            parser.error("model runner release file must export install_model_runner")
    if args.model_runner_preflight:
        main(install_model_runner=installer, preflight=True)
        return
    original_argv = sys.argv
    try:
        # Native Core owns the workflow argument. Keep release options out of it.
        sys.argv = [original_argv[0], *native_argv]
        main(install_model_runner=installer)
    finally:
        sys.argv = original_argv


if __name__ == "__main__":
    cli()
