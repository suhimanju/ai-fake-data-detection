"""Source-aware validation groups (Unit 1 Lec 5 and Lec 9: an honest estimate needs a test set the model has not seen).

Videos from the same source (same creator, same scene, a re-upload or a re-encode of one clip) look alike. If one of
them is in the training part of a cross-validation fold and its twin is in the validation part, the model is rewarded
for remembering the source, not for spotting AI. The AUC then looks great and means little.

`source_groups` puts files that probably share a source into one group; `StratifiedGroupKFold` then keeps every group
on one side of each split. Two signals are combined (a union of both):

1. the file name with its counter removed (`creatorA_v1`, `creatorA_v2` -> `creatorA`);
2. near-duplicate fingerprints: files whose pretrained-model embeddings are very close (cosine distance below a
   threshold that is lowered or raised until the groups are neither one big blob nor all single files).
"""
from __future__ import annotations

import re
from collections import Counter

import numpy as np

_STEM = re.compile(r"(\.[A-Za-z0-9]{2,4})+$")
_COUNTER = re.compile(r"([_\-\s.]*(v|ver|copy|part|clip|reel|video|vid|take|no|n)?[_\-\s.]*\d+)+$", re.I)


def name_key(filename: str) -> str:
    """'CreatorA_v2.mp4' -> 'creatora'; 'reel_0012.mp4' -> 'reel' (too common: callers ignore giant groups)."""
    stem = _STEM.sub("", str(filename))
    key = _COUNTER.sub("", stem).strip("_- .").lower()
    return key or stem.lower()


class _DSU:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def source_groups(names, embeddings=None, y=None, min_groups: int = 5, max_group_share: float = 0.25,
                  sim_threshold: float = 0.97):
    """Return (group id per file, info dict). Never raises: on any problem every file is its own group."""
    n = len(names)
    info = {"method": "none", "n_files": n, "n_groups": n, "largest_group": 1, "name_groups": 0,
            "near_duplicate_pairs": 0, "note": ""}
    if n < 4:
        info["note"] = "too few files to group"
        return np.arange(n), info
    dsu = _DSU(n)
    # 1. same file-name stem (ignored when one stem would swallow a quarter of all files, e.g. 'reel_001...')
    keys = [name_key(x) for x in names]
    counts = Counter(keys)
    named = 0
    first = {}
    for i, k in enumerate(keys):
        if 1 < counts[k] <= max(2, int(n * max_group_share)):
            if k in first:
                dsu.union(first[k], i); named += 1
            else:
                first[k] = i
    info["name_groups"] = named
    methods = ["file name"] if named else []
    # 2. near-duplicate fingerprints
    pairs = 0
    if embeddings is not None and len(embeddings) == n:
        E = np.asarray(embeddings, dtype=np.float32)
        E = E / np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-9)
        S = E @ E.T
        np.fill_diagonal(S, -1)
        # a pair counts as the same source when it is very close AND (only) of the same class: twins of one source
        # share their label, and a real-fake pair that looks identical would be a data problem, not a source
        thr = sim_threshold
        for _ in range(8):                                    # relax or tighten until the groups are sensible
            i_idx, j_idx = np.where(np.triu(S > thr, 1))
            trial = _DSU(n)
            for a, b in zip(i_idx, j_idx):
                if y is None or y[a] == y[b]:
                    trial.union(int(a), int(b))
            sizes = Counter(trial.find(i) for i in range(n))
            biggest = max(sizes.values())
            if biggest > max(3, int(n * max_group_share)):
                thr += (1 - thr) / 2                           # too coarse: demand closer matches
                continue
            break
        else:
            trial = _DSU(n)
        for a, b in zip(*np.where(np.triu(S > thr, 1))):
            if y is None or y[a] == y[b]:
                dsu.union(int(a), int(b)); pairs += 1
        info["similarity_threshold"] = round(float(thr), 4)
        methods.append("near-duplicate fingerprints")
    info["near_duplicate_pairs"] = pairs
    roots = [dsu.find(i) for i in range(n)]
    _, groups = np.unique(roots, return_inverse=True)
    sizes = Counter(groups.tolist())
    info.update(method=" + ".join(methods) or "each file on its own (no shared sources found)",
                n_groups=len(sizes), largest_group=max(sizes.values()))
    if y is not None:
        per_class = [len({g for g, lab in zip(groups, y) if lab == c}) for c in (0, 1)]
        info["groups_per_class"] = per_class
        if min(per_class) < min_groups:
            info["note"] = "fewer than %d source groups in a class: random split used as a fallback" % min_groups
            info["fallback"] = True
    return groups, info
