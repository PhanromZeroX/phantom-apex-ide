#!/usr/bin/env python3
"""RSA bundle signing: home signs with private key, host verifies
with pinned public key and NO shared secret. Tamper/forgery and
wrong pinned key refused; daemon boot adopts with sync_key=None."""
import hashlib, json, os, re, subprocess, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import apex_state_sync as sync
import apex_daemon

passed = failed = 0
def check(name, cond):
    global passed, failed
    if cond: passed += 1; print(f"ok {name}")
    else: failed += 1; print(f"FAIL {name}")

def cli(state, *args, env=None):
    e = dict(os.environ); e.update(env or {})
    e.pop("APEX_SYNC_KEY", None)
    e.pop("APEX_SYNC_PRIVATE_KEY_FILE", None)
    if env: e.update(env)
    return subprocess.run(
        [sys.executable, str(HERE / "apex_cli.py"),
         "--state", str(state), "--no-color", *args],
        capture_output=True, text=True, env=e, timeout=60)

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    priv = td / "signing.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "RSA",
                    "-pkeyopt", "rsa_keygen_bits:3072",
                    "-out", str(priv)],
                   capture_output=True, check=True)
    txt = subprocess.check_output(
        ["openssl", "pkey", "-in", str(priv), "-text", "-noout"],
        text=True)
    m = re.search(r"modulus:\n((?:\s+[0-9a-f:]+\n)+)"
                  r"publicExponent: (\d+)", txt)
    n = int(re.sub(r"[^0-9a-f]", "", m.group(1)), 16)
    sync.PINNED_PUBLIC_KEY = (n, int(m.group(2)))

    home, host = td / "home.json", td / "host.json"
    check("home genesis ticket",
          cli(home, "ticket", "--price", "10").returncode == 0)
    check("home gen2", cli(home, "update", "display-pack")
          .returncode == 0)
    made = sync.export_bundle_dict(home, private_key_path=priv)
    check("RSA export ok", made.get("ok")
          and made["bundle"]["signature_alg"] == sync.RSA_ALG)
    bundle = made["bundle"]
    out = sync.import_bundle_dict(bundle, host, key=None)
    check("import with NO shared secret ok",
          out.get("ok") and out["generation"] == 2
          and host.exists())
    # tamper + rehash: signature must refuse
    forged = json.loads(json.dumps(bundle))
    forged["payload"]["generation"] = 99
    forged["sha256"] = hashlib.sha256(
        sync._canonical(forged["payload"])).hexdigest()
    host2 = td / "host2.json"
    out = sync.import_bundle_dict(forged, host2, key=None)
    check("rehashed forgery refused, nothing written",
          not out["ok"] and out["reason"] == "bad_signature"
          and not host2.exists())
    # wrong pinned key refuses genuine bundle
    sync.PINNED_PUBLIC_KEY = (n + 2, 65537)
    out = sync.import_bundle_dict(bundle, td / "host3.json",
                                  key=None)
    check("wrong pinned key refused",
          not out["ok"] and out["reason"] == "bad_signature")
    sync.PINNED_PUBLIC_KEY = (n, 65537)
    # daemon boot adoption, sync_key=None (the Render case)
    raw = json.dumps(bundle).encode()
    d = apex_daemon.ApexDaemon(
        td / "host4.json", host="127.0.0.1", port=0,
        api_key="op", sync_key=None,
        bundle_url="https://example.com/bundle.json",
        fetch_bundle=lambda url: raw)
    check("daemon boot adopts RSA bundle, no sync key",
          d.status()["generation"] == 2
          and d.boot_import["adopted"] is True)
    d.shutdown()

print(f"{passed} passed, {failed} failed")
raise SystemExit(1 if failed else 0)
