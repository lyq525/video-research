"""Export the persisted snapshot for model-free evaluation; never overwrite."""
from __future__ import annotations
import argparse
from pathlib import Path
import numpy as np
from backend.config import Settings
from backend.repository.index_store import IndexStore


def export(settings, output):
    output = Path(output)
    store = IndexStore(settings.index_dir, settings.index_bundle_path, settings.index_meta_path, settings.backups_dir)
    bundle, reason = store.load()
    if bundle is None or not bundle.size:
        raise ValueError(f"No usable index: {reason}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as handle:
        np.savez(handle, video_ids=np.asarray(bundle.video_ids), video_vecs=bundle.video_vecs,
                 frame_vecs=bundle.frame_vecs, frame_times=bundle.frame_times,
                 model_version=np.array([bundle.model_version]), source=np.array(["precomputed"]))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    print(export(Settings.from_env(), parser.parse_args().output))
