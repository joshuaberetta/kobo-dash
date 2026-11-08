"""The poller worker: `python -m kobo_dash.worker`.

Every POLL_TICK seconds it claims due projects, and due EspoCRM feeds (feeds.py), with
`FOR UPDATE SKIP LOCKED`, so several workers never poll the same one. A claim pushes
`next_poll_at` out by a lease; poller.poll() (or feeds.poll()) then sets the real next
time. If a worker dies mid-poll, the lease runs out and another one picks it up.
"""

import asyncio
import contextlib
import logging
import signal

from sqlalchemy import text

from kobo_dash import db, feeds, poller
from kobo_dash.config import get_settings

LEASE_SECONDS = 900
log = logging.getLogger("kobo_dash.worker")

_CLAIM = text(
    """
    UPDATE projects SET next_poll_at = now() + make_interval(secs => :lease)
    WHERE id IN (
        SELECT id FROM projects WHERE next_poll_at <= now()
        ORDER BY next_poll_at LIMIT :n FOR UPDATE SKIP LOCKED
    )
    RETURNING id
    """
)


async def claim(n: int) -> list[int]:
    async with db.session() as s:
        rows = await s.execute(_CLAIM, {"lease": LEASE_SECONDS, "n": n})
        return [r[0] for r in rows]


async def _one(project_id: int) -> None:
    try:
        result = await poller.poll(project_id)
    except Exception:
        # Not the exception text: it may include a query or a row. The project stays
        # leased and is retried when the lease runs out.
        log.error("poll crashed for project %s", project_id)
        return
    log.info(
        "polled project %s: %s, +%d ~%d -%d%s",
        project_id,
        result.status,
        result.fetched,
        result.updated,
        result.deleted,
        " (reconciled)" if result.reconciled else "",
    )


async def _feed(feed_id: int) -> None:
    try:
        status = await feeds.poll(feed_id)
    except Exception:
        log.error("poll crashed for EspoCRM feed %s", feed_id)  # not the text: it may hold a row
        return
    log.info("polled EspoCRM feed %s: %s", feed_id, status)


async def run_once() -> int:
    """One tick: claim and poll what is due. Returns how many were polled."""
    n = get_settings().poll_parallel
    ids = await claim(n)
    feed_ids = await feeds.claim(n, LEASE_SECONDS)
    await asyncio.gather(*(_one(i) for i in ids), *(_feed(i) for i in feed_ids))
    return len(ids) + len(feed_ids)


async def run(stop: asyncio.Event) -> None:
    tick = get_settings().poll_tick
    while not stop.is_set():
        try:
            busy = await run_once()
        except Exception:
            log.error("worker tick failed; retrying")
            busy = 0
        if not busy:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=tick)
    await db.dispose()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    # Never log SQL or HTTP details: they can carry query strings.
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    async def _main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        log.info("worker started")
        await run(stop)

    asyncio.run(_main())


if __name__ == "__main__":
    main()
