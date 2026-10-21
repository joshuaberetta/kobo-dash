"""Households with a members repeat, and a messy registry list in another project,
whose joins are worked out by hand (test_joins.py).

Households (alias main), each with its members (name, age, sex):

| _id | hh_id    | district | members                                  |
|-----|----------|----------|------------------------------------------|
| 1   | "HH-01"  | d1       | A 34 f, B 3 m, C 1 f                     |
| 2   | "hh02"   | d2       | D 50 m                                   |
| 3   | "HH03"   | d1       | (none)                                   |
| 4   | "HH04 "  | d2       | E 4 m, F 30 f                            |
| 5   | "HH05"   | d1       | G 70 f                                   |

Registry (alias reg): who was registered, in which village, and whether targeted.

| _id | household | village | target |
|-----|-----------|---------|--------|
| 1   | "hh01"    | v1      | yes    |
| 2   | "HH 02"   | v2      | no     |
| 3   | "HH04"    | v1      | yes    |
| 4   | "HH04"    | v3      | no     |  (registered twice)
| 5   | "HH09"    | v2      | yes    |  (no such household)

Datasets (DATASETS below), ids normalized on both sides (upper case, no spaces or
dashes): `registry`; `members`, one row per member, with its household's district
looked up from main by `_parent`; `households`, which looks up village and target
from the registry, refusing duplicates, and rolls up its members.

By hand:
- members: 7 (A B C D E F G); by district through the lookup: d1 4 (A B C G),
  d2 3 (D E F); by sex: f 4, m 3; mean age 192 / 7 = 27.4;
- households' lookup: HH01 v1 yes, HH02 v2 no; HH03 and HH05 unmatched; HH04
  ambiguous (two registry rows). Matched 2 of 5 = 40.0%; 1 duplicate key; 1 unused
  registry key (HH09). With duplicates "first", HH04 gets v1 yes: matched 3;
- the rollup: size 3, 1, 0, 2, 1; under-5s 2, 0, 0, 1, 0 (3 in all); oldest 34, 50,
  none, 30, 70; women 2, 0, 0, 1, 1. HH03 has no members: size and under-5s 0, no
  oldest. No orphans.
"""

from typing import Any


def L(text: str) -> list[str]:  # noqa: N802
    return [text]


HOUSEHOLDS: dict[str, Any] = {
    "schema": "1",
    "translations": [None],
    "survey": [
        {"type": "text", "name": "hh_id", "$xpath": "hh_id", "label": L("Household")},
        {
            "type": "select_one",
            "name": "district",
            "$xpath": "district",
            "select_from_list_name": "ds",
            "label": L("District"),
        },
        {"type": "begin_repeat", "name": "members", "$xpath": "members", "label": L("Members")},
        {"type": "text", "name": "name", "$xpath": "members/name", "label": L("Name")},
        {"type": "integer", "name": "age", "$xpath": "members/age", "label": L("Age")},
        {
            "type": "select_one",
            "name": "sex",
            "$xpath": "members/sex",
            "select_from_list_name": "sx",
            "label": L("Sex"),
        },
        {"type": "end_repeat"},
    ],
    "choices": [
        {"list_name": "ds", "name": "d1", "label": L("District 1")},
        {"list_name": "ds", "name": "d2", "label": L("District 2")},
        {"list_name": "sx", "name": "f", "label": L("Female")},
        {"list_name": "sx", "name": "m", "label": L("Male")},
    ],
}

REGISTRY: dict[str, Any] = {
    "schema": "1",
    "translations": [None],
    "survey": [
        {"type": "text", "name": "household", "$xpath": "household", "label": L("Household")},
        {
            "type": "select_one",
            "name": "village",
            "$xpath": "village",
            "select_from_list_name": "vl",
            "label": L("Village"),
        },
        {
            "type": "select_one",
            "name": "target",
            "$xpath": "target",
            "select_from_list_name": "yn",
            "label": L("Targeted"),
        },
    ],
    "choices": [
        *({"list_name": "vl", "name": v, "label": L(v.upper())} for v in ("v1", "v2", "v3")),
        {"list_name": "yn", "name": "yes", "label": L("Yes")},
        {"list_name": "yn", "name": "no", "label": L("No")},
    ],
}


def _members(*people: tuple[str, int, str]) -> list[dict[str, Any]]:
    # Kobo sends integers as text.
    return [{"members/name": n, "members/age": str(a), "members/sex": x} for n, a, x in people]


def households() -> list[dict[str, Any]]:
    def row(i, hh, district, *people):
        out = {
            "_id": i,
            "_submission_time": f"2026-02-0{i}T10:00:00",
            "_validation_status": {},
            "hh_id": hh,
            "district": district,
        }
        if people:
            out["members"] = _members(*people)
        return out

    return [
        row(1, "HH-01", "d1", ("A", 34, "f"), ("B", 3, "m"), ("C", 1, "f")),
        row(2, "hh02", "d2", ("D", 50, "m")),
        row(3, "HH03", "d1"),
        row(4, "HH04 ", "d2", ("E", 4, "m"), ("F", 30, "f")),
        row(5, "HH05", "d1", ("G", 70, "f")),
    ]  # fmt: skip


def registry() -> list[dict[str, Any]]:
    def row(i, hh, village, target):
        return {
            "_id": i,
            "_submission_time": f"2026-01-0{i}T10:00:00",
            "_validation_status": {},
            "household": hh,
            "village": village,
            "target": target,
        }

    return [
        row(1, "hh01", "v1", "yes"),
        row(2, "HH 02", "v2", "no"),
        row(3, "HH04", "v1", "yes"),
        row(4, "HH04", "v3", "no"),
        row(5, "HH09", "v2", "yes"),
    ]  # fmt: skip


CLEAN_ID = {"case": "upper", "remove": " -"}

DATASETS: list[dict[str, Any]] = [
    {
        "id": "registry",
        "from": [{"source": "reg"}],
        "steps": [{"op": "normalize", "fields": ["household"], **CLEAN_ID}],
    },
    {
        "id": "members",
        "label": "Household members",
        "from": [{"source": "main", "repeat": "members"}],
        "steps": [
            {
                "op": "lookup",
                "dataset": "main",
                "as": "hh",
                "on": [{"field": "_parent", "other": "_row"}],
                "fields": ["district"],
            }
        ],
    },
    {
        "id": "households",
        "from": [{"source": "main"}],
        "steps": [
            {"op": "normalize", "fields": ["hh_id"], **CLEAN_ID},
            {
                "op": "lookup",
                "dataset": "registry",
                "as": "reg",
                "on": [{"field": "hh_id", "other": "household"}],
                "fields": ["village", "target"],
            },
            {
                "op": "rollup",
                "dataset": "members",
                "as": "m",
                "on": [{"field": "_row", "other": "_parent"}],
                "measures": [
                    {"id": "size", "op": "count"},
                    {
                        "id": "under5",
                        "op": "count",
                        "where": [{"field": "members/age", "op": "lt", "value": 5}],
                    },
                    {"id": "oldest", "op": "max", "field": "members/age"},
                    {
                        "id": "women",
                        "op": "count",
                        "where": [{"field": "members/sex", "op": "eq", "value": "f"}],
                    },
                ],
            },
        ],
    },
]
