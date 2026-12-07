"""Run the staged scheduler's workflow validator without credentials or intake."""
from pathlib import Path
import subprocess

_SOURCE = r'''
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / "venv/lib/python3.12/site-packages"))
from stokowski.config import ProjectConfig, parse_workflow_file, validate_config
# The deployed release uses separately authenticated Native tracker ports.
# Validate shape, routing and prompt paths without supplying a Linear key.
ProjectConfig.resolved_api_key = lambda self: "retained-offline-validator-no-key"
definition = parse_workflow_file(root / "workflow/workflow.yaml")
print(json.dumps(validate_config(definition.config)))
'''


def validate_staged_workflow(stage):
    """Read only, under Native's non-root execution identity."""
    import json
    if (not isinstance(stage, Path) or not stage.is_absolute() or ".." in stage.parts
            or not stage.is_relative_to(Path("/opt/uif-stokowski"))):
        raise ValueError("invalid retained workflow stage")
    executable = stage / "venv/bin/python3.12"
    result = subprocess.run(["/usr/sbin/runuser", "-u", "user", "--", str(executable),
                             "-I", "-S", "-B", "-c", _SOURCE, str(stage)],
                            check=True, capture_output=True, timeout=25)
    errors = json.loads(result.stdout)
    if type(errors) is not list or errors:
        raise ValueError("staged workflow rejected by the real Native validator: " + str(errors)[:700])
    return True
