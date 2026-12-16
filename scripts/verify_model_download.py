"""
Check that real downloads from Hugging Face work from THIS computer (internet, company proxy, token) and that the
app can use a downloaded model.  Small by default: it downloads a tiny test model (about 5 MB), not CLIP.

    python scripts/verify_model_download.py                      # tiny model, checks the network and your token
    python scripts/verify_model_download.py --model clip-vit-base-patch32   # the real model through the app's own downloader (~600 MB)

If your company blocks huggingface.co, this says so. Do NOT work around a block: ask IT to allow it (docs/VERIFICATION.md).
The token (HF_TOKEN) is read from the environment only and is never printed.
"""
import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TINY = "hf-internal-testing/tiny-random-bert"          # about 1 MB, public, made for tests


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", help="a model id from the app's list (GET /models) to download with the app's own downloader")
    a = ap.parse_args()
    ok = True
    print("STEP 1/3  Can this computer reach huggingface.co?")
    try:
        import httpx
        r = httpx.get("https://huggingface.co/api/models/" + TINY, timeout=20, follow_redirects=True)
        print(f"  [{'ok' if r.status_code == 200 else 'FAIL'}] huggingface.co answered HTTP {r.status_code}")
        ok &= r.status_code == 200
    except Exception as e:  # noqa: BLE001
        print(f"  [FAIL] {type(e).__name__}: {e}")
        print("         The internet, a proxy or a company policy is blocking it. Ask IT to allow huggingface.co and cdn-lfs.huggingface.co.")
        print("         Offline option: download the model on another computer and use the app's Import model (docs/VERIFICATION.md).")
        return 2
    print("STEP 2/3  Downloading a tiny test model (checks the downloader and disk write)")
    try:
        from huggingface_hub import snapshot_download
        d = tempfile.mkdtemp(prefix="aivd_hf_")
        t = time.time()
        p = snapshot_download(TINY, local_dir=d, token=os.environ.get("HF_TOKEN") or None)
        files = [f.name for f in Path(p).iterdir()]
        print(f"  [ok] {len(files)} files in {time.time() - t:.1f} s: {', '.join(sorted(files)[:5])}")
    except Exception as e:  # noqa: BLE001
        print(f"  [FAIL] {type(e).__name__}: {str(e)[:300]}")
        ok = False
    print("  HF_TOKEN:", "set (not shown)" if os.environ.get("HF_TOKEN") else "not set (fine for public models; gated models need it)")
    if a.model:
        print(f"STEP 3/3  Downloading '{a.model}' with the app's own downloader")
        os.environ.pop("AIVD_OFFLINE_TEST", None)
        try:
            from aivd import model_registry
            m = model_registry.get(a.model)
            print("  model:", m.get("name", a.model), "|", m.get("repo") or m.get("id"))
            import subprocess
            r = subprocess.run([sys.executable, "-m", "tools.model_tool", "download", a.model], cwd=Path(__file__).resolve().parent.parent)
            ok &= r.returncode == 0
            print(f"  [{'ok' if r.returncode == 0 else 'FAIL'}] downloader exit code {r.returncode}")
        except Exception as e:  # noqa: BLE001
            print(f"  [FAIL] {type(e).__name__}: {e}")
            ok = False
    else:
        print("STEP 3/3  Skipped (add --model clip-vit-base-patch32 to test the real model download)")
    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
