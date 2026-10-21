"""Images an owner uploads for a story (plans/story-plan.md, "Images"): in the admin
page only, re-encoded here, served from our origin under the dashboard's access.

Re-encoding is the point: Pillow opens the upload (JPEG, PNG or WebP only, never SVG,
which can carry script), turns it upright by its EXIF orientation, scales it to 2400 px
on the long edge at most, and writes a fresh WebP (PNG when it has transparency). What
the camera wrote, a phone photo's GPS position included, is not carried over.
"""

import hashlib
import io
import re
import warnings
from typing import Any

from PIL import Image, ImageOps
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from kobo_dash.models import Dashboard, DashboardImage

MAX_IN = 5_000_000  # an upload
MAX_STORED = 2_000_000  # after re-encoding
MAX_EDGE = 2400
MAX_PIXELS = 50_000_000  # refused before decoding: a small file can unpack to gigabytes
MAX_IMAGES = 20
FORMATS = {"JPEG", "PNG", "WEBP"}
KEY = re.compile(r"^[a-z0-9_-]{1,40}$")


class ImageProblem(Exception):
    """Why an upload was refused; safe to show the owner."""


def encode(raw: bytes) -> tuple[bytes, str, int, int]:
    """The upload re-encoded: (data, mime, width, height). Raises ImageProblem."""
    if len(raw) > MAX_IN:
        raise ImageProblem(f"The image must be under {MAX_IN // 1_000_000} MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(raw))
            if im.format not in FORMATS:
                raise ImageProblem("The image must be a JPEG, PNG or WebP.")
            if im.width * im.height > MAX_PIXELS:
                raise ImageProblem("The image has too many pixels; make it smaller first.")
            im.load()
    except ImageProblem:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageProblem("The image has too many pixels; make it smaller first.") from None
    except Exception:
        raise ImageProblem("That file isn't an image this page can read.") from None
    im = ImageOps.exif_transpose(im)
    alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
    im = im.convert("RGBA" if alpha else "RGB")
    if max(im.size) > MAX_EDGE:
        im.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    for quality in (85, 72, 60):
        out = io.BytesIO()
        if alpha:
            im.save(out, "PNG", optimize=True)
        else:
            im.save(out, "WEBP", quality=quality, method=4)
        data = out.getvalue()
        if len(data) <= MAX_STORED or alpha:
            break
    if len(data) > MAX_STORED:
        raise ImageProblem(f"Even re-encoded, the image is over {MAX_STORED // 1_000_000} MB.")
    return data, "image/png" if alpha else "image/webp", im.width, im.height


def key_from(given: str, filename: str) -> str:
    """The key the owner typed, or one made from the file's name."""
    key = given.strip().lower() or re.sub(r"[^a-z0-9_-]+", "-", filename.rsplit(".", 1)[0].lower())
    key = key.strip("-")[:40]
    if not KEY.match(key):
        raise ImageProblem("A key is up to 40 lowercase letters, digits, - and _.")
    return key


async def save(s: AsyncSession, d: Dashboard, key: str, raw: bytes) -> DashboardImage:
    """Store an upload under `key`, replacing one of that key."""
    data, mime, width, height = encode(raw)
    found = await s.scalar(
        select(DashboardImage).where(DashboardImage.dashboard_id == d.id, DashboardImage.key == key)
    )
    if found is None:
        count = await s.scalar(
            select(func.count())
            .select_from(DashboardImage)
            .where(DashboardImage.dashboard_id == d.id)
        )
        if (count or 0) >= MAX_IMAGES:
            raise ImageProblem(f"A dashboard has {MAX_IMAGES} images at most; remove one first.")
        found = DashboardImage(dashboard_id=d.id, key=key)
        s.add(found)
    found.data, found.mime, found.width, found.height = data, mime, width, height
    found.size, found.sha256 = len(data), hashlib.sha256(data).hexdigest()
    await s.flush()
    return found


async def remove(s: AsyncSession, d: Dashboard, key: str) -> bool:
    result = await s.execute(
        delete(DashboardImage).where(DashboardImage.dashboard_id == d.id, DashboardImage.key == key)
    )
    return bool(result.rowcount)


async def listing(s: AsyncSession, d: Dashboard) -> dict[str, dict[str, Any]]:
    """Each image's key and what the page needs about it, without the bytes."""
    rows = (
        await s.execute(
            select(
                DashboardImage.key,
                DashboardImage.mime,
                DashboardImage.width,
                DashboardImage.height,
                DashboardImage.size,
                DashboardImage.sha256,
            )
            .where(DashboardImage.dashboard_id == d.id)
            .order_by(DashboardImage.key)
        )
    ).all()
    return {
        r.key: {
            "mime": r.mime,
            "width": r.width,
            "height": r.height,
            "size": r.size,
            "version": r.sha256[:12],
        }
        for r in rows
    }


async def get(s: AsyncSession, d: Dashboard, key: str) -> DashboardImage | None:
    return await s.scalar(
        select(DashboardImage)
        .options(undefer(DashboardImage.data))
        .where(DashboardImage.dashboard_id == d.id, DashboardImage.key == key)
    )
