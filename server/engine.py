"""
In-process detection engines for single-file analysis (POST /analyses).
Trained detectors and their pretrained models are loaded once per data type and kept in memory;
they are reloaded automatically when a training job finishes.
"""
from __future__ import annotations

import threading

from aivd.config import get_settings
from aivd.detector import Detector

_lock = threading.Lock()
_analysis = threading.Lock()      # one analysis at a time (CPU-heavy)
_engines: dict = {}
_stamp: dict = {}


def _model_stamp(data_type: str):
    p = Detector.path_for(data_type)
    return p.stat().st_mtime if p.exists() else None


def get_engines(data_types=None) -> dict:
    from tools.predict import load_engines
    s = get_settings()
    wanted = list(data_types or s.enabled_modalities)
    with _lock:
        for m in wanted:
            st = _model_stamp(m)
            if st is None:
                _engines.pop(m, None)
                continue
            if m not in _engines or _stamp.get(m) != st:
                got = load_engines([m], verbose=False)
                if m in got:
                    _engines[m] = got[m]
                    _stamp[m] = st
        return {m: _engines[m] for m in wanted if m in _engines}


def forget(data_type: str | None = None):
    with _lock:
        if data_type:
            _engines.pop(data_type, None)
        else:
            _engines.clear()


def analysis_lock():
    return _analysis
