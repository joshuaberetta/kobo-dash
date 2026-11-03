"""The owner's evidence library: sources the owner's agent read during desk research,
and the findings it took from them (secondary-evidence-plan.md, "Evidence library").

The agent does the research with its own tools and model; this module only checks and
stores what it hands over. The central check is ven-eq-rna's curation rule, "copy
figures exactly", made into code: every number in a finding's claim must be a number in
its verbatim quote, read with the source's own separators and scale words, so
"4,1 millones" in the quote backs "4.1 million" in an English claim, and a rounded or
invented figure is refused.

Saves are all or nothing, and every refusal says which record and why.
"""

import math
import re
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from kobo_dash.config import get_settings
from kobo_dash.models import (
    Dashboard,
    EvidenceFinding,
    EvidenceSource,
    NarrativeCitation,
    NarrativePublication,
    Owner,
)

MAX_SOURCES = 500
MAX_FINDINGS = 2000
MAX_PER_SAVE = 500
MAX_BODY = 1_000_000
KINDS = ("report", "dataset", "article", "web", "other")
UNITS = ("count", "people", "households", "pct", "ratio", "other")

Key = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]{0,59}$")]
Theme = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]


class EvidenceProblem(Exception):
    """Records that can't be saved; `problems` says which and why, safe to show."""

    def __init__(self, message: str, problems: list[str] | None = None) -> None:
        super().__init__(message)
        self.problems = problems or []


# -- reading numbers ------------------------------------------------------------------

# Scale words in the languages sources come in most (en, es, fr, pt), longest first, so
# "mil millones" is a billion and not a thousand.
_SCALES = (
    (r"mil\s+millones|billions?|bn|milliards?|bilh(?:ão|ões|oes)", 1e9),
    (r"millions?|mill[oó]n(?:es)?|milh(?:ão|ões|oes)|mio", 1e6),
    (r"thousands?|mil|milliers?|mille|k", 1e3),
)
_SCALE = "|".join(f"(?:{p})" for p, _ in _SCALES)
_NUMBER = re.compile(
    r"(?<![A-Za-z\d.,])"
    r"(\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d[\d.,]*\d|\d)"
    rf"(?:[ \u00a0]?({_SCALE})\b)?",
    re.IGNORECASE,
)
# Dates are not figures: an ISO date, or d/m/y.
_DATES = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b")


def _readings(raw: str) -> set[float]:
    """What a written number can mean. "4,100" is 4100 in English and 4.1 in Spanish,
    so it reads as both; "4,1" is only 4.1, and "1,234,567" only the integer."""
    s = re.sub(r"[ \u00a0\u202f]", "", raw)
    try:
        if "." in s and "," in s:
            dec = "." if s.rfind(".") > s.rfind(",") else ","
            group = "," if dec == "." else "."
            return {float(s.replace(group, "").replace(dec, "."))}
        sep = "." if "." in s else "," if "," in s else None
        if sep is None:
            return {float(s)}
        parts = s.split(sep)
        if len(parts) > 2:
            return {float("".join(parts))} if all(len(p) == 3 for p in parts[1:]) else set()
        out = {float(f"{parts[0]}.{parts[1]}")}
        if len(parts[1]) == 3:
            out.add(float(parts[0] + parts[1]))
        return out
    except ValueError:
        return set()


def _scale(word: str | None) -> float:
    if not word:
        return 1.0
    for pattern, factor in _SCALES:
        if re.fullmatch(pattern, word, re.IGNORECASE):
            return factor
    return 1.0


class Figure(BaseModel):
    text: str  # as written, for messages
    values: frozenset[float]
    year: bool


def figures(text: str) -> list[Figure]:
    """The numbers in a text, each with the values it can mean."""
    out = []
    for m in _NUMBER.finditer(_DATES.sub(" ", text)):
        raw, word = m.group(1), m.group(2)
        factor = _scale(word)
        values = frozenset(v * factor for v in _readings(raw))
        if not values:
            continue
        year = word is None and re.fullmatch(r"\d{4}", raw) is not None and 1900 <= int(raw) <= 2100
        out.append(Figure(text=m.group(0).strip(), values=values, year=year))
    return out


def _same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def _in(value: float, found: list[Figure]) -> bool:
    return any(_same(value, v) for f in found for v in f.values)


# -- the records ----------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SourceIn(_Strict):
    key: Key
    kind: Literal[KINDS] = "report"
    title: Annotated[str, Field(min_length=1, max_length=500)]
    org: Annotated[str, Field(min_length=1, max_length=200)]
    published: str | None = None
    url: Annotated[str, Field(min_length=1, max_length=2000)]
    accessed: str
    publisher: Annotated[str | None, Field(max_length=200)] = None
    lang: Annotated[str | None, Field(max_length=20)] = None
    notes: Annotated[str | None, Field(max_length=2000)] = None

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        if any(c.isspace() or ord(c) < 32 for c in v):
            raise ValueError("a link has no spaces")
        parts = urlsplit(v)
        local = f"{parts.scheme}://{parts.netloc}".lower() in get_settings().local_evidence
        if not local and (
            parts.scheme != "https" or not parts.hostname or "." not in parts.hostname
        ):
            raise ValueError("give the https link the document was read at")
        if parts.username or parts.password:
            raise ValueError("a link mustn't carry a username or password")
        return v

    @field_validator("published")
    @classmethod
    def _published(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", v):
            raise ValueError("use YYYY, YYYY-MM or YYYY-MM-DD")
        year, *rest = (int(p) for p in v.split("-"))
        try:
            date(year, rest[0] if rest else 1, rest[1] if len(rest) > 1 else 1)
        except ValueError:
            raise ValueError("not a real date") from None
        return v

    @field_validator("accessed")
    @classmethod
    def _accessed(cls, v: str) -> str:
        try:
            day = date.fromisoformat(v)
        except ValueError:
            raise ValueError("the day the source was read, as YYYY-MM-DD") from None
        if len(v) != 10:
            raise ValueError("the day the source was read, as YYYY-MM-DD")
        if day > (datetime.now(UTC) + timedelta(days=1)).date():
            raise ValueError("can't be in the future")
        return v


class AreaIn(_Strict):
    code: Annotated[str, Field(min_length=1, max_length=60)]
    name: Annotated[str | None, Field(max_length=200)] = None


ClaimText = Annotated[str, Field(min_length=1, max_length=1000)]
LangName = Annotated[str, Field(min_length=1, max_length=60)]


class FindingIn(_Strict):
    key: Key
    source: Key
    claim: ClaimText | Annotated[dict[LangName, ClaimText], Field(min_length=1, max_length=10)]
    quote: Annotated[str, Field(min_length=1, max_length=1000)]
    locator: Annotated[str | None, Field(max_length=200)] = None
    value: float | None = None
    unit: Annotated[str | None, Field(pattern=rf"^({'|'.join(UNITS)}|currency:[A-Z]{{3}})$")] = None
    area: AreaIn | None = None
    period: Annotated[str | None, Field(max_length=40)] = None
    themes: Annotated[list[Theme], Field(max_length=10)] = []

    @field_validator("value")
    @classmethod
    def _finite(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError("must be a number")
        return v


def claims(claim: Any) -> list[tuple[str | None, str]]:
    """(language, text) for each language of a claim; None for a plain string."""
    if isinstance(claim, dict):
        return list(claim.items())
    return [(None, str(claim))]


def finding_problems(f: FindingIn) -> list[str]:
    """What is wrong with a finding beyond its shape: its figures against its quote."""
    out = []
    in_quote = figures(f.quote)
    for lang, text in claims(f.claim):
        where = f"claim ({lang})" if lang else "claim"
        for fig in figures(text):
            if fig.year or any(_in(v, in_quote) for v in fig.values):
                continue
            out.append(
                f"{where}: {fig.text!r} isn't a figure in the quote. Copy figures exactly as "
                "the source gives them (no rounding, no sums of two sources), and quote the "
                "passage they come from."
            )
        if f.value is not None and not _in(f.value, figures(text)):
            out.append(f"{where}: the value {f.value:.15g} isn't in the claim.")
    if f.value is not None:
        if not _in(f.value, in_quote):
            out.append(f"value: {f.value:.15g} isn't a figure in the quote.")
        if f.unit is None:
            out.append("value: give its unit too (count, people, households, pct, ...).")
        elif f.unit == "pct" and not 0 <= f.value <= 100:
            out.append("value: a pct is between 0 and 100.")
        elif f.unit in ("count", "people", "households") and f.value < 0:
            out.append(f"value: a count of {f.unit} can't be negative.")
    return out


def _pydantic(prefix: str, exc: ValidationError) -> list[str]:
    out = []
    for e in exc.errors()[:10]:
        where = ".".join(str(p) for p in e.get("loc", ()))
        msg = str(e.get("msg", "")).removeprefix("Value error, ")
        out.append(f"{prefix} {where}: {msg}" if where else f"{prefix}: {msg}")
    return out


def _label(kind: str, i: int, raw: Any) -> str:
    key = raw.get("key") if isinstance(raw, dict) else None
    return f"{kind}[{i}]" + (f" {key}" if isinstance(key, str) and key else "")


def parse(sources: Any, findings: Any) -> tuple[list[SourceIn], list[FindingIn], list[str]]:
    """Each record checked on its own; the problems are labelled by list and position."""
    problems: list[str] = []
    if sources is None:
        sources = []
    if findings is None:
        findings = []
    if not isinstance(sources, list) or not isinstance(findings, list):
        raise EvidenceProblem('Send {"sources": [...], "findings": [...]}.')
    if not sources and not findings:
        raise EvidenceProblem("Send at least one source or finding.")
    if len(sources) + len(findings) > MAX_PER_SAVE:
        raise EvidenceProblem(f"At most {MAX_PER_SAVE} records at a time.")
    out_s: list[SourceIn] = []
    out_f: list[FindingIn] = []
    for i, raw in enumerate(sources):
        try:
            out_s.append(SourceIn.model_validate(raw))
        except ValidationError as exc:
            problems += _pydantic(_label("sources", i, raw), exc)
    for i, raw in enumerate(findings):
        try:
            f = FindingIn.model_validate(raw)
        except ValidationError as exc:
            problems += _pydantic(_label("findings", i, raw), exc)
            continue
        problems += [f"{_label('findings', i, raw)} {p}" for p in finding_problems(f)]
        out_f.append(f)
    for kind, items in (("sources", out_s), ("findings", out_f)):
        seen: set[str] = set()
        for item in items:
            if item.key in seen:
                problems.append(f"{kind}: the key {item.key} is given twice.")
            seen.add(item.key)
    return out_s, out_f, problems


# -- the library ----------------------------------------------------------------------


async def _sources(db: AsyncSession, owner_id: int) -> dict[str, EvidenceSource]:
    rows = await db.scalars(select(EvidenceSource).where(EvidenceSource.owner_id == owner_id))
    return {r.key: r for r in rows}


def _differs(row: Any, fields: dict[str, Any]) -> bool:
    return any(getattr(row, name) != value for name, value in fields.items())


async def save(db: AsyncSession, owner: Owner, sources: Any, findings: Any) -> dict[str, Any]:
    """Add or replace records by key, all or none. A record keeps its archived flag:
    the owner archived it, so a later save by the agent doesn't bring it back."""
    new_s, new_f, problems = parse(sources, findings)
    # One save at a time per owner, so the limits and keys can't race.
    await db.execute(select(Owner.id).where(Owner.id == owner.id).with_for_update())
    known = await _sources(db, owner.id)
    usable = set(known) | {s.key for s in new_s}
    for i, f in enumerate(new_f):
        if f.source not in usable:
            problems.append(
                f"findings[{i}] {f.key}: no source {f.source}; send it in sources, "
                "or use the key of one already saved (list_evidence)."
            )
    old_f = {
        r.key: r
        for r in await db.scalars(
            select(EvidenceFinding).where(
                EvidenceFinding.owner_id == owner.id,
                EvidenceFinding.key.in_([f.key for f in new_f]),
            )
        )
    }
    n_sources = len(known) + sum(1 for s in new_s if s.key not in known)
    n_findings = (
        await db.scalar(select(func.count()).where(EvidenceFinding.owner_id == owner.id)) or 0
    ) + sum(1 for f in new_f if f.key not in old_f)
    if n_sources > MAX_SOURCES:
        problems.append(f"A library holds at most {MAX_SOURCES} sources.")
    if n_findings > MAX_FINDINGS:
        problems.append(f"A library holds at most {MAX_FINDINGS} findings.")
    if problems:
        raise EvidenceProblem("Nothing was saved.", problems)

    now = datetime.now(UTC)
    done: dict[str, Any] = {
        "sources": {"created": [], "updated": []},
        "findings": {"created": [], "updated": []},
        "archived": [],
    }
    for s in new_s:
        row = known.get(s.key)
        fields = s.model_dump(exclude={"key"})
        if row is None:
            row = EvidenceSource(owner_id=owner.id, key=s.key, **fields)
            db.add(row)
            known[s.key] = row
            done["sources"]["created"].append(s.key)
        else:
            if _differs(row, fields):
                for name, value in fields.items():
                    setattr(row, name, value)
                row.updated_at = now
                done["sources"]["updated"].append(s.key)
            else:
                done["sources"].setdefault("unchanged", []).append(s.key)
            if row.archived:
                done["archived"].append(s.key)
    await db.flush()
    for f in new_f:
        row = old_f.get(f.key)
        fields = {
            "source_id": known[f.source].id,
            "claim": f.claim,
            "quote": f.quote,
            "locator": f.locator,
            "value": f.value,
            "unit": f.unit,
            "area_code": f.area.code if f.area else None,
            "area_name": f.area.name if f.area else None,
            "period": f.period,
            "themes": list(f.themes),
        }
        if row is None:
            db.add(EvidenceFinding(owner_id=owner.id, key=f.key, **fields))
            done["findings"]["created"].append(f.key)
        else:
            # An edit marks the published texts citing it for review (narrative drift),
            # so a save that changes nothing leaves updated_at alone.
            if _differs(row, fields):
                for name, value in fields.items():
                    setattr(row, name, value)
                row.updated_at = now
                done["findings"]["updated"].append(f.key)
            else:
                done["findings"].setdefault("unchanged", []).append(f.key)
            if row.archived:
                done["archived"].append(f.key)
    await db.flush()
    return done


def source_dict(s: EvidenceSource) -> dict[str, Any]:
    return {
        "key": s.key,
        "kind": s.kind,
        "title": s.title,
        "org": s.org,
        "published": s.published,
        "url": s.url,
        "accessed": s.accessed,
        "publisher": s.publisher,
        "lang": s.lang,
        "notes": s.notes,
        "archived": s.archived,
    }


def finding_dict(f: EvidenceFinding, source: EvidenceSource) -> dict[str, Any]:
    out: dict[str, Any] = {
        "key": f.key,
        "source": source.key,
        "claim": f.claim,
        "quote": f.quote,
        "locator": f.locator,
        "value": f.value,
        "unit": f.unit,
        "area": {"code": f.area_code, "name": f.area_name} if f.area_code else None,
        "period": f.period,
        "themes": f.themes,
        "archived": f.archived,
    }
    # Citable only while neither it nor its source is archived (plan, "Edits").
    out["citable"] = not f.archived and not source.archived
    return out


async def library(
    db: AsyncSession,
    owner_id: int,
    *,
    theme: str | None = None,
    source: str | None = None,
    archived: bool = False,
) -> dict[str, Any]:
    """The owner's sources and findings, oldest first; archived ones only if asked.
    `theme` and `source` narrow the findings, and the sources to those they come from."""
    q = (
        select(EvidenceFinding, EvidenceSource)
        .join(EvidenceSource, EvidenceFinding.source_id == EvidenceSource.id)
        .where(EvidenceFinding.owner_id == owner_id)
        .order_by(EvidenceFinding.id)
    )
    if source:
        q = q.where(EvidenceSource.key == source)
    if theme:
        q = q.where(EvidenceFinding.themes.contains([theme]))
    if not archived:
        q = q.where(EvidenceFinding.archived.is_(False), EvidenceSource.archived.is_(False))
    rows = (await db.execute(q)).all()
    findings = [finding_dict(f, s) for f, s in rows]
    all_sources = sorted((await _sources(db, owner_id)).values(), key=lambda s: s.id)
    if theme or source:
        used = {s.key for _, s in rows}
        all_sources = [s for s in all_sources if s.key in used or s.key == source]
    if not archived:
        all_sources = [s for s in all_sources if not s.archived]
    return {"sources": [source_dict(s) for s in all_sources], "findings": findings}


async def index(
    db: AsyncSession, owner_id: int, keys: set[str] | None = None
) -> dict[str, dict[str, Any]]:
    """Findings by key, archived ones too (narrative.py says those can't be cited), each
    with its source's record under "source_record". `keys` narrows it."""
    if keys is not None and not keys:
        return {}
    q = (
        select(EvidenceFinding, EvidenceSource)
        .join(EvidenceSource, EvidenceFinding.source_id == EvidenceSource.id)
        .where(EvidenceFinding.owner_id == owner_id)
    )
    if keys is not None:
        q = q.where(EvidenceFinding.key.in_(sorted(keys)))
    return {
        f.key: {**finding_dict(f, s), "source_record": source_dict(s)}
        for f, s in (await db.execute(q)).all()
    }


async def citing(db: AsyncSession, finding_ids: list[int]) -> dict[int, list[str]]:
    """Which published texts cite each finding, as "<dashboard slug> (<widget>)"."""
    if not finding_ids:
        return {}
    rows = (
        await db.execute(
            select(NarrativeCitation.finding_id, Dashboard.slug, NarrativePublication.widget_id)
            .join(NarrativePublication, NarrativeCitation.publication_id == NarrativePublication.id)
            .join(Dashboard, NarrativePublication.dashboard_id == Dashboard.id)
            .where(
                NarrativeCitation.finding_id.in_(finding_ids),
                NarrativePublication.withdrawn_at.is_(None),
            )
        )
    ).all()
    out: dict[int, list[str]] = {}
    for fid, slug, wid in rows:
        out.setdefault(fid, []).append(f"{slug} ({wid})")
    return out


async def _refuse_cited(db: AsyncSession, findings: list[EvidenceFinding], doing: str) -> None:
    """Published texts keep their citations: withdraw or republish them first."""
    used = await citing(db, [f.id for f in findings])
    if used:
        keys = {f.id: f.key for f in findings}
        raise EvidenceProblem(
            f"Nothing was {doing}: published texts cite this evidence. Withdraw them, or "
            "publish them again without it, first.",
            [f"{keys[fid]} is cited by {', '.join(sorted(where))}" for fid, where in used.items()],
        )


async def _forget_withdrawn(db: AsyncSession, findings: list[EvidenceFinding]) -> None:
    """Withdrawn publications' citations of findings about to be deleted."""
    if findings:
        await db.execute(
            delete(NarrativeCitation).where(
                NarrativeCitation.finding_id.in_([f.id for f in findings])
            )
        )


async def set_archived(
    db: AsyncSession, owner_id: int, sources: Any, findings: Any, archived: bool
) -> dict[str, Any]:
    """Archive (or restore) records by key; any unknown key and nothing changes."""
    sources = sources or []
    findings = findings or []
    if not isinstance(sources, list) or not isinstance(findings, list):
        raise EvidenceProblem('Send {"sources": [keys], "findings": [keys], "archived": true}.')
    if not sources and not findings:
        raise EvidenceProblem("Name at least one source or finding.")
    keys_s, keys_f = [str(k) for k in sources], [str(k) for k in findings]
    rows_s = list(
        await db.scalars(
            select(EvidenceSource).where(
                EvidenceSource.owner_id == owner_id, EvidenceSource.key.in_(keys_s)
            )
        )
    )
    rows_f = list(
        await db.scalars(
            select(EvidenceFinding).where(
                EvidenceFinding.owner_id == owner_id, EvidenceFinding.key.in_(keys_f)
            )
        )
    )
    missing = [f"no source {k}" for k in keys_s if k not in {r.key for r in rows_s}] + [
        f"no finding {k}" for k in keys_f if k not in {r.key for r in rows_f}
    ]
    if missing:
        raise EvidenceProblem("Nothing was changed.", missing)
    if archived:
        affected = list(rows_f)
        if rows_s:
            affected += list(
                await db.scalars(
                    select(EvidenceFinding).where(
                        EvidenceFinding.source_id.in_([r.id for r in rows_s])
                    )
                )
            )
        await _refuse_cited(db, affected, "archived")
    now = datetime.now(UTC)
    for row in (*rows_s, *rows_f):
        row.archived = archived
        row.updated_at = now
    return {
        "archived" if archived else "restored": {
            "sources": [r.key for r in rows_s],
            "findings": [r.key for r in rows_f],
        }
    }


async def delete_source(db: AsyncSession, owner_id: int, key: str) -> int:
    """Delete a source and its findings (admin page only); returns how many findings
    went. Refused while a published text cites one of them."""
    row = await db.scalar(
        select(EvidenceSource).where(EvidenceSource.owner_id == owner_id, EvidenceSource.key == key)
    )
    if row is None:
        raise EvidenceProblem("No such source.")
    findings = list(
        await db.scalars(select(EvidenceFinding).where(EvidenceFinding.source_id == row.id))
    )
    await _refuse_cited(db, findings, "deleted")
    await _forget_withdrawn(db, findings)
    gone = await db.execute(delete(EvidenceFinding).where(EvidenceFinding.source_id == row.id))
    await db.delete(row)
    return gone.rowcount or 0


async def delete_finding(db: AsyncSession, owner_id: int, key: str) -> None:
    row = await db.scalar(
        select(EvidenceFinding).where(
            EvidenceFinding.owner_id == owner_id, EvidenceFinding.key == key
        )
    )
    if row is None:
        raise EvidenceProblem("No such finding.")
    await _refuse_cited(db, [row], "deleted")
    await _forget_withdrawn(db, [row])
    await db.delete(row)


async def counts(db: AsyncSession, owner_id: int) -> tuple[int, int]:
    n_s = await db.scalar(
        select(func.count()).select_from(EvidenceSource).where(EvidenceSource.owner_id == owner_id)
    )
    n_f = await db.scalar(
        select(func.count())
        .select_from(EvidenceFinding)
        .where(EvidenceFinding.owner_id == owner_id)
    )
    return n_s or 0, n_f or 0
