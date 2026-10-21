"""House styles (house.py, house.json; plans/themes-plan.md), as hum-comms'
evals/house.test.ts: every mix of the colour axes, in light and dark, passes WCAG AA
for the text the page draws and the dataviz validator for its chart colours.

The standard style is today's look, kept as it was; its own variables are theme.css's
(checked here to match), so only what the house styles add is checked on it: the
header band and the solid pills.
"""

import itertools
import re
from pathlib import Path

import pytest

from kobo_dash import house
from kobo_dash import spec as specs
from tests.validate_palette import contrast, validate, validate_ordinal

ROOT = Path(__file__).parent.parent
TEXT, NON_TEXT = 4.5, 3.0


def _mix(a: str, b: str, t: float) -> str:
    x, y = (bytes.fromhex(c[1:]) for c in (a, b))
    return "#" + "".join(f"{round(p + (q - p) * t):02x}" for p, q in zip(x, y, strict=True))


def _hex(v: str) -> str:
    """#fff → #ffffff; the checks take six digits."""
    return "#" + "".join(c * 2 for c in v[1:]) if re.fullmatch(r"#[0-9a-fA-F]{3}", v) else v


COLOUR_AXES = ("palette", "header", "series", "pills")
COMBOS = [
    dict(zip(COLOUR_AXES, values, strict=True)) | {"type": "system"}
    for values in itertools.product(*(house.AXES[a] for a in COLOUR_AXES))
]


def _id(axes: dict[str, str]) -> str:
    return "-".join(axes[a] for a in COLOUR_AXES)


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("axes", COMBOS, ids=_id)
def test_text_contrast(axes, mode):
    v = {k: _hex(c) for k, c in house.effective(axes, mode).items()}
    pairs = []
    if axes["header"] == "band" or axes["palette"] != "neutral":
        pairs += [
            ("--header-text", "--header-bg", TEXT),
            ("--header-meta", "--header-bg", TEXT),
            ("--header-alert", "--header-bg", TEXT),
            ("--header-tab", "--header-bg", NON_TEXT),
            ("--header-live", "--header-bg", NON_TEXT),
        ]
    if axes["pills"] == "solid":
        pairs += [("--mark-ink", "--mark-fill", TEXT)]
        if axes["header"] == "band":
            pairs += [("--header-mark-ink", "--header-mark-fill", TEXT)]
    if axes["palette"] != "neutral":
        for ground in ("--page", "--surface-1"):
            pairs += [(t, ground, TEXT) for t in ("--text-primary", "--text-secondary")]
            pairs += [("--text-muted", ground, TEXT), ("--accent", ground, TEXT)]
        pairs += [(f"--on-ord-{i}", f"--ord-{i}", TEXT) for i in range(1, 6)]
        pairs += [("--on-neutral", "--neutral", TEXT)]
    fails = [
        f"{a} on {b}: {contrast(v[a], v[b]):.2f} < {need}"
        for a, b, need in pairs
        if contrast(v[a], v[b]) < need
    ]
    if axes["pills"] == "tint" and axes["palette"] != "neutral":
        chip = _mix(v["--surface-1"], v["--accent"], 0.12)
        if contrast(v["--text-primary"], chip) < TEXT:
            fails.append(f"text on the tinted chip: {contrast(v['--text-primary'], chip):.2f}")
    assert fails == []


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("axes", COMBOS, ids=_id)
def test_chart_colours_pass_the_validator(axes, mode):
    v = {k: _hex(c) for k, c in house.effective(axes, mode).items()}
    surface = v["--surface-1"]
    report, ok = validate([v[f"--series-{i}"] for i in range(1, 9)], mode, surface)
    assert ok, report
    report, ok = validate_ordinal([v[f"--ord-{i}"] for i in range(1, 6)], mode, surface)
    assert ok, report


def _css_block(css: str, selector: str) -> dict[str, str]:
    body = re.search(r"\n" + re.escape(selector) + r"\s*\{(.*?)\n\}", css, re.S)
    assert body, selector
    return {k: v.strip() for k, v in re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", body.group(1))}


def test_defaults_match_theme_css():
    css = (ROOT / "frontend/src/theme.css").read_text()
    assert _css_block(css, ".viz-root") == house.DEFAULTS["light"]
    assert _css_block(css, ".viz-dark") == house.DEFAULTS["dark"]


def test_every_style_names_a_value_on_every_axis():
    for name, style in house.STYLES.items():
        for axis, values in house.AXES.items():
            assert style[axis] in values, (name, axis)
        assert style["label"] and style["description"]
    assert house.resolve_style("standard") == house.STANDARD


def test_bands_set_the_same_slots():
    keys = {
        (p, m): set(palette["band"][m])
        for p, palette in house._DATA["palettes"].items()
        for m in ("light", "dark")
    }
    assert len({frozenset(k) for k in keys.values()}) <= 2  # the light band's dark keeps one


def test_standard_sends_no_variables():
    out = house.payload(specs.Theme())
    assert out == {
        "style": "standard",
        "mode": "auto",
        "header": "rule",
        "type": "system",
        "pills": "outline",
    }


def test_a_style_sends_its_variables_and_the_owners_accent():
    out = house.payload(specs.Theme(style="ocean", mode="dark", accent="#123456"))
    assert out["header"] == "band" and out["pills"] == "solid" and out["accent"] == "#123456"
    assert out["vars"]["light"]["--header-bg"] == "#00599d"
    assert out["vars"]["dark"]["--surface-1"] == "#1e2129"
    assert out["vars"]["light"]["--series-1"] == "#1077c8"


def test_an_axis_overrides_its_style():
    out = house.payload(specs.Theme(style="standard", header="band"))
    assert out["header"] == "band" and out["vars"]["light"]["--header-bg"] == "#262624"
    out = house.payload(specs.Theme(style="classic", palette="teal", pills="outline"))
    assert out["vars"]["light"]["--header-bg"] == "#14545a" and out["pills"] == "outline"


def test_legacy_preset_is_the_mode():
    for preset, mode in house.LEGACY_PRESETS.items():
        t = specs.Theme.model_validate({"preset": preset, "accent": "#2f6fdf"})
        assert (t.style, t.mode, t.accent) == ("standard", mode, "#2f6fdf")
    assert specs.Theme.model_validate({"preset": "dark", "mode": "light"}).mode == "light"
    with pytest.raises(ValueError, match="preset"):
        specs.Theme.model_validate({"preset": "neon"})


def test_unknown_styles_and_axes_are_refused():
    for bad in ({"style": "neon"}, {"palette": "pink"}, {"mode": "dim"}, {"shape": "round"}):
        with pytest.raises(ValueError):
            specs.Theme.model_validate(bad)


def test_compact_keeps_only_what_differs():
    assert house.compact("classic", {"palette": "navy", "pills": "solid", "type": None}) == {
        "pills": "solid"
    }


def test_swatches_cover_every_style():
    for name in house.STYLE_NAMES:
        assert f".sw-{name} .sw-head" in house.SWATCH_CSS
    assert "var(" not in house.SWATCH_CSS


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("axes", COMBOS, ids=_id)
def test_story_contrast(axes, mode):
    """What a story adds (plans/story-plan.md; frontend/src/story/story.css), on every
    mix, the standard style included, since none of it existed before: the cover in
    the header's colours, the chapter nav and kicker, and the callout's tint."""
    v = {k: _hex(c) for k, c in house.effective(axes, mode).items()}
    callout = _mix(v["--surface-1"], v["--accent"], 0.08)
    pairs = [
        ("cover title and dek", v["--header-text"], v["--header-bg"], TEXT),
        ("cover byline", v["--header-meta"], v["--header-bg"], TEXT),
        ("nav link", v["--text-secondary"], v["--surface-1"], TEXT),
        ("nav current chapter's rule", v["--accent"], v["--surface-1"], NON_TEXT),
        ("progress bar", v["--accent"], v["--surface-1"], NON_TEXT),
        ("kicker and intro", v["--text-secondary"], v["--page"], TEXT),
        ("chapter title", v["--text-primary"], v["--page"], TEXT),
        ("callout text", v["--text-primary"], callout, TEXT),
        ("callout secondary text", v["--text-secondary"], callout, TEXT),
        ("quote rule", v["--accent"], v["--page"], NON_TEXT),
    ]
    fails = [
        f"{name}: {contrast(a, b):.2f} < {need}"
        for name, a, b, need in pairs
        if contrast(a, b) < need
    ]
    assert fails == []


def test_cover_photo_scrim():
    """A story's cover photo (story.css .has-photo): white text on the photo under a 58%
    black scrim, checked against the worst photo for it, a white one."""
    ground = _mix("#ffffff", "#000000", 0.58)
    assert contrast("#ffffff", ground) >= TEXT
    byline = _mix(ground, "#ffffff", 0.9)  # rgba(255, 255, 255, 0.9)
    assert contrast(byline, ground) >= TEXT
