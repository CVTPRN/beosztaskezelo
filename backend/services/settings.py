"""Versioned business configuration: working-time rules and optimisation weights.

Each save creates a new version; the highest version is in force. Older versions stay for audit,
and generation runs / schedule versions record the version they used.
"""
from __future__ import annotations

from copy import deepcopy

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import ConfigVersion

# category: hard | soft | config. type: int | bool. Values are test defaults agreed with the client,
# NOT validated labour-law settings.
RULES_SCHEMA: dict[str, dict] = {
    "max_consecutive_days": {"label": "Maximum egymást követő munkanap", "category": "hard", "type": "int", "min": 1, "max": 14, "default": 6, "unit": "nap"},
    "preferred_consecutive_days": {"label": "Preferált egymást követő munkanap", "category": "soft", "type": "int", "min": 1, "max": 14, "default": 3, "unit": "nap"},
    "min_rest_hours": {"label": "Minimális pihenőidő két műszak között", "category": "hard", "type": "int", "min": 0, "max": 48, "default": 11, "unit": "óra"},
    "forbid_night_then_day": {"label": "Éjszakai műszak után közvetlen nappali műszak tiltása", "category": "hard", "type": "bool", "default": True,
                              "hint": "Éjszakás műszak vége után 24 órán belül nem kezdődhet nappali műszak."},
    "forbid_overlap": {"label": "Egyidejű több műszak tiltása", "category": "hard", "type": "bool", "default": True, "locked": True},
    "max_overtime_hours": {"label": "Havi túlóra felső határa (dolgozói vállalástól függetlenül)", "category": "hard", "type": "int", "min": 0, "max": 200, "default": 48, "unit": "óra"},
    "default_shift_hours": {"label": "Alapértelmezett műszakhossz", "category": "config", "type": "int", "min": 1, "max": 24, "default": 12, "unit": "óra"},
    "daily_base_hours": {"label": "Teljes munkaidős napi alap órakeret", "category": "config", "type": "int", "min": 1, "max": 12, "default": 8, "unit": "óra"},
    "carryover_enabled": {"label": "Havi óraeltérés továbbvitele a következő hónapra", "category": "config", "type": "bool", "default": True},
    "carryover_over_allowance_hours": {"label": "Túlórának nem minősülő többlet (a 12 órás műszakok kerekítése miatt)", "category": "config", "type": "int", "min": 0, "max": 24, "default": 6, "unit": "óra",
                                       "hint": "A keretet legfeljebb ennyivel meghaladó tervezett óra nem túlóra, hanem a következő hónapra továbbvitt egyenleg."},
    "carryover_max_hours": {"label": "Továbbvihető egyenleg felső határa (±)", "category": "config", "type": "int", "min": 0, "max": 200, "default": 24, "unit": "óra"},
    "wish_hours_multiplier": {"label": "Beosztásigény: a megjelölendő műszakórák szorzója", "category": "config", "type": "float", "min": 1.0, "max": 3.0,
                              "step": 0.05, "default": 1.5, "unit": "×",
                              "hint": "A dolgozónak legalább a havi munkaidőkerete ennyiszeresének megfelelő műszakot kell megjelölnie, mielőtt véglegesítheti az igényeit."},
}

WEIGHTS_SCHEMA: dict[str, dict] = {
    "shortage": {"label": "Minimumlétszám-hiány (fő-műszakonként)", "priority": 2, "default": 10000},
    "hours_under": {"label": "Munkaidőkeret alulteljesítése (óránként)", "priority": 3, "default": 60},
    "overtime": {"label": "Túlóra (óránként)", "priority": 3, "default": 90},
    "wish_off_violated": {"label": "Szabadnap-igény megsértése", "priority": 4, "default": 220},
    "wish_leave_violated": {"label": "Jóvá nem hagyott szabadságigény megsértése", "priority": 4, "default": 400},
    "wish_shift_fulfilled": {"label": "Megjelölt műszakra beosztás (jutalom)", "priority": 4, "default": 120},
    "wish_shift_other": {"label": "Nem megjelölt műszakra beosztás (büntetés)", "priority": 4, "default": 40},
    "long_block": {"label": "Preferáltnál hosszabb munkablokk (naponként)", "priority": 5, "default": 70},
    "night_fairness": {"label": "Éjszakai műszakok egyenlőtlensége", "priority": 5, "default": 40},
    "weekend_fairness": {"label": "Hétvégi műszakok egyenlőtlensége", "priority": 5, "default": 40},
    "fill_to_max": {"label": "Kapacitás feltöltése a maximumig (jutalom fő-műszakonként)", "priority": 6, "default": 2},
}
SOLVER_SCHEMA: dict[str, dict] = {
    "time_limit_s": {"label": "Futási időkorlát", "default": 60, "min": 5, "max": 900, "unit": "mp"},
    "random_seed": {"label": "Véletlenmag (reprodukálhatóság)", "default": 42, "min": 0, "max": 1_000_000},
    "workers": {"label": "Párhuzamos keresőszálak", "default": 8, "min": 1, "max": 16},
}


def rule_defaults() -> dict:
    return {k: v["default"] for k, v in RULES_SCHEMA.items()}


def weight_defaults() -> dict:
    return {**{k: v["default"] for k, v in WEIGHTS_SCHEMA.items()}, **{k: v["default"] for k, v in SOLVER_SCHEMA.items()}}


DEFAULTS = {"rules": rule_defaults, "weights": weight_defaults}
SCHEMAS = {"rules": RULES_SCHEMA, "weights": {**WEIGHTS_SCHEMA, **SOLVER_SCHEMA}}


def validate(kind: str, data: dict) -> dict:
    schema = SCHEMAS[kind]
    unknown = set(data) - set(schema)
    if unknown:
        raise ValueError("Ismeretlen beállítás: " + ", ".join(sorted(unknown)))
    out = DEFAULTS[kind]()
    for key, value in data.items():
        spec = schema[key]
        if spec.get("locked") and value != spec["default"]:
            raise ValueError(f"{spec['label']}: ez a szabály nem kapcsolható ki.")
        if spec.get("type") == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{spec['label']}: igen/nem értéket adj meg.")
        elif spec.get("type") == "float":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
                raise ValueError(f"{spec['label']}: számot adj meg.")
            value = round(float(value), 2)
            lo, hi = spec.get("min", 0), spec.get("max", 1_000_000)
            if not lo <= value <= hi:
                raise ValueError(f"{spec['label']}: {lo:g} és {hi:g} közötti érték adható meg.")
        else:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
                raise ValueError(f"{spec['label']}: egész számot adj meg.")
            value = int(value)
            lo, hi = spec.get("min", 0), spec.get("max", 1_000_000)
            if not lo <= value <= hi:
                raise ValueError(f"{spec['label']}: {lo} és {hi} közötti érték adható meg.")
        out[key] = value
    if kind == "rules" and out["preferred_consecutive_days"] > out["max_consecutive_days"]:
        raise ValueError("A preferált egymást követő munkanapok száma nem lehet nagyobb a kötelező maximumnál.")
    return out


def current(db: Session, kind: str) -> tuple[int, dict]:
    row = db.scalars(select(ConfigVersion).where(ConfigVersion.kind == kind).order_by(ConfigVersion.version.desc()).limit(1)).first()
    if not row:
        return 0, DEFAULTS[kind]()
    data = DEFAULTS[kind]()
    # keys removed from the schema in later versions (e.g. preferred_position) are ignored
    data.update({k: v for k, v in (row.data or {}).items() if k in data})
    return row.version, data


def save(db: Session, kind: str, data: dict, author_id: int | None, note: str = "") -> ConfigVersion:
    clean = validate(kind, deepcopy(data))
    version = (db.scalar(select(func.max(ConfigVersion.version)).where(ConfigVersion.kind == kind)) or 0) + 1
    row = ConfigVersion(kind=kind, version=version, data=clean, author_id=author_id, note=note)
    db.add(row)
    db.flush()
    return row
