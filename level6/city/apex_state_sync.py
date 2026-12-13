#!/usr/bin/env python3
"""Apex state sync — signed bundle so a hosted genesis can adopt
the home generation safely (2026-12-13).

Bundle = OS state doc (apex_persist format, checksum inside) +
tenant ledger/registry files, wrapped with:
  * sha256 over the canonical bundle payload, and
  * HMAC-SHA256 signature with a sync key (env APEX_SYNC_KEY;
    never in code, never in the bundle).

Import refuses, before writing anything:
  * bad/missing signature (wrong key or tampered bundle),
  * state checksum mismatch (tampered state doc),
  * generation rollback: bundle generation <= target's current
    generation (equal included — re-importing the same bundle is
    a no-op refusal, not a silent overwrite). A genesis target
    (no state file, generation 1) may adopt any signed bundle
    with generation > 1; a generation-1 bundle may only adopt
    into a target with no state file.
Writes are atomic (temp + os.replace) for state and tenant
files. Capability token values are never in the bundle (state
doc holds key metadata only; import re-issues fresh tokens on
next boot, same as restart).
"""
import hashlib
import hmac
import json
import os
import tempfile
import time
from pathlib import Path

import apex_persist

BUNDLE_FORMAT = "apex-state-bundle/1"
TENANT_FILES = ("sparks_ledger.json", "registry.json",
                "districts_board.json")


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, default=str).encode()


def _sign(payload, key):
    return hmac.new(key.encode(), _canonical(payload),
                    hashlib.sha256).hexdigest()


def tenant_dir_for(state_path):
    state_path = Path(state_path)
    return state_path.parent / (state_path.stem + "_tenant")


def export_bundle_dict(state_path, key):
    """Signed bundle as a dict (daemon GET /state/export)."""
    if not key:
        return {"ok": False, "reason": "sync_key_required",
                "hint": "set APEX_SYNC_KEY"}
    state_path = Path(state_path)
    if not state_path.exists():
        return {"ok": False, "reason": "no_state_file",
                "path": str(state_path)}
    try:
        state_doc = json.loads(state_path.read_text())
    except Exception as exc:
        return {"ok": False, "reason": "state_unreadable",
                "error": f"{type(exc).__name__}: {exc}"}
    if state_doc.get("format") != apex_persist.FORMAT or \
            apex_persist._checksum(state_doc.get("payload")) != \
            state_doc.get("checksum"):
        return {"ok": False, "reason": "state_checksum_mismatch"}
    tenant = tenant_dir_for(state_path)
    files = {}
    for name in TENANT_FILES:
        f = tenant / name
        if f.exists():
            files[name] = f.read_text()
    generation = state_doc["payload"]["updater"]["current"]
    payload = {
        "format": BUNDLE_FORMAT,
        "exported_at": time.time(),
        "generation": generation,
        "state_doc": state_doc,
        "tenant_files": files,
    }
    bundle = {"payload": payload,
              "sha256": hashlib.sha256(
                  _canonical(payload)).hexdigest(),
              "signature": _sign(payload, key)}
    return {"ok": True, "bundle": bundle,
            "generation": generation,
            "tenant_files": files,
            "sha256": bundle["sha256"]}


def export_bundle(state_path, out_path, key):
    made = export_bundle_dict(state_path, key)
    if not made.get("ok"):
        return made
    bundle = made["bundle"]
    generation, files = made["generation"], made["tenant_files"]
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(out_path.parent),
                               prefix=out_path.name + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(bundle, fh, indent=2, sort_keys=True)
            fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, out_path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise
    return {"ok": True, "path": str(out_path),
            "generation": generation,
            "tenant_files": files,
            "bytes": out_path.stat().st_size,
            "sha256": bundle["sha256"]}


def _target_generation(state_path):
    state_path = Path(state_path)
    if not state_path.exists():
        return None
    try:
        doc = json.loads(state_path.read_text())
        return doc["payload"]["updater"]["current"]
    except Exception:
        return "unreadable"


def _atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                               prefix=path.name + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise


def import_bundle(bundle_path, state_path, key):
    bundle_path = Path(bundle_path)
    try:
        bundle = json.loads(bundle_path.read_text())
    except Exception as exc:
        return {"ok": False, "reason": "bundle_unreadable",
                "error": f"{type(exc).__name__}: {exc}"}
    return import_bundle_dict(bundle, state_path, key)


def import_bundle_dict(bundle, state_path, key):
    """Verify + adopt a signed bundle dict (daemon POST
    /state/import). Same refusals, nothing written on refusal."""
    if not key:
        return {"ok": False, "reason": "sync_key_required",
                "hint": "set APEX_SYNC_KEY"}
    state_path = Path(state_path)
    try:
        payload = bundle["payload"]
        assert isinstance(payload, dict)
    except Exception as exc:
        return {"ok": False, "reason": "bundle_unreadable",
                "error": f"{type(exc).__name__}: {exc}"}
    if payload.get("format") != BUNDLE_FORMAT:
        return {"ok": False, "reason": "bundle_format_unknown"}
    if hashlib.sha256(_canonical(payload)).hexdigest() != \
            bundle.get("sha256"):
        return {"ok": False, "reason": "bundle_hash_mismatch",
                "hint": "bundle was tampered with; refusing"}
    if not hmac.compare_digest(_sign(payload, key),
                               bundle.get("signature") or ""):
        return {"ok": False, "reason": "bad_signature",
                "hint": "wrong sync key or forged bundle"}
    state_doc = payload.get("state_doc") or {}
    if state_doc.get("format") != apex_persist.FORMAT or \
            apex_persist._checksum(state_doc.get("payload")) != \
            state_doc.get("checksum"):
        return {"ok": False, "reason": "state_checksum_mismatch"}
    generation = payload.get("generation")
    if generation != state_doc["payload"]["updater"]["current"]:
        return {"ok": False, "reason": "generation_mismatch"}
    files = payload.get("tenant_files") or {}
    if set(files) - set(TENANT_FILES):
        return {"ok": False, "reason": "unknown_tenant_files",
                "files": sorted(set(files) - set(TENANT_FILES))}
    for name, text in files.items():
        try:
            json.loads(text)
        except Exception:
            return {"ok": False, "reason": "tenant_file_invalid",
                    "file": name}
    current = _target_generation(state_path)
    if current == "unreadable":
        return {"ok": False, "reason": "target_state_unreadable",
                "hint": "quarantine target state first"}
    if current is not None and generation <= current:
        return {"ok": False, "reason": "generation_rollback_refused",
                "bundle_generation": generation,
                "target_generation": current}
    # All checks passed: write tenant files, then state last
    # (state presence is the commit point for next boot).
    tenant = tenant_dir_for(state_path)
    for name, text in files.items():
        _atomic_write(tenant / name, text)
    _atomic_write(state_path,
                  json.dumps(state_doc, indent=2, sort_keys=True))
    return {"ok": True, "generation": generation,
            "previous_generation": current,
            "tenant_files": files,
            "state_path": str(state_path)}
