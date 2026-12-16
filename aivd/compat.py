"""
Workarounds and friendly messages for locked-down Windows laptops.

Windows 11 "Smart App Control" (or a company "Application Control" policy) only lets a compiled
file (.dll / .pyd) run if it is signed or already known to Microsoft. Many Python libraries ship
unsigned compiled parts, so some of them get blocked with:
    DLL load failed while importing _isfinite: An Application Control policy has blocked this file.

This module:
  * checks every compiled library the app needs, in a separate process, and names any blocked file
    (used by check_setup.py so the problem shows up during setup, not halfway through training);
  * gives `transformers` Python's built-in `re` when the optional `regex` library is blocked
    (the image model never needs `regex`; nothing is bypassed, the blocked file is never loaded);
  * hides harmless library warnings so real problems stand out (set AIVD_VERBOSE=1 to see them).
"""
import importlib
import json
import os
import re
import subprocess
import sys
import types
import warnings

BLOCKED = {}          # library name -> error message, for reporting

# (label, module to import). Order: cheap first. torch is handled separately because it is slow.
NATIVE_MODULES = [
    ("numpy", "numpy"),
    ("pandas", "pandas"),
    ("OpenCV", "cv2"),
    ("SciPy", "scipy.signal"),
    ("scikit-learn", "sklearn.ensemble"),
    ("scikit-learn metrics", "sklearn.metrics"),
    ("Pillow", "PIL.Image"),
    ("soundfile", "soundfile"),
    ("safetensors", "safetensors"),
    ("pydantic (used by the API server)", "pydantic_core"),
    ("lxml (Word and PowerPoint reports)", "lxml.etree"),
    ("SHAP", "shap"),
]
TORCH_MODULE = ("PyTorch", "torch")
OPTIONAL = {"regex"}  # blocked is fine: we work around it


def quiet_libraries():
    """Hide harmless messages from Hugging Face / transformers (download progress bars stay)."""
    if os.environ.get("AIVD_VERBOSE") == "1":
        return
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")
    warnings.filterwarnings("ignore", message=".*symlink.*")
    warnings.filterwarnings("ignore", message=".*unauthenticated.*")
    warnings.filterwarnings("ignore", message=".*torchvision.*")
    for setter in ("transformers.utils.logging", "huggingface_hub.utils.logging"):
        try:
            importlib.import_module(setter).set_verbosity_error()
        except Exception:  # noqa: BLE001  (library missing or older version: nothing to quiet)
            pass


def _shim_regex(err):
    shim = types.ModuleType("regex")
    shim.__dict__.update({k: getattr(re, k) for k in dir(re) if not k.startswith("__")})
    shim.__doc__ = "Stand-in for the blocked 'regex' library, backed by Python's built-in 're'."
    shim.__version__ = "0.0-shim"
    shim.__aivd_shim__ = True
    for flag in ("V0", "V1", "VERSION0", "VERSION1", "FULLCASE", "F", "BESTMATCH", "B", "ENHANCEMATCH",
                 "E", "POSIX", "P", "REVERSE", "R", "WORD", "W", "WORDCHAR"):
        shim.__dict__.setdefault(flag, 0)
    sys.modules["regex"] = shim
    BLOCKED["regex"] = str(err)


def prepare_transformers():
    """Call before importing transformers. Returns a note if a workaround was applied, else ''."""
    if "regex" in sys.modules:
        quiet_libraries()
        return ""
    try:
        importlib.import_module("regex")
        quiet_libraries()
        return ""
    except ImportError as e:
        _shim_regex(e)
        quiet_libraries()   # after the stand-in, because this imports part of transformers
        if os.environ.get("AIVD_VERBOSE") == "1":
            return ("The 'regex' library is blocked on this computer "
                    f"({e}). Using Python's built-in 're' instead; image detection still works.")
        return "'regex' library blocked by Windows - using Python's built-in 're' instead (image detection unaffected)."


def is_policy_block(err) -> bool:
    msg = str(err).lower()
    return "application control" in msg or "blocked this file" in msg or "smart app control" in msg


def blocked_part(err) -> str:
    """'DLL load failed while importing _isfinite: ...' -> '_isfinite'."""
    m = re.search(r"while importing (\S+?):", str(err))
    return m.group(1) if m else ""


# ------------------------------------------------------------------ compiled-library check
def _probe_main():
    """Runs in a child process: import each module given on the command line, print JSON."""
    out = {}
    for mod in sys.argv[1:]:
        try:
            importlib.import_module(mod)
            out[mod] = None
        except BaseException as e:  # noqa: BLE001
            out[mod] = f"{type(e).__name__}: {e}"
    print("AIVD_PROBE " + json.dumps(out))


def probe(modules, project_root, timeout=300):
    """Import modules in a separate Python process. Returns {module: None if ok, else error text}."""
    code = "import sys; sys.path.insert(0, '.'); from aivd.compat import _probe_main; _probe_main()"
    try:
        r = subprocess.run([sys.executable, "-c", code, *modules], cwd=str(project_root),
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {m: "timed out while importing" for m in modules}
    for ln in r.stdout.splitlines():
        if ln.startswith("AIVD_PROBE "):
            return json.loads(ln[len("AIVD_PROBE "):])
    err = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["the check process stopped unexpectedly"]
    return {m: err[0] for m in modules}


def explain_import_error(e, where=""):
    """Print a clear message for an import failure in an entry script, then exit."""
    if is_policy_block(e):
        part = blocked_part(e)
        print(f"\n[error] Windows blocked a library file{(' (' + part + ')') if part else ''}"
              f"{(' while starting ' + where) if where else ''}.")
        print(POLICY_HELP)
    else:
        print(f"\n[error] A library failed to load: {type(e).__name__}: {e}")
        print("  Run:  python tools/check_requirements.py --install   then   python tools/check_setup.py")
    raise SystemExit(1)


POLICY_HELP = """
  Windows blocked a compiled library file ("Application Control policy").
  This is a Windows security setting, not a fault in the app. Options:

    1. Company or school laptop: ask your IT team to allow the Python packages in the
       project's .venv folder, or use a personal computer.

    2. Personal Windows 11 laptop (Smart App Control is on):
         a. Settings > Windows Update: install all updates and restart.
         b. Windows Security > App & browser control > Smart App Control settings.
            Read the text next to "Off". On up-to-date Windows 11 you can turn it back on later.
            If it says you would need to reinstall or reset Windows, switching off is permanent:
            use option 3 instead.
         c. Choose Off, restart the laptop, then run the setup again.
       Turn Smart App Control back on when you no longer need the app.

    3. Keep Smart App Control on: run the app inside WSL (Ubuntu on Windows) or Docker with the
       Linux steps (scripts/setup_app.sh). See the runbook, "When Windows blocks a file".

  To check:  (Get-MpComputerStatus).SmartAppControlState      (shows On / Off / Eval)
"""
