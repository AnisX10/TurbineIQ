import pytest


def same_record(a, b, rel: float = 1e-12) -> bool:
    """Equal records, floats to ``rel``: two TESPy networks solving the same point differ
    by about 1e-15 from run to run, so exact equality fails at random."""

    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_record(a[k], b[k], rel) for k in a)
    if isinstance(a, float) and isinstance(b, float):
        return a == pytest.approx(b, rel=rel, abs=1e-12)
    return a == b
