"""Launch only an exact owner-selected connection factory."""
import asyncio
import os
from pathlib import Path
import stat
import sys

root = Path(__file__).parent.resolve()
sys.path.insert(0, "/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/venv/lib/python3.12/site-packages")
import uif
uif.__path__.insert(0, str(root))
from uif.stokowski_openai_assess_owner_transport import bind_owner_connection

selected = Path("/etc/uif-openai-assessor/site.py")
endpoint = Path("/run/uif-openai-assessor/owner.sock")

def config():
    fd = os.open(selected, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or not 0 < info.st_size <= 65536:
            raise RuntimeError("invalid owner site")
        raw = os.read(fd, 65537)
    finally:
        os.close(fd)
    namespace = {"__name__": "uif_openai_enrolled_site", "__file__": str(selected)}
    exec(compile(raw, str(selected), "exec"), namespace)
    get_inputs = namespace.get("get_inputs")
    if not callable(get_inputs):
        raise RuntimeError("owner site missing enrolled request custody")
    return get_inputs()

async def serve():
    if os.getuid() == 0:
        raise RuntimeError("dedicated owner required")
    inputs = config()
    if type(inputs) is dict and set(inputs) == {"metered_handler"} and callable(inputs["metered_handler"]):
        handler = inputs["metered_handler"]
    else:
        handler = bind_owner_connection(**inputs)
    server = await asyncio.start_unix_server(handler, path=endpoint)
    try:
        os.chmod(endpoint, 0o660)
        async with server:
            await server.serve_forever()
    finally:
        endpoint.unlink(missing_ok=True)

if __name__ == "__main__":
    asyncio.run(serve())
