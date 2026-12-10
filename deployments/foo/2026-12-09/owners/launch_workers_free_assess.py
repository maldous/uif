import importlib.util
from pathlib import Path
import sys
ROOT=Path(__file__).parent
SITE="/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages"
sys.path.insert(0,SITE)
for v in ("stokowski_workers_ai_free_cutoff","stokowski_workers_ai_free_service"):
    n="uif."+v
    spec=importlib.util.spec_from_file_location(n,ROOT/(v+".py"))
    module=importlib.util.module_from_spec(spec)
    sys.modules[n]=module
    spec.loader.exec_module(module)
module.serve()
