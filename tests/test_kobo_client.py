"""kobo.Kobo: the host guard, retries and error mapping."""

import httpx
import pytest
import respx

from kobo_dash import kobo
from tests.fake_kobo import GOOD, KF


async def test_query_params_are_json_encoded():
    with respx.mock as router:
        route = router.get(url__startswith=f"{KF}/api/v2/x/").respond(200, json={})
        async with kobo.Kobo(KF, GOOD) as k:
            await k.get("/api/v2/x/", {"query": {"_id": {"$gt": 3}}, "limit": 5})
    sent = route.calls[0].request.url
    assert sent.params["query"] == '{"_id":{"$gt":3}}'
    assert sent.params["format"] == "json"
    assert route.calls[0].request.headers["authorization"] == f"Token {GOOD}"


async def test_next_to_another_host_is_refused():
    with respx.mock as router:
        router.get(url__startswith=f"{KF}/api/v2/x/").respond(
            200, json={"results": [{"_id": 1}], "next": "https://evil.example/steal"}
        )
        evil = router.get(url__startswith="https://evil.example").respond(200, json={})
        async with kobo.Kobo(KF, GOOD) as k:
            with pytest.raises(kobo.KoboError, match="another host"):
                async for _ in k.pages("/api/v2/x/"):
                    pass
    assert not evil.called


async def test_redirects_are_not_followed():
    with respx.mock as router:
        router.get(url__startswith=KF).respond(302, headers={"Location": "https://s3.example/x"})
        async with kobo.Kobo(KF, GOOD) as k:
            with pytest.raises(kobo.KoboError, match="redirected"):
                await k.get("/api/v2/x/")


async def test_retries_then_succeeds():
    with respx.mock as router:
        route = router.get(url__startswith=KF).mock(
            side_effect=[
                httpx.Response(503),
                httpx.ConnectError("x"),
                httpx.Response(200, json={"ok": True}),
            ]
        )
        async with kobo.Kobo(KF, GOOD) as k:
            assert await k.get("/api/v2/x/") == {"ok": True}
    assert route.call_count == 3


@pytest.mark.parametrize(
    "status,error",
    [
        (401, kobo.TokenRefused),
        (403, kobo.TokenRefused),
        (404, kobo.NoAccess),
        (503, kobo.Unavailable),
        (400, kobo.KoboError),
    ],
)
async def test_errors_map_and_never_carry_the_token(status, error):
    with respx.mock as router:
        router.get(url__startswith=KF).respond(status, json={"detail": GOOD})
        async with kobo.Kobo(KF, GOOD) as k:
            with pytest.raises(error) as info:
                await k.get("/api/v2/x/", {"query": {"secret": GOOD}})
    assert GOOD not in str(info.value)


def test_plain_http_servers_are_refused():
    with pytest.raises(ValueError):
        kobo.Kobo("http://kf.kobotoolbox.org", GOOD)
