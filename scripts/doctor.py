"""Read-only readiness report: no package installation, imports or model loading."""
from __future__ import annotations
import argparse
import importlib.util
import json
import platform
from backend.config import Settings


def inspect(settings):
    names = ["numpy", "cv2", "PIL", "fastapi", "uvicorn", "multipart"]
    if settings.encoder_backend == "openclip": names += ["torch", "torchvision", "open_clip", "faiss"]
    packages = {name: importlib.util.find_spec(name) is not None for name in names}
    weights = settings.active_model_path
    return {"python": platform.python_version(), "encoder_backend": settings.encoder_backend,
            "packages_present": packages, "weights_path": str(weights), "weights_file_exists": weights.is_file(),
            "frontend_built": (settings.frontend_dist / "index.html").is_file(),
            "index_files_exist": settings.index_bundle_path.is_file() and settings.index_meta_path.is_file(),
            "data_dir": str(settings.data_dir),
            "notes": ["Presence only: versions, CUDA, weight provenance and actual inference are not verified.",
                      "FAISS can fall back to NumPy; original-plan FAISS acceptance still requires real testing."]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-runtime", action="store_true", help="nonzero exit when runtime prerequisites are absent")
    args = parser.parse_args()
    report = inspect(Settings.from_env())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    required = {name: present for name, present in report["packages_present"].items() if name != "faiss"}
    if args.require_runtime and not (all(required.values()) and report["frontend_built"] and report["weights_file_exists"]):
        raise SystemExit(1)
