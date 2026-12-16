"""
Checks which Python libraries from requirements.txt are already installed (and new enough),
and installs only the ones that are missing or too old.

    python tools/check_requirements.py            # report only
    python tools/check_requirements.py --install  # report, then install what is missing
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work

import subprocess
import sys
from importlib import metadata
from pathlib import Path

try:
    from packaging.requirements import Requirement
except ImportError:                       # a fresh environment: use the copy bundled with pip
    from pip._vendor.packaging.requirements import Requirement


def check():
    lines = Path(__file__).resolve().parent.parent.joinpath("requirements.txt").read_text().splitlines()
    reqs = [Requirement(l.strip()) for l in lines if l.strip() and not l.strip().startswith("#")]
    todo = []
    print(f"{'Library':16s} {'Needed':12s} {'Installed':12s} Status")
    for r in reqs:
        try:
            v = metadata.version(r.name)
        except metadata.PackageNotFoundError:
            v = None
        if v is None:
            status = "missing - will install"
        elif r.specifier and not r.specifier.contains(v, prereleases=True):
            status = "too old - will upgrade"
        else:
            status = "ok, already installed"
        if not status.startswith("ok"):
            todo.append(str(r))
        print(f"{r.name:16s} {str(r.specifier) or 'any':12s} {v or '-':12s} {status}")
    return todo


def main():
    todo = check()
    if not todo:
        print("\n[ok] All required libraries are already installed - nothing to do.")
        return
    print(f"\n{len(todo)} of the required libraries need installing: {', '.join(todo)}")
    if "--install" not in sys.argv:
        sys.exit(1)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--upgrade", "pip"])
    subprocess.check_call([sys.executable, "-m", "pip", "install", *todo])
    still = check()
    if still:
        sys.exit(f"[error] still missing after install: {still}")
    print("\n[ok] All required libraries are now installed.")


if __name__ == "__main__":
    main()
