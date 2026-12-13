"""Phantom City Dynamo, Phase 1 — trusted batteries.

A battery is a trainer checkpoint the city can trust with a
training run's life: sealed, hashed, and load-tested. The flagship
rule is blunt — a checkpoint counts only if it is complete,
SHA-256 manifested, and LOAD-TESTED; anything that fails is
quarantined DEAD, never resumed from on hope.

This module wraps what the trainer already saves; it does NOT
change the trainer's save format or defaults. The Level 5 trainer
saves exactly {model, optimizer, config, step, loss}. The
flagship's completeness list also names a scheduler, an RNG state
and a data cursor — the trainer saves none of those, so the
manifest records their absence plainly (present: false) instead of
pretending a fuller pack than exists. A pack is "complete" when
everything the trainer does save is present and loadable.

A pack is a directory:

    <pack>/checkpoint.pt    the checkpoint bytes, copied verbatim
    <pack>/manifest.json    the seal: sha256 + byte count of the
                            checkpoint, step/loss read back from a
                            real load, component presence, label,
                            seal time, format version

    seal(source, pack_dir)  load-test the source, copy it, write
                            the manifest; returns the manifest.
                            Raises ValueError on a source that
                            cannot be loaded — an unsealable
                            checkpoint is a caller error, said loudly.
    verify(pack_dir)        hashes match the manifest? Returns a
                            verdict dict; never raises on a bad
                            pack — a DEAD battery must be reportable.
    load_test(pack_dir)     torch.load the pack's checkpoint the
                            same way the trainer resumes
                            (weights_only=True) and read step/loss
                            back. Returns a verdict dict.
"""

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACK_FORMAT = 1
CHECKPOINT_NAME = "checkpoint.pt"
MANIFEST_NAME = "manifest.json"

# What the trainer saves (train_level5_v2.py's save()).
TRAINER_KEYS = ("model", "optimizer", "config", "step", "loss")
# On the flagship's completeness list but NOT saved by the trainer;
# the manifest records them absent until the trainer grows them.
UNSAVED_KEYS = ("scheduler", "rng_state", "data_cursor")


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _components(ckpt):
    """Component presence, read from the loaded checkpoint itself."""
    present = {key: key in ckpt for key in TRAINER_KEYS}
    for key in UNSAVED_KEYS:
        present[key] = key in ckpt  # honestly False for today's trainer
    return present


def _load(path):
    """Load a checkpoint the way the trainer resumes from one."""
    import torch  # lazy: hashing a pack must not require torch

    return torch.load(str(path), map_location="cpu", weights_only=True)


def load_test(pack_dir):
    """Actually load the pack's checkpoint and read its step/loss.

    A pack that cannot be loaded, or loads without the trainer's
    keys, is DEAD: ok False, with the reason named.
    """
    pack = Path(pack_dir)
    target = pack / CHECKPOINT_NAME
    if not target.exists():
        return {"ok": False, "pack": str(pack), "error": f"no {CHECKPOINT_NAME} in the pack"}
    try:
        ckpt = _load(target)
    except Exception as exc:
        return {"ok": False, "pack": str(pack), "error": f"load failed: {type(exc).__name__}: {exc}"}
    if not isinstance(ckpt, dict):
        return {"ok": False, "pack": str(pack), "error": "checkpoint is not a dict"}
    components = _components(ckpt)
    missing = [k for k in TRAINER_KEYS if not components[k]]
    if missing:
        return {
            "ok": False,
            "pack": str(pack),
            "error": "checkpoint is missing trainer keys: " + ", ".join(missing),
            "components": components,
        }
    return {
        "ok": True,
        "pack": str(pack),
        "step": ckpt["step"],
        "loss": ckpt["loss"],
        "components": components,
        "complete": all(components[k] for k in TRAINER_KEYS),
    }


def seal(source_path, pack_dir, label=None):
    """Seal an existing trainer checkpoint into a battery pack.

    Load-tests the source first: a checkpoint that cannot be
    loaded is never sealed (ValueError). Copies the bytes verbatim
    and writes the manifest beside them. Returns the manifest.
    """
    source = Path(source_path)
    if not source.exists():
        raise ValueError(f"battery source does not exist: {source}")
    try:
        ckpt = _load(source)
    except Exception as exc:
        raise ValueError(f"battery source cannot be loaded: {type(exc).__name__}: {exc}")
    if not isinstance(ckpt, dict):
        raise ValueError("battery source is not a checkpoint dict")
    missing = [k for k in TRAINER_KEYS if k not in ckpt]
    if missing:
        raise ValueError("checkpoint is missing trainer keys: " + ", ".join(missing))
    verdict = {
        "step": ckpt["step"],
        "loss": ckpt["loss"],
        "components": _components(ckpt),
        "complete": True,
    }

    pack = Path(pack_dir)
    pack.mkdir(parents=True, exist_ok=True)
    target = pack / CHECKPOINT_NAME
    if source.resolve() != target.resolve():
        shutil.copyfile(source, target)
    manifest = {
        "format": PACK_FORMAT,
        "kind": "phantom-battery",
        "label": label,
        "sealed_at": _now(),
        "source": str(source),
        "checkpoint": {
            "file": CHECKPOINT_NAME,
            "bytes": target.stat().st_size,
            "sha256": _sha256(target),
        },
        "step": verdict["step"],
        "loss": verdict["loss"],
        "components": verdict["components"],
        "complete": verdict["complete"],
    }
    (pack / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def verify(pack_dir):
    """Check a pack against its own manifest: the seal intact?

    Hash + byte count + manifest sanity. Loading is load_test's
    job; verify is the cheap check run before trusting a pack
    enough to load it. Never raises on a bad pack.
    """
    pack = Path(pack_dir)
    manifest_path = pack / MANIFEST_NAME
    if not manifest_path.exists():
        return {"ok": False, "pack": str(pack), "error": f"no {MANIFEST_NAME}: this pack was never sealed"}
    try:
        manifest = json.loads(manifest_path.read_text())
    except Exception as exc:
        return {"ok": False, "pack": str(pack), "error": f"manifest unreadable: {exc}"}
    target = pack / CHECKPOINT_NAME
    if not target.exists():
        return {"ok": False, "pack": str(pack), "error": f"no {CHECKPOINT_NAME} in the pack", "manifest": manifest}
    recorded = manifest.get("checkpoint") or {}
    size_ok = target.stat().st_size == recorded.get("bytes")
    hash_ok = _sha256(target) == recorded.get("sha256")
    return {
        "ok": bool(size_ok and hash_ok),
        "pack": str(pack),
        "size_ok": size_ok,
        "hash_ok": hash_ok,
        "manifest": manifest,
    }


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 3 and sys.argv[1] == "seal":
        print(json.dumps(seal(sys.argv[2], sys.argv[2] + ".pack"), indent=2))
    else:
        print("usage: batteries.py seal <checkpoint.pt>  (writes <checkpoint.pt>.pack/)")
