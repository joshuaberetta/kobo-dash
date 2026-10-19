"""Step 6's form and six submissions, worked out by hand (test_widgets.py).

| _id | q1 (agree scale) | q2 | first | second | third | loc                | area |
|-----|------------------|----|-------|--------|-------|--------------------|------|
| 1   | sa               | a  | swim  | golf   | tennis| -1.2921 36.8219    | N1   |
| 2   | a                | a  | golf  | swim   |       | -1.2924 36.8217    | N1   |
| 3   | n                | d  | swim  | tennis | golf  | -1.2600 36.8000    | S1   |
| 4   | d                | sd | tennis|        |       | 0 0 0 0 (unset)    | S1   |
| 5   | sa               | n  | swim  | golf   |       | nonsense           | N1   |
| 6   |                  | a  |       |        |       |                    | XX   |

Scale sd < d < n < a < sa (levels 1-5).
- q1 (5 answered): sa 2, a 1, n 1, d 1 -> 40/20/20/20; mean level (5+4+3+2+5)/5 = 3.8 -> a.
- q2 (6 answered): a 3, d 1, sd 1, n 1 -> a 50.0, d 16.7, sd 16.7, n 16.7.
- Borda 3/2/1: swim 3+2+3+3 = 11 (first 3), golf 2+3+1+2 = 8 (first 1), tennis 1+2+3 = 6 (first 1).
- loc (central Nairobi) at precision 2: (-1.29, 36.82) x2, (-1.26, 36.8) x1; row 4 is an
  unset fix and row 5 garbled: 2 invalid; row 6 unanswered.
- area: N1 3, S1 2, XX 1 (not in the layer).
"""

from typing import Any

CONTENT: dict[str, Any] = {
    "schema": "1",
    "translations": [None],
    "survey": [
        {
            "type": "select_one",
            "name": "q1",
            "$xpath": "q1",
            "select_from_list_name": "ag",
            "label": ["Sport is good for me"],
        },
        {
            "type": "select_one",
            "name": "q2",
            "$xpath": "q2",
            "select_from_list_name": "ag",
            "label": ["I play enough"],
        },
        {
            "type": "select_one",
            "name": "first",
            "$xpath": "first",
            "select_from_list_name": "sp",
            "label": ["First choice"],
        },
        {
            "type": "select_one",
            "name": "second",
            "$xpath": "second",
            "select_from_list_name": "sp",
            "label": ["Second choice"],
        },
        {
            "type": "select_one",
            "name": "third",
            "$xpath": "third",
            "select_from_list_name": "sp",
            "label": ["Third choice"],
        },
        {"type": "geopoint", "name": "loc", "$xpath": "loc", "label": ["Where"]},
        {
            "type": "select_one",
            "name": "area",
            "$xpath": "area",
            "select_from_list_name": "ar",
            "label": ["Area"],
        },
        {"type": "text", "name": "note", "$xpath": "note", "label": ["Note"]},
    ],
    "choices": [
        *(
            {"list_name": "ag", "name": n, "label": [label]}
            for n, label in (
                ("sd", "Strongly disagree"),
                ("d", "Disagree"),
                ("n", "Neutral"),
                ("a", "Agree"),
                ("sa", "Strongly agree"),
            )
        ),
        *({"list_name": "sp", "name": n, "label": [n.title()]} for n in ("swim", "golf", "tennis")),
        *(
            {"list_name": "ar", "name": n, "label": [label]}
            for n, label in (("N1", "North"), ("S1", "South"), ("XX", "Elsewhere"))
        ),
    ],
}

_ROWS = [
    (1, "sa", "a", "swim", "golf", "tennis", "-1.2921 36.8219 1700 5", "N1"),
    (2, "a", "a", "golf", "swim", None, "-1.2924 36.8217 1700 5", "N1"),
    (3, "n", "d", "swim", "tennis", "golf", "-1.2600 36.8000 1700 5", "S1"),
    (4, "d", "sd", "tennis", None, None, "0 0 0 0", "S1"),
    (5, "sa", "n", "swim", "golf", None, "nonsense", "N1"),
    (6, None, "a", None, None, None, None, "XX"),
]
KEYS = ("_id", "q1", "q2", "first", "second", "third", "loc", "area")


def rows() -> list[dict[str, Any]]:
    return [{k: v for k, v in zip(KEYS, r, strict=True) if v is not None} for r in _ROWS]


def square(code: str, name: str, lon: float, lat: float, size: float = 0.03) -> dict[str, Any]:
    ring = [[lon, lat], [lon + size, lat], [lon + size, lat + size], [lon, lat + size], [lon, lat]]
    return {
        "type": "Feature",
        "properties": {"pcode": code, "name": name, "secret": "x"},
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }


GEOJSON = {
    "type": "FeatureCollection",
    "features": [
        square("N1", "North", 36.80, -1.31),
        square("S1", "South", 36.785, -1.28),
    ],
}

# A custom widget: shows the top-ranked sport, from the data the parent page sends.
HTML = (
    "<p id='out'>waiting</p><script>addEventListener('dash:data', e => {"
    "document.getElementById('out').textContent = 'Top: ' + e.detail.rank.items[0].label;"
    "});</script>"
)

SPEC = {
    "schema": 1,
    "title": "More widgets",
    "pages": [
        {
            "id": "p",
            "rows": [
                {
                    "widgets": [
                        {
                            "id": "likert",
                            "type": "matrix",
                            "title": "How people feel",
                            "fields": ["q1", "q2"],
                            "options": {"order": ["sd", "d", "n", "a", "sa"], "diverging": True},
                        },
                        {
                            "id": "level",
                            "type": "kpi",
                            "title": "Average agreement",
                            "measure": {
                                "op": "ordinal_mean",
                                "field": "q1",
                                "order": ["sd", "d", "n", "a", "sa"],
                            },
                        },
                    ]
                },
                {
                    "widgets": [
                        {
                            "id": "q1bar",
                            "type": "bar",
                            "title": "Sport is good for me",
                            "field": "q1",
                            "options": {"ordinal": True, "order": ["sd", "d", "n", "a", "sa"]},
                        },
                        {
                            "id": "rank",
                            "type": "ranking",
                            "title": "Favourite sports",
                            "fields": ["first", "second", "third"],
                        },
                    ]
                },
                {
                    "widgets": [
                        {
                            "id": "where",
                            "type": "map",
                            "title": "Where answers came from",
                            "field": "loc",
                            "options": {"boundary": "areas"},
                        },
                        {
                            "id": "areas",
                            "type": "choropleth",
                            "title": "Answers by area",
                            "field": "area",
                            "boundary": "areas",
                        },
                    ]
                },
                {
                    "widgets": [
                        {
                            "id": "own",
                            "type": "custom",
                            "title": "Made by hand",
                            "uses": ["rank"],
                            "height": 140,
                            "html": HTML,
                        },
                    ]
                },
            ],
        }
    ],
}
