"""Pack the preview's precomputed evening windows for low-memory website lookups.

Usage: python scripts/pack_observance_windows.py PREVIEW_DIRECTORY
"""

from base64 import b64decode
import json
from pathlib import Path
import sys

import numpy as np


def pack(preview, destination):
    with np.load(preview / "world-windows.npz", allow_pickle=False) as source:
        local = source["local"]
        shared = source["shared"]
        flags = np.zeros(local.shape[:3], dtype=np.uint32)
        for model in range(3):
            flags |= local[..., model].astype(np.uint32) << (3 * model)
            flags |= shared[..., model].astype(np.uint32) << (9 + 2 * model)
        for bit, name in enumerate(("sunset", "night", "estimated"), start=15):
            flags |= source[name].astype(np.uint32) << bit

        tables, cells, bases = [], [], []
        for phase in flags:
            records, lookup = np.unique(phase, axis=0, return_inverse=True)
            if len(records) > 65536:
                raise ValueError("Phase has too many profiles for 16-bit cell indices.")
            assert np.array_equal(records[lookup], phase)
            bases.append(sum(len(table) for table in tables))
            tables.append(records.astype("<u4"))
            cells.append(lookup.astype("<u2"))
        world = json.loads((preview / "world-forecasts.json").read_text(encoding="ascii"))
        np.savez_compressed(
            destination, base=source["base"], offsets=source["offsets"], table=np.concatenate(tables),
            phase_bases=np.asarray(bases), cell_profiles=np.asarray(cells),
            yallop=np.frombuffer(b64decode(world["yallopCells"]), dtype=np.uint8),
        )


if __name__ == "__main__":
    pack(Path(sys.argv[1]), Path(__file__).resolve().parents[1] / "webapp/data/observances/windows.npz")
