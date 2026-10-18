"""A small form and ten submissions whose numbers are worked out by hand (test_engine.py).

| _id | sport  | played           | hours | region | joined     | comment |
|-----|--------|------------------|-------|--------|------------|---------|
| 1   | swim   | swim golf        | 2     | north  | 2026-10-01 | great   |
| 2   | golf   | golf             | 5     | south  | 2026-10-01 |         |
| 3   | swim   | swim             | 1     | north  | 2026-10-02 | ok      |
| 4   | tennis | tennis swim      | 3     | south  | 2026-10-05 | great   |
| 5   | swim   |                  | 4     | north  | 2026-10-08 |         |
| 6   |        | golf tennis      |       | south  | 2026-10-08 | ok      |
| 7   | golf   | swim golf tennis | 2     | north  |            |         |
| 8   | swim   | swim             | 10    | south  | 2026-10-15 | great   |
| 9   | tennis |                  | x     | north  | 2026-10-15 |         |
| 10  | swim   | golf             | 3     | south  | 2026-10-31 | fine    |
"""

from typing import Any

EN_ES = ["English (en)", "Español (es)"]


def L(en: str, es: str | None = None) -> list[str]:  # noqa: N802
    return [en, es or en]


CONTENT: dict[str, Any] = {
    "schema": "1",
    "translations": EN_ES,
    "translated": ["label"],
    "settings": {"default_language": "English (en)"},
    "survey": [
        {"type": "begin_group", "name": "g", "$xpath": "g", "label": L("About you")},
        {
            "type": "select_one",
            "name": "sport",
            "$xpath": "g/sport",
            "select_from_list_name": "sp",
            "label": L("Main sport", "Deporte principal"),
        },
        {
            "type": "select_multiple",
            "name": "played",
            "$xpath": "g/played",
            "select_from_list_name": "sp",
            "label": L("Sports played"),
        },
        {"type": "end_group"},
        {"type": "integer", "name": "hours", "$xpath": "hours", "label": L("Hours")},
        {
            "type": "select_one",
            "name": "region",
            "$xpath": "region",
            "select_from_list_name": "rg",
            "label": L("Region"),
        },
        {"type": "date", "name": "joined", "$xpath": "joined", "label": L("Joined")},
        {"type": "text", "name": "comment", "$xpath": "comment", "label": L("Comment")},
        {"type": "begin_repeat", "name": "kids", "$xpath": "kids", "label": L("Kids")},
        {"type": "integer", "name": "age", "$xpath": "kids/age", "label": L("Age")},
        {"type": "end_repeat"},
    ],
    "choices": [
        {"list_name": "sp", "name": "swim", "label": L("Swimming", "Natación")},
        {"list_name": "sp", "name": "golf", "label": L("Golf")},
        {"list_name": "sp", "name": "tennis", "label": L("Tennis", "Tenis")},
        {"list_name": "rg", "name": "north", "label": L("North", "Norte")},
        {"list_name": "rg", "name": "south", "label": L("South", "Sur")},
    ],
}

_TABLE = [
    (1, "swim", "swim golf", "2", "north", "2026-10-01", "great"),
    (2, "golf", "golf", "5", "south", "2026-10-01", None),
    (3, "swim", "swim", "1", "north", "2026-10-02", "ok"),
    (4, "tennis", "tennis swim", "3", "south", "2026-10-05", "great"),
    (5, "swim", None, "4", "north", "2026-10-08", None),
    (6, None, "golf tennis", None, "south", "2026-10-08", "ok"),
    (7, "golf", "swim golf tennis", "2", "north", None, None),
    (8, "swim", "swim", "10", "south", "2026-10-15", "great"),
    (9, "tennis", None, "x", "north", "2026-10-15", None),
    (10, "swim", "golf", "3", "south", "2026-10-31", "fine"),
]
KEYS = ("_id", "g/sport", "g/played", "hours", "region", "joined", "comment")


def rows() -> list[dict[str, Any]]:
    out = []
    for values in _TABLE:
        row = {k: v for k, v in zip(KEYS, values, strict=True) if v is not None}
        row["_submission_time"] = f"{values[5] or '2026-10-20'}T09:00:00"
        row["_validation_status"] = {"uid": "validation_status_approved"} if values[0] % 2 else {}
        out.append(row)
    return out
