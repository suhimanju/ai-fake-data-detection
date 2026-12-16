"""
Quick health check of the setup. Normally finishes in a few seconds.

    python tools/check_setup.py                    # fast check (nothing is downloaded)
    python tools/check_setup.py --download-models  # also download the recommended free models (CLIP, wav2vec 2.0, GPT-2)
                                                   # and pictures (CLIP, about 600 MB) into model_store/
    python tools/check_setup.py --full             # also load the models to prove they work (slower)

It also loads every compiled library once (in a separate process) to catch files that Windows
Smart App Control / Application Control blocks, so that problem shows up here and not mid-training.

It does NOT import the big libraries (torch, transformers, shap...) unless it has to,
which is what used to make it slow. Library versions are read from the install records instead.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work

import shutil
import sys
import time
from importlib import metadata
from pathlib import Path

T0 = time.time()
FULL = "--full" in sys.argv
PROJECT = Path(__file__).resolve().parent.parent


def line(status, name, detail=""):
    print(f"  [{status:4s}] {name:34s} {detail}")


# ---------------------------------------------------------------- 1. Python
print(f"Python {sys.version.split()[0]}")
if sys.version_info < (3, 10):
    sys.exit("[FAIL] Python 3.10 or newer is required")
if sys.version_info >= (3, 15):
    print("  [warning] This Python is newer than the versions tested (3.10 to 3.14). "
          "If a library fails to install, use Python 3.12 or 3.13.")

# ---------------------------------------------------------------- 2. libraries (no imports, just install records)
print("\nLibraries:")
try:
    from packaging.requirements import Requirement
except ImportError:
    from pip._vendor.packaging.requirements import Requirement
missing = []
for raw in (PROJECT / "requirements.txt").read_text().splitlines():
    raw = raw.strip()
    if not raw or raw.startswith("#"):
        continue
    req = Requirement(raw)
    try:
        v = metadata.version(req.name)
        good = not req.specifier or req.specifier.contains(v, prereleases=True)
        line("ok" if good else "OLD", req.name, v if good else f"{v} (needs {req.specifier})")
        if not good:
            missing.append(raw)
    except metadata.PackageNotFoundError:
        line("FAIL", req.name, "not installed")
        missing.append(raw)
if missing:
    sys.exit("\nSome libraries are missing or too old. Run:  python tools/check_requirements.py --install")

# ---------------------------------------------------------------- 2b. compiled parts can actually load
import json  # noqa: E402

from aivd.compat import (NATIVE_MODULES, OPTIONAL, POLICY_HELP, TORCH_MODULE,  # noqa: E402
                         blocked_part, is_policy_block, probe)

print("\nCompiled library files (checks that Windows lets them run):")
mods = list(NATIVE_MODULES)
cache_file = PROJECT / "models" / ".torch_check.json"
torch_key = {"python": sys.version.split()[0], "torch": metadata.version("torch")}
try:
    torch_cached = json.loads(cache_file.read_text()) == torch_key
except (OSError, ValueError):
    torch_cached = False
if FULL or not torch_cached:
    mods.append(TORCH_MODULE)
    print("  (PyTorch is checked too - this takes up to a minute the first time)")
mods.append(("regex (optional)", "regex"))
results = probe([m for _, m in mods], PROJECT)
blocked, broken = [], []
for label, mod in mods:
    err = results.get(mod)
    if err is None:
        line("ok", label)
    elif is_policy_block(err):
        part = blocked_part(err)
        if mod in OPTIONAL:
            line("info", label, f"blocked by Windows ({part}) - fine, the app works around it")
        else:
            line("BLKD", label, f"blocked by Windows: {part or err}")
            blocked.append(label)
    elif mod in OPTIONAL:
        line("info", label, "not available - fine")
    else:
        line("FAIL", label, err[:90])
        broken.append(label)
if TORCH_MODULE in mods and results.get(TORCH_MODULE[1]) is None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(torch_key))
elif TORCH_MODULE not in mods:
    line("ok", TORCH_MODULE[0], "(checked before)")
if blocked:
    print(POLICY_HELP)
    sys.exit(f"[FAIL] Windows is blocking: {', '.join(blocked)}. Fix that (see above), then run the setup again.")
if broken:
    sys.exit("\n[FAIL] Some libraries are installed but do not load. Run:  "
             "python tools/check_requirements.py --install   (or delete the .venv folder and run the setup again)")

# ---------------------------------------------------------------- 3. disk, data, server
from aivd.config import get_settings  # noqa: E402  (small module, fast)

s = get_settings()
free_gb = shutil.disk_usage(PROJECT).free / 1e9
print(f"\nFree disk space: {free_gb:.1f} GB {'[ok]' if free_gb > 6 else '[warning] less than 6 GB'}")

print("\nDatasets (each one is a folder data/raw/<dataset id>; add data in the app or with tools/import_data.py):")
_ids = sorted(p.name for p in s.raw_dir.iterdir() if p.is_dir()) if s.raw_dir.exists() else []
if not _ids:
    line("info", "no datasets yet", "open the app -> Datasets (or Train) -> create a dataset and add your files")
for ds_id in _ids:
    raw = s.raw_dir / ds_id
    n = sum(1 for p in raw.rglob("*") if p.is_file() and p.name != ".keep")
    man = s.manifest_dir / f"{ds_id}_manifest.json"
    sorted_txt = ""
    if man.exists():
        import json as _json
        try:
            sorted_txt = f"sorted: {_json.loads(man.read_text(encoding='utf-8')).get('counts')}"
        except ValueError:
            pass
    line("info", f"data/raw/{ds_id}", f"{n} files  {sorted_txt}")
trained = [m for m in s.enabled_modalities if (s.models_dir / m / "detector.joblib").exists()]
line("info", "trained detectors", ", ".join(trained) if trained else "none yet (train in the app)")

print("\nServer:")
try:
    from server.config import get_server_settings  # noqa: E402
    cfg = get_server_settings()
    line("ok", "settings", f"configs/server.json  (http://{cfg.host}:{cfg.port}, db {cfg.db_backend}, "
                           f"storage {cfg.storage_backend})")
    from server import security  # noqa: E402
    line("ok" if security.has_users() else "next", "user accounts",
         "at least one exists" if security.has_users() else "none yet - the setup script asks for the admin password")
except Exception as e:  # noqa: BLE001
    line("FAIL", "server settings", f"{type(e).__name__}: {e}")

# ---------------------------------------------------------------- 4. pretrained models (file check, no loading)
from aivd import model_registry  # noqa: E402

print("\nPretrained models (manage them on the app's Models page):")
for m in model_registry.models_for():
    if m["default_for"]:
        where = ("local copy (offline)" if m["downloaded"] else
                 "in the Hugging Face cache" if m["in_huggingface_cache"] else "not downloaded (downloads on first use)")
        line("ok" if m["downloaded"] or m["in_huggingface_cache"] else "info", m["id"],
             f"{where} - default for {', '.join(m['default_for'])}")

model_warning = False
if "--download-models" in sys.argv:
    for mid in model_registry.auto_models():      # the free models named in the lectures: CLIP, wav2vec 2.0, GPT-2
        if model_registry.is_local(mid):
            continue
        try:
            if model_registry.hf_cache_path(mid):
                model_registry.import_folder(mid)          # already downloaded once: copy, no internet needed
            else:
                model_registry.download(mid)
        except Exception as e:  # noqa: BLE001
            model_warning = True
            print(f"  [warning] {mid} could not be downloaded ({type(e).__name__}: {e}). The app still works; "
                  "download it later on the Models page, or train with 'None (forensic measurements only)'.")

if FULL:
    print("\nLoading the video models (imports PyTorch, reads the model files)...")
    from aivd.features import load_extractors  # noqa: E402  (imports the heavy libraries)
    mid = model_registry.default_for("video")
    try:
        model_registry.apply(s, mid, "auto", "video")
    except (KeyError, FileNotFoundError) as e:
        print(f"  [warning] {e}")
    ext = load_extractors(s, "video")
    if not any(e.kind == "embedding" for e in ext):
        model_warning = True
        print("  The pretrained model could not be loaded. The app still works with the forensic measurements only.")

if model_warning:
    print(f"\n[DONE WITH WARNINGS] Checked in {time.time() - T0:.1f} s.")
else:
    print(f"\n[ALL GOOD] Checked in {time.time() - T0:.1f} s.")
