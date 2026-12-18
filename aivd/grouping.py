"""Source-aware validation groups (Unit 1 Lec 5 and Lec 9: an honest estimate needs a test set the model has not seen).

Videos from the same source (same creator, same scene, a re-upload or a re-encode of one clip) look alike. If one of
them is in the training part of a cross-validation fold and its twin is in the validation part, the model is rewarded
for remembering the source, not for spotting AI. The AUC then looks great and means little.

`source_groups` puts files that probably share a source into one group; `StratifiedGroupKFold` then keeps every group
on one side of each split. Up to three signals are combined (a union, as in the Team Phoenix data audit):

1. the file name with its counter removed (`creatorA_v1`, `creatorA_v2` -> `creatorA`);
2. perceptual hash of the middle keyframe: Hamming distance <= `phash_max` bits (default 10);
3. near-duplicate fingerprints: files whose frozen ResNet-18 (or, without it, training-model) embeddings are very
   close (cosine >= threshold, default 0.90).
Signals 2 and 3 only link files of the same class, and their threshold is tightened automatically when one group
would swallow more than `max_group_share` of all files (a broken fingerprint can therefore never merge everything).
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


def _link(n, close, y, cap):
    """Union-find over the pairs where `close` (n x n bool, upper triangle used) holds and the labels agree.
    Returns (dsu, n_pairs, largest group)."""
    i_idx, j_idx = np.where(np.triu(close, 1))
    d = _DSU(n)
    pairs = 0
    for a, b in zip(i_idx, j_idx):
        if y is None or y[a] == y[b]:
            d.union(int(a), int(b)); pairs += 1
    sizes = Counter(d.find(i) for i in range(n))
    return d, pairs, max(sizes.values())


def source_groups(names, embeddings=None, y=None, min_groups: int = 5, max_group_share: float = 0.25,
                  sim_threshold: float = 0.97, phashes=None, phash_max: int | None = None):
    """Return (group id per file, info dict). Never raises: on any problem every file is its own group.

    names       file names (signal 1)
    embeddings  fingerprint vectors (signal 3); cosine >= sim_threshold links two files
    phashes     64-bit perceptual hashes (signal 2); Hamming distance <= phash_max links two files
    """
    n = len(names)
    info = {"method": "none", "n_files": n, "n_groups": n, "largest_group": 1, "name_groups": 0,
            "near_duplicate_pairs": 0, "phash_pairs": 0, "note": ""}
    if n < 4:
        info["note"] = "too few files to group"
        return np.arange(n), info
    try:
        return _source_groups(names, embeddings, y, min_groups, max_group_share, sim_threshold, phashes,
                              phash_max, info)
    except Exception as e:  # noqa: BLE001
        info["note"] = f"grouping failed ({type(e).__name__}: {e}); every file is its own group"
        return np.arange(n), info


def _source_groups(names, embeddings, y, min_groups, max_group_share, sim_threshold, phashes, phash_max, info):
    n = len(names)
    cap = max(3, int(n * max_group_share))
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
    # 2. perceptual hash of the middle keyframe
    if phashes is not None and len(phashes) == n and any(h is not None for h in phashes):
        from .source_fingerprint import hamming_matrix
        D = hamming_matrix(phashes)
        np.fill_diagonal(D, 64)
        t = 10 if phash_max is None else int(phash_max)
        while True:
            trial, pairs, biggest = _link(n, D <= t, y, cap)
            if biggest <= cap or t <= 0:
                break
            t -= 2                                          # too coarse: demand closer hashes
        if biggest <= cap:
            for a, b in zip(*np.where(np.triu(D <= t, 1))):
                if y is None or y[a] == y[b]:
                    dsu.union(int(a), int(b))
            info["phash_pairs"] = pairs
            info["phash_max_distance"] = t
            if pairs:
                methods.append("pHash")
    # 3. near-duplicate fingerprints
    pairs = 0
    if embeddings is not None and len(embeddings) == n:
        E = np.asarray(embeddings, dtype=np.float32)
        E = E / np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-9)
        S = E @ E.T
        np.fill_diagonal(S, -1)
        # a pair counts as the same source when it is very close AND (only) of the same class: twins of one source
        # share their label, and a real-fake pair that looks identical would be a data problem, not a source
        thr = sim_threshold
        ok = False
        for _ in range(8):                                    # tighten until the groups are sensible
            _, _, biggest = _link(n, S > thr - 1e-9, y, cap)
            if biggest > cap:
                thr += (1 - thr) / 2                           # too coarse: demand closer matches
                continue
            ok = True
            break
        if ok:
            for a, b in zip(*np.where(np.triu(S > thr - 1e-9, 1))):
                if y is None or y[a] == y[b]:
                    dsu.union(int(a), int(b)); pairs += 1
            info["similarity_threshold"] = round(float(thr), 4)
            methods.append("near-duplicate fingerprints")
        else:
            info["note"] = "fingerprints too similar to group safely: not used"
    info["near_duplicate_pairs"] = pairs
    roots = [dsu.find(i) for i in range(n)]
    _, groups = np.unique(roots, return_inverse=True)
    sizes = Counter(groups.tolist())
    info.update(method=" + ".join(methods) or "each file on its own (no shared sources found)",
                n_groups=len(sizes), largest_group=max(sizes.values()))
    if info["largest_group"] > cap:
        info["note"] = (info["note"] + "; " if info["note"] else "") + \
            f"the combined signals made a group of {info['largest_group']} files"
    if y is not None:
        per_class = [len({g for g, lab in zip(groups, y) if lab == c}) for c in (0, 1)]
        info["groups_per_class"] = per_class
        if min(per_class) < min_groups:
            info["note"] = (info["note"] + "; " if info["note"] else "") + \
                "fewer than %d source groups in a class: random split used as a fallback" % min_groups
            info["fallback"] = True
    return groups, info


def sensitivity(names, embeddings, y, phashes, phash_values, cosine_values, max_group_share=0.25, min_groups=5):
    """Group statistics for every (pHash distance, cosine threshold) pair: shows how much the two thresholds
    matter (the answer to 'are 10 bits and 0.90 magic numbers?')."""
    rows = []
    for t in phash_values:
        for c in cosine_values:
            g, inf = source_groups(names, embeddings, y, min_groups, max_group_share, c, phashes, t)
            rows.append({"phash_max": t, "cosine": c, "groups": g, "n_groups": inf["n_groups"],
                         "largest_group": inf["largest_group"], "groups_per_class": inf.get("groups_per_class"),
                         "fallback": bool(inf.get("fallback")), "phash_used": inf.get("phash_max_distance"),
                         "cosine_used": inf.get("similarity_threshold")})
    return rows
