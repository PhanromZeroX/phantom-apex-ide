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
import subprocess
import tempfile
import time
from pathlib import Path

import apex_persist

BUNDLE_FORMAT = "apex-state-bundle/1"
TENANT_FILES = ("sparks_ledger.json", "registry.json",
                "districts_board.json")

# Pinned bundle-signing public key (RSA-3072, e=65537). The private
# half lives only at home (~/.ssh/apex_sync_signing.pem, never in
# code/bundle/chat), so a hosted daemon can verify home-signed
# bundles with NO shared secret to copy over -- the shared-secret
# copy is what kept breaking hosted adoption (GEN11, GEN12).
# Public key only: safe to publish with the daemon code.
PINNED_PUBLIC_KEY = (4790761238515806447937438511478011902584570842665879848237103268548933039866529150138406899804980577931097539510914435558726015081668063218160882233992360259412081820672892376022249142960987644443377324324319833364175887345193954040400719646538517174559472451705872793376808830883374113744904701262591249064362901763685235013744670469957573519248322389628450669722220943525656129277638767968626610553574138632809991158157574131841866293975160219591330081582465259259456387494181577144773453791518263201491712729587494876552182712285124947010864435314507705191573577964831979540446904907766912427665518174651222833909481338773733978398250121344650935784918268579039633352398377740013605591167377696833488518090778725665047605062966430561034430109687851577308084523466119198797985377945845910199112619938925325461192030951836133809947920945516670560086926196254440903611682511616380899128913418902057500805578218486503552865819, 65537)
RSA_ALG = "rsa-sha256-pkcs1v15"
_SHA256_DIGESTINFO = bytes.fromhex(
    "3031300d060960864801650304020105000420")


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, default=str).encode()


def _sign(payload, key):
    return hmac.new(key.encode(), _canonical(payload),
                    hashlib.sha256).hexdigest()


def _rsa_verify(payload, signature_hex):
    """RSASSA-PKCS1-v1_5 / SHA-256 verify against the pinned
    public key, stdlib only (pow with public exponent)."""
    n, e = PINNED_PUBLIC_KEY
    try:
        sig = int(signature_hex or "", 16)
    except (TypeError, ValueError):
        return False
    if not 0 < sig < n:
        return False
    k = (n.bit_length() + 7) // 8
    em = pow(sig, e, n).to_bytes(k, "big")
    digest = hashlib.sha256(_canonical(payload)).digest()
    tail = b"\x00" + _SHA256_DIGESTINFO + digest
    if len(em) < len(tail) + 11:
        return False
    expected = (b"\x00\x01" + b"\xff" * (len(em) - len(tail) - 2)
                + tail)
    return hmac.compare_digest(em, expected)


def _rsa_sign(payload, private_key_path):
    """Sign at home with openssl; private key never leaves home."""
    out = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign",
         str(private_key_path)],
        input=_canonical(payload), capture_output=True,
        timeout=30)
    if out.returncode != 0 or not out.stdout:
        return None
    return out.stdout.hex()


def tenant_dir_for(state_path):
    state_path = Path(state_path)
    return state_path.parent / (state_path.stem + "_tenant")


def export_bundle_dict(state_path, key=None,
                       private_key_path=None):
    """Signed bundle as a dict (daemon GET /state/export).

    Signing, in order: RSA private key file (home export; host
    verifies with the pinned public key, no shared secret), else
    APEX_SYNC_PRIVATE_KEY_FILE env, else HMAC sync key."""
    private_key_path = (private_key_path or os.environ.get(
        "APEX_SYNC_PRIVATE_KEY_FILE") or None)
    if not key and not private_key_path:
        return {"ok": False, "reason": "sync_key_required",
                "hint": "set APEX_SYNC_KEY or "
                        "APEX_SYNC_PRIVATE_KEY_FILE"}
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
    if private_key_path:
        signature = _rsa_sign(payload, private_key_path)
        if not signature:
            return {"ok": False, "reason": "rsa_sign_failed",
                    "hint": "check APEX_SYNC_PRIVATE_KEY_FILE"}
        bundle = {"payload": payload,
                  "sha256": hashlib.sha256(
                      _canonical(payload)).hexdigest(),
                  "signature_alg": RSA_ALG,
                  "signature": signature}
    else:
        bundle = {"payload": payload,
                  "sha256": hashlib.sha256(
                      _canonical(payload)).hexdigest(),
                  "signature": _sign(payload, key)}
    return {"ok": True, "bundle": bundle,
            "generation": generation,
            "tenant_files": files,
            "sha256": bundle["sha256"]}


def export_bundle(state_path, out_path, key=None,
                  private_key_path=None):
    made = export_bundle_dict(state_path, key,
                              private_key_path)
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


def import_bundle(bundle_path, state_path, key=None):
    bundle_path = Path(bundle_path)
    try:
        bundle = json.loads(bundle_path.read_text())
    except Exception as exc:
        return {"ok": False, "reason": "bundle_unreadable",
                "error": f"{type(exc).__name__}: {exc}"}
    return import_bundle_dict(bundle, state_path, key)


def import_bundle_dict(bundle, state_path, key=None):
    """Verify + adopt a signed bundle dict (daemon POST
    /state/import). Same refusals, nothing written on refusal.
    RSA bundles verify against the pinned public key and need no
    shared secret; legacy HMAC bundles still need the sync key."""
    alg = bundle.get("signature_alg") if isinstance(
        bundle, dict) else None
    if alg not in (None, RSA_ALG):
        return {"ok": False, "reason": "signature_alg_unknown"}
    if alg is None and not key:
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
    if alg == RSA_ALG:
        verified = _rsa_verify(payload,
                               bundle.get("signature"))
    else:
        verified = hmac.compare_digest(
            _sign(payload, key), bundle.get("signature") or "")
    if not verified:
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
