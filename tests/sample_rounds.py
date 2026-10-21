"""Two rounds of a household survey whose merged numbers are worked out by hand
(test_datasets.py). Round 2 renamed two questions, coded "borehole_pump" as
"borehole", added an "east" region and a test question, and visited HH002 twice.

Round 1 (alias main):

| _id | hh_code   | region | water/q_source | hh_size | _submission_time    |
|-----|-----------|--------|----------------|---------|---------------------|
| 1   | "hh-001 " | north  | borehole_pump  | 4       | 2026-01-10T09:00:00 |
| 2   | HH002     | south  | river          | 6       | 2026-01-11T09:00:00 |
| 3   | "hh 003"  | north  | tap            | 3       | 2026-01-12T09:00:00 |
| 4   | HH004     | south  | borehole_pump  | 5       | 2026-01-13T09:00:00 |
| 5   | HH005     | north  | well (no such choice) | 2 | 2026-01-14T09:00:00 |

Round 2 (alias r2):

| _id | hh_id    | region | water_source | hh_size | test | _submission_time    |
|-----|----------|--------|--------------|---------|------|---------------------|
| 1   | HH001    | north  | borehole     | 5       | no   | 2026-03-01T09:00:00 |
| 2   | HH002    | south  | river        | 6       | no   | 2026-03-02T09:00:00 |
| 3   | HH002    | south  | tap          | 7       | no   | 2026-03-05T09:00:00 |
| 4   | HH006    | east   | rain         | 2       | no   | 2026-03-06T09:00:00 |
| 5   | HH007    | north  | tap          | 3       | yes  | 2026-03-07T09:00:00 |
| 6   | "hh-008" | south  | piped (no such choice) | 4 | no | 2026-03-08T09:00:00 |

The dataset `rounds` (ROUNDS below): round 1 renames hh_code -> hh_id and
water/q_source -> water_source and recodes borehole_pump -> borehole; round 2 keeps
test != yes (drops _id 5); then every hh_id is normalized (trim, upper, no spaces or
dashes) and households deduplicated per round, keeping the latest visit.

By hand:
- rows: 5 from round 1, 5 from round 2 after the test is dropped, 9 after the dedupe
  (HH002's earlier round 2 visit goes: it keeps tap and 7);
- hh_id: HH001 HH002 HH003 HH004 HH005 | HH001 HH002 HH006 HH008;
- water_source by round: Round 1 borehole 2, river 1, tap 1, well 1 (not in the
  form); Round 2 borehole 1, tap 1, rain 1, piped 1 (not in the form);
- mean hh_size: (4+6+3+5+2 + 5+7+2+4) / 9 = 38 / 9 = 4.2 (1 decimal);
- region = north: round 1 _ids 1, 3, 5 and round 2 HH001: 4 households;
- the report: the recode didn't cover "well" (1 row); round 1 lacks `test`; the
  where dropped 1 row; the dedupe removed 1 row, 1 key repeated.
"""

from typing import Any


def L(text: str) -> list[str]:  # noqa: N802
    return [text]


def _choices(name: str, *pairs: tuple[str, str]) -> list[dict[str, Any]]:
    return [{"list_name": name, "name": n, "label": L(label)} for n, label in pairs]


ROUND1: dict[str, Any] = {
    "schema": "1",
    "translations": [None],
    "survey": [
        {"type": "text", "name": "hh_code", "$xpath": "hh_code", "label": L("Household")},
        {
            "type": "select_one",
            "name": "region",
            "$xpath": "region",
            "select_from_list_name": "rg",
            "label": L("Region"),
        },
        {"type": "begin_group", "name": "water", "$xpath": "water", "label": L("Water")},
        {
            "type": "select_one",
            "name": "q_source",
            "$xpath": "water/q_source",
            "select_from_list_name": "ws",
            "label": L("Main water source"),
        },
        {"type": "end_group"},
        {"type": "integer", "name": "hh_size", "$xpath": "hh_size", "label": L("People")},
    ],
    "choices": [
        *_choices("rg", ("north", "North"), ("south", "South")),
        *_choices("ws", ("borehole_pump", "Borehole pump"), ("river", "River"), ("tap", "Tap")),
    ],
}

ROUND2: dict[str, Any] = {
    "schema": "1",
    "translations": [None],
    "survey": [
        {"type": "text", "name": "hh_id", "$xpath": "hh_id", "label": L("Household id")},
        {
            "type": "select_one",
            "name": "region",
            "$xpath": "region",
            "select_from_list_name": "rg",
            "label": L("Region"),
        },
        {
            "type": "select_one",
            "name": "water_source",
            "$xpath": "water_source",
            "select_from_list_name": "ws",
            "label": L("Water source"),
        },
        {"type": "integer", "name": "hh_size", "$xpath": "hh_size", "label": L("People")},
        {
            "type": "select_one",
            "name": "test",
            "$xpath": "test",
            "select_from_list_name": "yn",
            "label": L("Test submission?"),
        },
    ],
    "choices": [
        *_choices("rg", ("north", "North"), ("south", "South"), ("east", "East")),
        *_choices(
            "ws", ("borehole", "Borehole"), ("river", "River"), ("tap", "Tap"), ("rain", "Rain")
        ),
        *_choices("yn", ("yes", "Yes"), ("no", "No")),
    ],
}


def _row(i: int, when: str, **answers: Any) -> dict[str, Any]:
    return {"_id": i, "_submission_time": when, "_validation_status": {}, **answers}


def round1() -> list[dict[str, Any]]:
    return [
        _row(1, "2026-01-10T09:00:00", hh_code="hh-001 ", region="north", hh_size=4,
             **{"water/q_source": "borehole_pump"}),
        _row(2, "2026-01-11T09:00:00", hh_code="HH002", region="south", hh_size=6,
             **{"water/q_source": "river"}),
        _row(3, "2026-01-12T09:00:00", hh_code="hh 003", region="north", hh_size=3,
             **{"water/q_source": "tap"}),
        _row(4, "2026-01-13T09:00:00", hh_code="HH004", region="south", hh_size=5,
             **{"water/q_source": "borehole_pump"}),
        _row(5, "2026-01-14T09:00:00", hh_code="HH005", region="north", hh_size=2,
             **{"water/q_source": "well"}),
    ]  # fmt: skip


def round2() -> list[dict[str, Any]]:
    return [
        _row(1, "2026-03-01T09:00:00", hh_id="HH001", region="north", water_source="borehole",
             hh_size=5, test="no"),
        _row(2, "2026-03-02T09:00:00", hh_id="HH002", region="south", water_source="river",
             hh_size=6, test="no"),
        _row(3, "2026-03-05T09:00:00", hh_id="HH002", region="south", water_source="tap",
             hh_size=7, test="no"),
        _row(4, "2026-03-06T09:00:00", hh_id="HH006", region="east", water_source="rain",
             hh_size=2, test="no"),
        _row(5, "2026-03-07T09:00:00", hh_id="HH007", region="north", water_source="tap",
             hh_size=3, test="yes"),
        _row(6, "2026-03-08T09:00:00", hh_id="hh-008", region="south", water_source="piped",
             hh_size=4, test="no"),
    ]  # fmt: skip


ROUNDS: dict[str, Any] = {
    "id": "rounds",
    "label": "Both rounds",
    "from": [
        {
            "source": "main",
            "round": "Round 1",
            "steps": [
                {"op": "rename", "fields": {"hh_code": "hh_id", "water/q_source": "water_source"}},
                {
                    "op": "recode",
                    "field": "water_source",
                    "map": {"borehole_pump": "borehole"},
                    "labels": {"borehole": "Borehole"},
                },
            ],
        },
        {
            "source": "r2",
            "round": "Round 2",
            "steps": [
                {"op": "where", "conditions": [{"field": "test", "op": "ne", "value": "yes"}]}
            ],
        },
    ],
    "steps": [
        {"op": "normalize", "fields": ["hh_id"], "case": "upper", "remove": " -"},
        {"op": "dedupe", "by": ["hh_id", "_round"], "keep": "latest"},
    ],
}
