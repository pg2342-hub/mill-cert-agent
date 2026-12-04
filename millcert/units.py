"""Unit handling. Claude reports values with the unit printed on the cert; code converts."""

MPA_PER_KSI = 6.894757


def to_ksi(value: float | None, unit: str | None) -> float | None:
    if value is None:
        return None
    u = (unit or "").strip().lower()
    if u in ("ksi", ""):
        return float(value)
    if u == "psi":
        return float(value) / 1000.0
    if u in ("mpa", "n/mm2", "n/mm²"):
        return float(value) / MPA_PER_KSI
    raise ValueError(f"unknown strength unit {unit!r}")


def gauge_inches(gauge: str | None) -> float | None:
    """Elongation gauge length in inches. 50 mm counts as 2 in. and 200 mm as 8 in., as mills report them."""
    g = (gauge or "").strip().lower().replace(" ", "")
    return {"2in": 2.0, "50mm": 2.0, "8in": 8.0, "200mm": 8.0}.get(g)


def thickness_in(value: float | None, unit: str | None) -> float | None:
    if value is None:
        return None
    u = (unit or "in").strip().lower()
    if u in ("in", "inch", "inches", '"'):
        return float(value)
    if u == "mm":
        return float(value) / 25.4
    raise ValueError(f"unknown thickness unit {unit!r}")
