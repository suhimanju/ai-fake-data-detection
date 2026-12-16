"""
Check the Kaggle sign-in from THIS computer, with the real kaggle.com (not the automated test's stand-in).

    python scripts/verify_kaggle.py                          # sign-in found? can Kaggle be reached? (nothing is downloaded)
    python scripts/verify_kaggle.py --ref owner/name         # also reads that dataset's title, size and licence
    python scripts/verify_kaggle.py --ref owner/name --download   # also downloads it (the whole ZIP) into a temporary folder

The key is read from the environment (KAGGLE_API_TOKEN, or KAGGLE_USERNAME + KAGGLE_KEY, or ~/.kaggle) and is never printed.
If a company policy blocks kaggle.com, this tells you; ask IT to allow it, do not work around it.
"""
import argparse
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aivd import kaggle  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref")
    ap.add_argument("--download", action="store_true")
    a = ap.parse_args()
    st = kaggle.status()
    print("STEP 1/3  Sign-in:", "found in " + st["source"] if st["configured"] else "NOT FOUND")
    if not st["configured"]:
        print("  Create a token on kaggle.com (profile picture > Settings > API) and set KAGGLE_API_TOKEN, or KAGGLE_USERNAME and KAGGLE_KEY."
              " See docs/KAGGLE.md")
        return 2
    print("STEP 2/3  Asking Kaggle", st["url"])
    if not a.ref:
        import httpx
        try:
            r = httpx.get(st["url"] + "/datasets/list?pageSize=1", timeout=20, follow_redirects=True,
                          auth=kaggle.credentials().get("auth"), headers=kaggle.credentials().get("headers") or {})
        except Exception as e:  # noqa: BLE001
            print(f"  [FAIL] {type(e).__name__}: {e}\n  The internet, a proxy or a company policy is blocking kaggle.com. Ask IT to allow it.")
            return 2
        good = r.status_code == 200
        print(f"  [{'ok' if good else 'FAIL'}] kaggle.com answered HTTP {r.status_code}" + ("" if good else " (a wrong or expired token gives 401)"))
        return 0 if good else 1
    try:
        meta = kaggle.metadata(kaggle.parse_ref(a.ref))
    except kaggle.KaggleError as e:
        print("  [FAIL]", e); return 1
    except Exception as e:  # noqa: BLE001
        print(f"  [FAIL] {type(e).__name__}: {e}"); return 2
    print(f"  [ok] {meta['title']} | {meta.get('size_bytes') or '?'} bytes | licence: {meta.get('license') or 'not stated'}")
    if a.download:
        print("STEP 3/3  Downloading")
        tmp = Path(tempfile.mkdtemp(prefix="aivd_kaggle_"))
        try:
            z = kaggle.download(kaggle.parse_ref(a.ref), tmp, lambda d, t: print(f"  {d / 1e6:.0f} MB" + (f" / {t / 1e6:.0f} MB" if t else ""), end="\r", flush=True))
            print(f"\n  [ok] {z.name}: {z.stat().st_size / 1e6:.1f} MB, a valid ZIP")
        except kaggle.KaggleError as e:
            print("\n  [FAIL]", e); return 1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        print("STEP 3/3  Download skipped (add --download)")
    print("\nRESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
