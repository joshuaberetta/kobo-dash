"""Images and the about widget (plans/story-plan.md, step 6): re-encoding (EXIF and GPS
gone, turned upright, scaled, transparency kept), the refusals, the admin upload, the
routes and their access, the spec's image widget and cover, the share card's image,
and the about widget's numbers, worked out by hand on tests/sample.py."""

import copy
import io

import pytest
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import select

from kobo_dash import access, db, images, views
from kobo_dash import spec as specs
from kobo_dash.models import Dashboard
from tests.test_settings import GOOD, admin, dash  # noqa: F401  (fixtures)
from tests.test_story import STORY

GPS = 0x8825
ORIENTATION = 0x0112


def jpeg_with_gps(size=(40, 20), orientation: int | None = None) -> bytes:
    im = Image.new("RGB", size, (200, 30, 30))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    gps = exif.get_ifd(GPS)
    gps[1], gps[2], gps[3], gps[4] = "S", (1.0, 17.0, 31.0), "E", (36.0, 49.0, 2.0)
    if orientation:
        exif[ORIENTATION] = orientation
    out = io.BytesIO()
    im.save(out, "JPEG", exif=exif)
    return out.getvalue()


def png(size=(10, 10), mode="RGBA") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, (0, 0, 0, 0) if mode == "RGBA" else 0).save(out, "PNG")
    return out.getvalue()


def test_reencoding_drops_exif_and_gps():
    raw = jpeg_with_gps()
    assert Image.open(io.BytesIO(raw)).getexif().get_ifd(GPS)  # it was there
    data, mime, w, h = images.encode(raw)
    assert mime == "image/webp" and (w, h) == (40, 20)
    out = Image.open(io.BytesIO(data))
    assert out.format == "WEBP"
    assert not out.getexif() and "exif" not in out.info
    assert b"PhoneMaker" not in data


def test_upright_scaled_and_transparent():
    _, _, w, h = images.encode(jpeg_with_gps((40, 20), orientation=6))  # turned 90°
    assert (w, h) == (20, 40)
    _, mime, w, h = images.encode(jpeg_with_gps((3000, 1000)))
    assert (w, h) == (2400, 800) and mime == "image/webp"
    data, mime, _, _ = images.encode(png())
    assert mime == "image/png" and Image.open(io.BytesIO(data)).mode == "RGBA"
    # An opaque PNG becomes a WebP.
    assert images.encode(png(mode="L"))[1] == "image/webp"


@pytest.mark.parametrize(
    "raw, message",
    [
        (b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "can read"),
        (b"not an image at all", "can read"),
        (b"x" * (images.MAX_IN + 1), "under 5 MB"),
    ],
)
def test_refusals(raw, message):
    with pytest.raises(images.ImageProblem, match=message):
        images.encode(raw)


def test_a_gif_and_a_decompression_bomb_are_refused():
    out = io.BytesIO()
    Image.new("P", (4, 4)).save(out, "GIF")
    with pytest.raises(images.ImageProblem, match="JPEG, PNG or WebP"):
        images.encode(out.getvalue())
    bomb = io.BytesIO()
    Image.new("1", (8000, 8000)).save(bomb, "PNG")  # 64 M pixels in a few KB
    assert len(bomb.getvalue()) < images.MAX_IN
    with pytest.raises(images.ImageProblem, match="too many pixels"):
        images.encode(bomb.getvalue())


def test_keys():
    assert images.key_from("", "My Flood Photo.JPG") == "my-flood-photo"
    assert images.key_from("cover_1", "x.png") == "cover_1"
    with pytest.raises(images.ImageProblem):
        images.key_from("Not a key!", "x.png")


def test_the_spec():
    spec = copy.deepcopy(STORY)
    spec["story"]["cover"] = {"image": "flood", "alt": "A flooded street"}
    spec["pages"][0]["rows"].append(
        {
            "widgets": [
                {
                    "id": "pic",
                    "type": "image",
                    "image": "flood",
                    "alt": {"en": "Water"},
                    "caption": "After the rains",
                    "credit": "Photo: the team",
                },
                {"id": "ab", "type": "about"},
            ]
        }
    )
    parsed = specs.parse(spec)
    assert parsed.story.cover.image == "flood" and parsed.widget("pic").credit == "Photo: the team"
    assert specs.image_problems(parsed, {"flood"}) == []
    assert specs.image_problems(parsed, set()) == [
        "widget pic: there is no image 'flood'; upload it in the dashboard's settings.",
        "the cover: there is no image 'flood'; upload it in the dashboard's settings.",
    ]
    for bad in ({"alt": ""}, {"alt": None}, {"image": "Not a key!"}):
        broken = copy.deepcopy(spec)
        broken["pages"][0]["rows"][-1]["widgets"][0].update(bad)
        with pytest.raises(ValidationError):
            specs.parse(broken)
    # An image can be a scrolly graphic.
    assert "image" in specs.GRAPHIC_TYPES


async def _d(slug: str) -> Dashboard:
    async with db.session() as s:
        return await s.scalar(select(Dashboard).where(Dashboard.slug == slug))


async def test_upload_serve_and_remove(client, dash, admin):  # noqa: F811
    files = {"image": ("Flood photo.jpg", jpeg_with_gps(), "image/jpeg")}
    resp = await admin("/images", files=files)
    assert "Saved the image flood-photo (40 × 20 px)" in resp.text
    assert "flood-photo" in resp.text and "40 × 20 px" in resp.text
    async with db.session() as s:
        found = await images.listing(s, await _d(dash))
    v = found["flood-photo"]["version"]
    img = await client.get(f"/api/d/{dash}/images/flood-photo", params={"v": v})
    assert img.status_code == 200 and img.headers["content-type"] == "image/webp"
    assert img.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert img.headers["x-content-type-options"] == "nosniff"
    assert b"PhoneMaker" not in img.content
    # Without its version, it isn't cached for good; the editor's route is the owner's.
    stale = await client.get(f"/api/d/{dash}/images/flood-photo")
    assert stale.headers["cache-control"] == "private, max-age=3600"
    owner = await client.get(f"/admin/api/d/{dash}/images/flood-photo", params={"v": v})
    assert owner.status_code == 200 and owner.headers["cache-control"] == "private, max-age=3600"
    # The same key replaces it.
    await admin(
        "/images", data={"key": "flood-photo"}, files={"image": ("x.png", png(), "image/png")}
    )
    async with db.session() as s:
        assert (await images.listing(s, await _d(dash)))["flood-photo"]["version"] != v
    # A bad file is refused with a reason.
    bad = await admin("/images", files={"image": ("x.svg", b"<svg/>", "image/svg+xml")})
    assert bad.status_code == 400 and "can read" in bad.text
    await admin("/images/remove", data={"key": "flood-photo"})
    assert (await client.get(f"/api/d/{dash}/images/flood-photo")).status_code == 404


async def test_access(client, dash, admin):  # noqa: F811
    await admin("/images", data={"key": "pic"}, files={"image": ("p.png", png(), "image/png")})
    async with db.session() as s:
        d = await _d(dash)
        await access.set_access(s, await s.get(Dashboard, d.id), "offline")
    assert (await client.get(f"/api/d/{dash}/images/pic")).status_code == 404
    # The owner still sees it, for the editor's preview.
    assert (await client.get(f"/admin/api/d/{dash}/images/pic")).status_code == 200
    client.cookies.clear()
    assert (await client.get(f"/admin/api/d/{dash}/images/pic")).status_code == 401


async def test_the_limit(dash):  # noqa: F811
    async with db.session() as s:
        d = await _d(dash)
        for i in range(images.MAX_IMAGES):
            await images.save(s, d, f"p{i}", png((2, 2)))
        with pytest.raises(images.ImageProblem, match="20 images at most"):
            await images.save(s, d, "one-more", png((2, 2)))
        await images.save(s, d, "p0", png((3, 3)))  # replacing is fine


async def test_payloads_cover_and_share_card(client, dash, admin):  # noqa: F811
    await admin(
        "/images", data={"key": "flood"}, files={"image": ("f.jpg", jpeg_with_gps(), "image/jpeg")}
    )
    spec = copy.deepcopy(STORY)
    spec["story"]["cover"] = {"image": "flood", "alt": "A flooded street"}
    spec["pages"][0]["rows"].append(
        {
            "widgets": [
                {
                    "id": "pic",
                    "type": "image",
                    "image": "flood",
                    "alt": "Water",
                    "caption": "After the rains",
                },
                {"id": "gone", "type": "image", "image": "nope", "alt": "Missing"},
            ]
        }
    )
    async with db.session() as s:
        d = await s.get(Dashboard, (await _d(dash)).id)
        _, problems = await views.save_spec(s, d, spec, "mcp")
        story = await views.story(s, d)
        listed = await images.listing(s, d)
    assert problems == [
        "widget gone: there is no image 'nope'; upload it in the dashboard's settings."
    ]
    v = listed["flood"]["version"]
    assert story["story"]["cover"] == {
        "src": f"/api/d/{dash}/images/flood?v={v}",
        "width": 40,
        "height": 20,
        "alt": "A flooded street",
    }
    pic, gone = story["chapters"][0]["rows"][-1]
    assert pic == {
        "id": "pic",
        "type": "image",
        "image": "flood",
        "alt": "Water",
        "caption": "After the rains",
        "src": f"/api/d/{dash}/images/flood?v={v}",
        "width": 40,
        "height": 20,
    }
    assert gone["missing"] is True and "src" not in gone
    html = (await client.get(f"/d/{dash}")).text
    if "kd-format" not in html:
        pytest.skip("build the viewer first: cd frontend && npm run build")
    assert (
        f'<meta property="og:image" content="http://testserver/api/d/{dash}/images/flood?v={v}">'
        in html
        or (f'/api/d/{dash}/images/flood?v={v}">' in html)
    )
    assert '<meta property="og:image:alt" content="A flooded street">' in html
    assert '<meta name="twitter:card" content="summary_large_image">' in html
    # A password dashboard's link preview shows no image.
    async with db.session() as s:
        dd = await s.get(Dashboard, d.id)
        await access.set_access(s, dd, "password")
        await access.set_password(s, dd, "correct horse", "correct horse")
    await client.post(f"/d/{dash}/password", data={"password": "correct horse"})
    assert "og:image" not in (await client.get(f"/d/{dash}")).text


async def test_the_about_widget(dash):  # noqa: F811
    """GOOD's base keeps submissions with a validation status: the odd _ids, 5 of 10."""
    spec = copy.deepcopy(GOOD)
    spec["min_n"] = 3
    spec["calculated"] = [
        {
            "id": "busy",
            "kind": "bands",
            "label": "Hours",
            "field": "hours",
            "bands": [{"label": "Few", "max": 3}, {"label": "Many", "min": 3}],
        },
        {"id": "len", "kind": "duration", "label": "Interview", "start": "joined", "end": "joined"},
    ]
    spec["pages"][0]["rows"].append({"widgets": [{"id": "ab", "type": "about", "title": "About"}]})
    async with db.session() as s:
        d = await s.get(Dashboard, (await _d(dash)).id)
        await views.save_spec(s, d, spec, "mcp")
        page = await views.page(s, d)
    ab = page["rows"][-1][0]
    assert ab["n"] == 5 and ab["total"] == 10
    assert ab["base"] == ["Validation status is answered"]
    assert ab["min_n"] == 3
    assert ab["calculated"] == [
        {"label": "Hours", "what": "Hours in ranges"},
        {"label": "Interview", "what": "the time from Joined to Joined, in minutes"},
    ]
    assert ab["refresh_seconds"] == d.refresh_seconds and ab["as_of"]


def test_conditions_in_words():
    from kobo_dash import engine
    from kobo_dash.form import build
    from tests.sample import CONTENT

    f = build(CONTENT, None)
    said = [
        engine.in_words(specs.Condition(field=x, op=op, value=v), f)
        for x, op, v in (
            ("region", "eq", "north"),
            ("region", "in", ["north", "south"]),
            ("hours", "gte", 3),
            ("_validation_status", "eq", "validation_status_approved"),
            ("comment", "missing", None),
            ("g/played", "has", "golf"),
        )
    ]
    assert said == [
        "Region is North",
        "Region is one of North, South",
        "Hours is at least 3",
        "Validation status is Approved",
        "Comment is not answered",
        "Sports played includes Golf",
    ]
