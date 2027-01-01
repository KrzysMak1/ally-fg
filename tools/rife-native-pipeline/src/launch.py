"""Isolated bridge to the reviewed RQ01 worker (43e3b7c)."""
import hashlib
import os
from pathlib import Path
import sys

ready = os.dup(1)
os.dup2(2, 1)
root = Path(sys.argv[1]).parent
for name, digest in {
    "qualification_pipe.py": "b9929e2497785d9a0c25267e8c8ca90a30e2634d5b71a0e2f0cee55b073ffb37",
    "midpoint.py": "298f159e534d71fa93d2ec243a604dc705913324ed6d987e63a51a539af86a36",
    "probe.py": "dac67cd82dbdc98236e71b6456b34e6ff587460e4593b5e6a5b5265524c9e22f",
}.items():
    if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
        raise SystemExit("Unexpected qualification worker revision")
sys.path.insert(0, str(root))
import qualification_pipe as worker


class AdmittedSource:
    # Pinned midpoint.midpoints calls read only after strict session admission.
    def read(self, size):
        global ready
        if ready is not None:
            os.write(ready, b"R")
            os.close(ready)
            ready = None
        return sys.stdin.buffer.read(size)


with worker.private_pipe(int(sys.argv[4])) as output:
    worker.send(sys.argv[2], AdmittedSource(), output, int(sys.argv[3]))
