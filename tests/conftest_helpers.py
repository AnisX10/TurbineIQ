from dataclasses import fields, is_dataclass

import pytest


def same_record(a, b, rel: float = 1e-12) -> bool:
    """Equal records, floats to ``rel``: two TESPy networks solving the same point differ
    by about 1e-15 from run to run, so exact equality fails at random."""

    if is_dataclass(a) and type(a) is type(b):
        return all(same_record(getattr(a, f.name), getattr(b, f.name), rel) for f in fields(a))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_record(a[k], b[k], rel) for k in a)
    if isinstance(a, float) and isinstance(b, float):
        return a == pytest.approx(b, rel=rel, abs=1e-12)
    return a == b
