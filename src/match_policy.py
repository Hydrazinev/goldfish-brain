"""Shared recognition decision rules for live Identify and offline replay."""

def candidates(matches, threshold, min_margin):
    first = matches[0][1] if matches else 0.0
    second = matches[1][1] if len(matches) > 1 else 0.0
    if first - second < min_margin: return []
    return [(cid, score) for cid, score in matches if score >= threshold]


def assign_one_to_one(candidates):
    pairs = sorted(((score, i, cid) for i, hits in enumerate(candidates) for cid, score in hits),
                   key=lambda p: p[0], reverse=True)
    out, taken = [None] * len(candidates), set()
    for score, i, cid in pairs:
        if out[i] is None and cid not in taken:
            out[i] = (cid, score)
            taken.add(cid)
    return out


def possible_candidate(top, margin, threshold, possible_min, min_margin, claimed):
    """The hedged tier: a face's best match just below the cut-off, if no other face already claimed that character."""
    if top is None or not (0 < possible_min < threshold) or margin < min_margin:
        return None
    cid, score = top
    return (cid, score) if cid not in claimed and possible_min <= score < threshold else None
