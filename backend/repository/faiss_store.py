"""Versioned FAISS + ID exports. NPZ remains the authoritative feature cache.

The pointer is published last; interrupted exports cannot mix an old FAISS
file with new IDs. Loading always checks the expected NPZ snapshot version.
"""
from __future__ import annotations
import hashlib
import json
import os
import uuid
from pathlib import Path
import numpy as np


class FaissStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.pointer = self.directory / "faiss.json"

    @staticmethod
    def _module():
        try:
            import faiss
            return faiss
        except ImportError:
            return None

    def publish(self, bundle):
        faiss = self._module()
        if faiss is None:
            return None, "not_installed"
        bundle.validate()
        vectors = np.array(bundle.video_vecs, dtype=np.float32, copy=True, order="C")
        norms = np.linalg.norm(vectors.astype(np.float64), axis=1, keepdims=True)
        if bundle.size and np.any(norms == 0):
            raise ValueError("cannot publish zero video vectors")
        vectors = np.ascontiguousarray(vectors / np.where(norms > 0, norms, 1), dtype=np.float32)
        index = faiss.IndexFlatIP(bundle.dim)
        index.add(vectors)
        # A new immutable generation for each export, including repeated saves.
        generation = "snapshot-" + uuid.uuid4().hex
        target = self.directory / generation
        target.mkdir(parents=True)
        blob = np.asarray(faiss.serialize_index(index), dtype=np.uint8).tobytes()
        mapping = json.dumps({"version": bundle.version, "model_version": bundle.model_version,
                              "video_ids": bundle.video_ids, "dim": bundle.dim}, ensure_ascii=False).encode("utf-8")
        (target / "index.faiss").write_bytes(blob)
        (target / "video_ids.json").write_bytes(mapping)
        payload = {"version": bundle.version, "generation": generation,
                   "index_sha256": hashlib.sha256(blob).hexdigest(),
                   "mapping_sha256": hashlib.sha256(mapping).hexdigest()}
        self.directory.mkdir(parents=True, exist_ok=True)
        temporary = self.directory / ("pointer-" + uuid.uuid4().hex + ".tmp")
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(temporary, self.pointer)
        generations = sorted(self.directory.glob("snapshot-*/index.faiss"), key=lambda p: p.stat().st_mtime)
        for old in generations[:-3]:
            try:
                old.unlink()
                (old.parent / "video_ids.json").unlink(missing_ok=True)
                old.parent.rmdir()
            except OSError:
                pass
        return index, "ok"

    def load(self, bundle):
        faiss = self._module()
        if faiss is None:
            return None, "not_installed"
        if not self.pointer.exists():
            return None, "missing"
        try:
            pointer = json.loads(self.pointer.read_text(encoding="utf-8"))
            if pointer["version"] != bundle.version:
                return None, "version_mismatch"
            generation = pointer["generation"]
            # Only publisher-generated relative names, never arbitrary paths.
            if not isinstance(generation, str) or len(generation) != 41 or not generation.startswith("snapshot-") or any(c not in "0123456789abcdef" for c in generation[9:]):
                return None, "invalid_generation"
            target = self.directory / generation
            blob, raw_mapping = (target / "index.faiss").read_bytes(), (target / "video_ids.json").read_bytes()
            if hashlib.sha256(blob).hexdigest() != pointer["index_sha256"] or hashlib.sha256(raw_mapping).hexdigest() != pointer["mapping_sha256"]:
                return None, "checksum_mismatch"
            mapping = json.loads(raw_mapping)
            if mapping.get("version") != bundle.version or mapping.get("model_version") != bundle.model_version or mapping.get("video_ids") != bundle.video_ids or mapping.get("dim") != bundle.dim:
                return None, "mapping_mismatch"
            index = faiss.deserialize_index(np.frombuffer(blob, dtype=np.uint8).copy())
            if index.d != bundle.dim or index.ntotal != bundle.size:
                return None, "shape_mismatch"
            return index, "ok"
        except (OSError, ValueError, KeyError, RuntimeError, TypeError, AttributeError):
            return None, "corrupt"
