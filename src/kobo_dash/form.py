"""A form's questions, from the asset `content` the poller stores (form_versions).

Trimmed from kobo-mcp's formcontent/describe.py, which has the full rules (KB §4.3):
translated columns are arrays parallel to `content.translations` (`[null]` when there
is one language), rows carry `$xpath` (the flat submission key), and Kobo writes both
`begin_group` and `begin group`. Score and rank blocks become select_one questions.
"""

import re
from dataclasses import dataclass, field
from typing import Any

_OPENERS = {
    "begin_group": "group",
    "begin_repeat": "repeat",
    "begin_score": "group",
    "begin_rank": "group",
}
_CLOSERS = {"end_group", "end_repeat", "end_score", "end_rank"}
_MATRIX_BLOCKS = {"begin_score": "kobo--score-choices", "begin_rank": "kobo--rank-items"}
_MATRIX_ROWS = {"score__row", "rank__level"}
_ISO_CODE = re.compile(r"\(([a-z]{2,3}(?:-[a-z0-9]+)?)\)\s*$", re.IGNORECASE)

# What the engine does with each question type.
SELECT_ONE, SELECT_MULTIPLE, NUMBER, DATE, TEXT, GEO, NONE = (
    "select_one",
    "select_multiple",
    "number",
    "date",
    "text",
    "geo",
    "none",
)
_KINDS = {
    "select_one": SELECT_ONE,
    "select_multiple": SELECT_MULTIPLE,
    "integer": NUMBER,
    "decimal": NUMBER,
    "range": NUMBER,
    "date": DATE,
    "datetime": DATE,
    "start": DATE,
    "end": DATE,
    "today": DATE,
    "text": TEXT,
    "calculate": TEXT,
    "barcode": TEXT,
    "time": TEXT,
    "deviceid": TEXT,
    "username": TEXT,
    "geopoint": GEO,
}
# Submission metadata widgets may use, with their kind.
META = {
    "_geolocation": GEO,
    "_submission_time": DATE,
    "_submitted_by": TEXT,
    "_validation_status": SELECT_ONE,
    "__version__": TEXT,
}
# What people call the metadata fields (the editor's pickers, the about widget).
META_LABELS = {
    "_submission_time": "Submission time",
    "_geolocation": "Location (the form's first geopoint)",
    "_submitted_by": "Submitted by (username)",
    "_validation_status": "Validation status",
    "__version__": "Form version",
}
VALIDATION_CHOICES = {
    "validation_status_approved": "Approved",
    "validation_status_not_approved": "Not approved",
    "validation_status_on_hold": "On hold",
}


def norm_type(raw: Any) -> tuple[str, str | None]:
    text = str(raw or "").strip()
    if text in ("begin group", "end group", "begin repeat", "end repeat"):
        return text.replace(" ", "_"), None
    head, _, rest = text.partition(" ")
    return head, (rest.strip() or None)


def translations(content: dict[str, Any]) -> list[str | None]:
    value = content.get("translations")
    return list(value) if isinstance(value, list) and value else [None]


def language_index(content: dict[str, Any], wanted: str | None) -> int:
    """A language name, ISO code or bare name; else the default language, else 0."""
    names = translations(content)
    if wanted:
        w = wanted.strip().lower()
        for i, name in enumerate(names):
            if name is None:
                continue
            code = _ISO_CODE.search(name)
            if (
                name.lower() == w
                or name.lower().split(" (")[0] == w
                or (code and code.group(1).lower() == w)
            ):
                return i
    settings = content.get("settings")
    if isinstance(settings, list):
        settings = settings[0] if settings and isinstance(settings[0], dict) else {}
    default = settings.get("default_language") if isinstance(settings, dict) else None
    return next((i for i, n in enumerate(names) if default and n == default), 0)


def text_in(value: Any, index: int) -> str | None:
    if isinstance(value, list):
        if 0 <= index < len(value) and value[index] not in (None, ""):
            return str(value[index])
        return next((str(v) for v in value if v not in (None, "")), None)
    return None if value in (None, "") else str(value)


@dataclass
class Question:
    xpath: str
    type: str
    kind: str
    label: str | None
    list_name: str | None = None
    repeat: str | None = None
    # choice name -> label, in form order
    choices: dict[str, str] = field(default_factory=dict)
    # "table" for a column of an uploaded table (tables.py): its answers are the
    # owner's data, flagged when shown as written.
    origin: str | None = None


@dataclass
class Form:
    language: str | None
    languages: list[str | None]
    questions: dict[str, Question]

    def get(self, xpath: str) -> Question | None:
        if xpath in self.questions:
            return self.questions[xpath]
        if xpath in META:
            choices = VALIDATION_CHOICES if xpath == "_validation_status" else {}
            return Question(xpath, xpath, META[xpath], None, choices=dict(choices))
        return None


def build(content: dict[str, Any], language: str | None = None) -> Form:
    idx = language_index(content, language)
    names = translations(content)
    choices: dict[str, dict[str, str]] = {}
    for row in content.get("choices") or []:
        if not isinstance(row, dict):
            continue
        list_name = row.get("list_name") or row.get("list")
        name = row.get("name") if row.get("name") is not None else row.get("$autovalue")
        if not list_name or name is None:
            continue
        label = text_in(row.get("label"), idx) or str(name)
        choices.setdefault(str(list_name), {})[str(name)] = label

    questions: dict[str, Question] = {}
    stack: list[tuple[str, str]] = []
    block_list: str | None = None
    for row in content.get("survey") or []:
        if not isinstance(row, dict):
            continue
        rtype, arg = norm_type(row.get("type"))
        if rtype in _CLOSERS:
            if stack:
                stack.pop()
            continue
        name = row.get("name") or row.get("$autoname")
        parent = stack[-1][1] if stack else None
        xpath = row.get("$xpath") or "/".join(p for p in (parent, name) if p)
        if rtype in _MATRIX_ROWS:
            rtype, arg = "select_one", block_list
            xpath = "/".join(p for p in (parent, name) if p)
        if not xpath:
            continue
        if rtype in _MATRIX_BLOCKS:
            block_list = str(row.get(_MATRIX_BLOCKS[rtype]) or "") or None
        if rtype in _OPENERS:
            stack.append((_OPENERS[rtype], xpath))
            continue
        list_name = row.get("select_from_list_name") or (
            arg if rtype.startswith("select_") else None
        )
        kind = _KINDS.get(rtype, NONE)
        questions[xpath] = Question(
            xpath=xpath,
            type=rtype,
            kind=kind,
            label=text_in(row.get("label"), idx),
            list_name=str(list_name) if list_name else None,
            repeat=next((x for k, x in reversed(stack) if k == "repeat"), None),
            choices=dict(choices.get(str(list_name), {})) if list_name else {},
        )
    return Form(language=names[idx], languages=names, questions=questions)
