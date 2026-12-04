"""Remove dead weight from the add-on venv before it is copied into the image.

Runs in the builder stage only. The optimizer solves with HiGHS (highsbox),
but mip still depends on cbcbox, which ships several builds of the CBC
solver (generic, AVX2 and debug, ~600 MB) that are never loaded: mip only
opens CBC for a model created with solver_name=CBC. The cbcbox package
itself stays installed so the dependency is satisfied; only its solver
builds are removed.
"""

import glob
import os
import shutil
import sys

site = sys.argv[1]
saved = 0

for dist_dir in glob.glob(os.path.join(site, "cbcbox", "cbc_dist*")):
    for root, _, files in os.walk(dist_dir):
        saved += sum(
            os.path.getsize(os.path.join(root, f))
            for f in files
            if not os.path.islink(os.path.join(root, f))
        )
    shutil.rmtree(dist_dir)

print(f"slim_venv: removed {saved // 2**20} MB from {site}")
