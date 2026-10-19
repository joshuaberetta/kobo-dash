"""House styles (plans/themes-plan.md), after ../hum-comms src/core/house.ts.

A style is one value on each axis in house.json; a spec's theme names a style and may
override any axis. The server resolves them here and sends the viewer the CSS variables
for light and dark, so the viewer has no style logic of its own. Variables a style
doesn't set keep theme.css's, which is the standard style.
"""

import hashlib
import json
from importlib.resources import files
from typing import Any, Protocol

_DATA: dict[str, Any] = json.loads(files("kobo_dash").joinpath("house.json").read_text())
AXES: dict[str, list[str]] = _DATA["axes"]
AXIS_NAMES = tuple(AXES)
STYLES: dict[str, dict[str, str]] = _DATA["styles"]
STYLE_NAMES = tuple(STYLES)
STANDARD = {a: STYLES["standard"][a] for a in AXIS_NAMES}
DEFAULTS: dict[str, dict[str, str]] = _DATA["defaults"]
MODES = ("auto", "light", "dark")
# The old `theme.preset` was only ever a mode.
LEGACY_PRESETS = {"kobo": "auto", "plain": "light", "dark": "dark"}


class ThemeLike(Protocol):
    style: str
    palette: str | None
    header: str | None
    type: str | None
    pills: str | None
    series: str | None


def resolve(theme: ThemeLike) -> dict[str, str]:
    """The style's axes, then each one the theme overrides."""
    base = STYLES[theme.style]
    return {a: getattr(theme, a) or base[a] for a in AXIS_NAMES}


def resolve_style(name: str) -> dict[str, str]:
    return {a: STYLES[name][a] for a in AXIS_NAMES}


def compact(style: str, axes: dict[str, str | None]) -> dict[str, str]:
    """Only the axes that differ from the style's, as a spec stores them."""
    base = STYLES[style]
    return {a: v for a, v in axes.items() if v and v != base[a]}


def variables(axes: dict[str, str], mode: str) -> dict[str, str]:
    """The CSS variables `axes` set over theme.css's in `mode` ("light" or "dark")."""
    palette = _DATA["palettes"][axes["palette"]]
    out: dict[str, str] = {}
    if palette.get("base"):
        out |= _DATA["bases"][palette["base"]][mode]
    out |= palette[mode]
    out |= _DATA["series"][axes["series"]][mode]
    out |= _DATA["types"][axes["type"]]
    if axes["header"] == "band":
        out |= palette["band"][mode]
    return out


def effective(axes: dict[str, str], mode: str) -> dict[str, str]:
    """Every variable as the page ends up with it, var() references followed."""
    out = DEFAULTS[mode] | variables(axes, mode)
    if mode == "dark":
        out = DEFAULTS["light"] | out
    for _ in range(4):
        out = {k: out.get(v[4:-1], v) if v.startswith("var(--") else v for k, v in out.items()}
    return out


def payload(theme: Any) -> dict[str, Any]:
    """The page payload's `theme`: the mode, the shape axes and, unless it's all the
    standard style, the variables for each mode."""
    axes = resolve(theme)
    out: dict[str, Any] = {"style": theme.style, "mode": theme.mode}
    out |= {a: axes[a] for a in ("header", "type", "pills")}
    if theme.accent:
        out["accent"] = theme.accent
    if axes != STANDARD:
        light, dark = variables(axes, "light"), variables(axes, "dark")
        if light or dark:
            out["vars"] = {"light": light, "dark": dark}
    return out


def _swatch_css() -> str:
    """One class per style for the admin's style cards (the admin can't use inline
    styles): a header strip, a card on the page, and the first three series."""
    rules = []
    for name in STYLE_NAMES:
        v = effective(resolve_style(name), "light")
        head = v["--header-bg"]
        rule = v["--header-rule"]
        rules.append(
            f".sw-{name} {{ background: {v['--page']}; }}\n"
            f".sw-{name} .sw-head {{ background: {head}; border-bottom: 3px solid {rule}; }}\n"
            f".sw-{name} .sw-title {{ background: {v['--header-text']}; }}\n"
            f".sw-{name} .sw-card {{ background: {v['--surface-1']}; }}\n"
            + "".join(
                f".sw-{name} .sw-{i} {{ background: {v[f'--series-{i}']}; }}\n" for i in (1, 2, 3)
            )
        )
    return "".join(rules)


SWATCH_CSS = _swatch_css()
SWATCH_DIGEST = hashlib.sha256(SWATCH_CSS.encode()).hexdigest()[:12]
