"""
Manage the pretrained models in model_store/ from the command line (the server uses this for its
download and import jobs).

    python -m tools.model_tool list [--data-type video]
    python -m tools.model_tool download clip-vit-base-patch32      # download or update from Hugging Face
    python -m tools.model_tool import clip-vit-base-patch32 "D:/models/clip"   # copy a folder you already have
    python -m tools.model_tool remove clip-vit-base-patch32         # delete the local copy
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work

import argparse
import os as _os
import sys

from aivd import model_registry


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--data-type")
    d = sub.add_parser("download")
    d.add_argument("model_id")
    d.add_argument("--force", action="store_true", help="download again even when a complete local copy exists")
    i = sub.add_parser("import")
    i.add_argument("model_id")
    i.add_argument("folder", nargs="?", help="folder with config.json and weights (default: the Hugging Face cache)")
    lc = sub.add_parser("add-local", help="add a model that is already on this computer (a folder with config.json and weights) to the list")
    lc.add_argument("folder")
    lc.add_argument("--id", default="")
    lc.add_argument("--family", choices=["clip", "wav2vec2", "gpt2"], default=None, help="default: read from config.json")
    lc.add_argument("--copy", action="store_true", help="copy it into model_store (default: use the folder where it is)")
    lc.add_argument("--default", action="store_true", help="use it by default for its data types")
    sc = sub.add_parser("scan", help="list the model folders inside a folder")
    sc.add_argument("folder")
    au = sub.add_parser("auto", help="download every recommended model that is missing (CLIP, wav2vec 2.0, GPT-2)")
    au.add_argument("--only", default="", help="comma separated model ids (default: the recommended ones)")
    r = sub.add_parser("remove")
    r.add_argument("model_id")
    a = ap.parse_args()
    try:
        if a.cmd == "list":
            for m in model_registry.models_for(a.data_type):
                print(f"{m['id']:26s} {'local copy' if m['downloaded'] else 'online only':12s} "
                      f"{', '.join(m['data_types']):12s} {m['label']}")
        elif a.cmd == "download":
            if a.force:
                model_registry.download(a.model_id)
            elif model_registry.check_and_prepare(a.model_id, True) == "missing":
                raise RuntimeError(f"{a.model_id} could not be made available (see the messages above)")
        elif a.cmd == "scan":
            for f in model_registry.scan_folder(a.folder):
                print(f"{f['id']:30s} {f['family'] or '?':9s} {'OK' if f['ok'] and not f['problem'] else f['problem']:30s} {f['folder']}")
        elif a.cmd == "add-local":
            m = model_registry.register_local(a.id, a.folder, a.family, None, None, "copy" if a.copy else "link", a.default)
            print(f"[ok] added {m['id']} ({m['family']}, {', '.join(m['data_types'])})")
        elif a.cmd == "auto":
            ids = [x for x in a.only.split(",") if x] or model_registry.auto_models()
            todo = [m for m in ids if not model_registry.is_local(m)]
            print(f"Recommended models: {', '.join(ids)}\nAlready on this computer: "
                  f"{', '.join(m for m in ids if m not in todo) or 'none'}")
            failed = []
            for m in todo:
                try:
                    if model_registry.check_and_prepare(m, True) == "missing":
                        raise RuntimeError("could not be made available (see the messages above)")
                except (KeyError, FileNotFoundError, RuntimeError) as e:
                    print(f"[error] {m}: {e}")
                    failed.append(m)
            print(f"[done] {len(todo) - len(failed)} downloaded, {len(failed)} failed" + (f": {', '.join(failed)}" if failed else ""))
            if failed:
                raise SystemExit(1)
        elif a.cmd == "import":
            model_registry.import_folder(a.model_id, a.folder)
        elif a.cmd == "remove":
            print("removed" if model_registry.remove_local(a.model_id) else "there was no local copy")
    except (KeyError, FileNotFoundError, RuntimeError) as e:
        print(f"[error] {e}", flush=True)
        _os._exit(1)            # leave at once: background download threads must not keep the job "running"
    sys.stdout.flush()
    _os._exit(0)


if __name__ == "__main__":
    main()
