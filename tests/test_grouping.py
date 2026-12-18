"""Source-grouped validation: twins of one source must never be on both sides of a split."""
import numpy as np
from sklearn.model_selection import StratifiedGroupKFold

from aivd.grouping import name_key, source_groups
from tools.train import cv_oof


def _data(n_src=24, per=5, seed=0):
    rng = np.random.RandomState(seed)
    E, y, names = [], [], []
    for s in range(n_src):
        base, lab = rng.randn(64), (s * 7919) % 2          # label unrelated to content: only memorising a source "works"
        for k in range(per):
            E.append(base + 0.02 * rng.randn(64)); y.append(lab); names.append(f"x{s * per + k:04d}.mp4")
    return np.array(E), np.array(y), names


def test_name_key_removes_counters():
    assert name_key("CreatorA_v2.mp4") == name_key("CreatorA_v1.mp4") == "creatora"


def test_near_duplicates_share_a_group():
    E, y, names = _data()
    g, info = source_groups(names, E, y)
    assert info["n_groups"] == 24 and info["largest_group"] == 5


def test_grouped_split_never_shares_a_source_and_exposes_leakage():
    from sklearn.neighbors import KNeighborsClassifier
    E, y, names = _data()
    g, _ = source_groups(names, E, y)
    for tr, te in StratifiedGroupKFold(5, shuffle=True, random_state=0).split(E, y, g):
        assert not set(g[tr]) & set(g[te])
    mk = lambda: KNeighborsClassifier(1)
    from sklearn.metrics import roc_auc_score
    rand = roc_auc_score(y, cv_oof(mk, E, y, 5, 0))
    grouped = roc_auc_score(y, cv_oof(mk, E, y, 5, 0, g))
    assert rand > 0.95 and grouped < 0.7          # a random split flatters the model, the grouped one does not


def test_too_few_files_never_raises():
    g, info = source_groups(["a.mp4", "b.mp4"], None, None)
    assert len(g) == 2
