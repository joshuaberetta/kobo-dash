"""form.py: questions, labels by language, choices, repeats and metadata."""

from kobo_dash import form as forms
from tests.sample import CONTENT


def test_questions_and_kinds():
    f = forms.build(CONTENT)
    assert f.language == "English (en)"
    assert [q.xpath for q in f.questions.values()] == [
        "g/sport",
        "g/played",
        "hours",
        "region",
        "joined",
        "comment",
        "kids/age",
    ]
    assert f.get("g/sport").kind == forms.SELECT_ONE
    assert f.get("g/played").kind == forms.SELECT_MULTIPLE
    assert f.get("hours").kind == forms.NUMBER
    assert f.get("joined").kind == forms.DATE
    assert f.get("kids/age").repeat == "kids"
    assert f.get("g/sport").choices == {"swim": "Swimming", "golf": "Golf", "tennis": "Tennis"}


def test_languages_by_name_code_or_bare_name():
    for wanted in ("Español (es)", "es", "Español"):
        f = forms.build(CONTENT, wanted)
        assert f.language == "Español (es)"
        assert f.get("g/sport").label == "Deporte principal"
        assert f.get("g/sport").choices["swim"] == "Natación"
    # Missing translations fall back to the first non-empty one.
    assert forms.build(CONTENT, "es").get("hours").label == "Hours"
    assert forms.build(CONTENT, "fr").language == "English (en)"


def test_metadata_fields():
    f = forms.build(CONTENT)
    assert f.get("_submission_time").kind == forms.DATE
    assert f.get("_validation_status").choices["validation_status_approved"] == "Approved"
    assert f.get("nope") is None


def test_single_language_and_space_types():
    content = {
        "survey": [
            {"type": "begin group", "name": "a", "label": ["A"]},
            {"type": "select_one yn", "name": "q", "label": ["Q?"]},
            {"type": "end group"},
        ],
        "choices": [{"list_name": "yn", "name": "y", "label": ["Yes"]}],
        "translations": [None],
    }
    f = forms.build(content)
    assert f.get("a/q").choices == {"y": "Yes"}
