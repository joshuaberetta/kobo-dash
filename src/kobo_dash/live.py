"""Live updates for open dashboards (plan, "Live updates in open browsers").

One LISTEN connection per web process hears the poller (`dash_updates`:
"project:data_version:status"), spec saves (`dash_layout`: "dashboard:revision") and
access changes (`dash_access`: "dashboard:password_version:mode"), and hands each
event to the queues of the streams watching that project or dashboard. Events carry
versions, never data: browsers refetch through the normal, access-checked API.
"""

import asyncio
import contextlib
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from kobo_dash.access import ACCESS_CHANNEL
from kobo_dash.config import get_settings
from kobo_dash.poller import CHANNEL as DATA_CHANNEL
from kobo_dash.views import LAYOUT_CHANNEL

log = logging.getLogger("kobo_dash.live")
RECONNECT = 5.0
HEALTH_CHECK = 60.0
QUEUE = 100


@dataclass(eq=False)  # one per connection, compared by identity
class Stream:
    dashboard_id: int
    project_id: int | None
    ip: str
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(QUEUE))


class Broker:
    def __init__(self) -> None:
        self.by_project: dict[int, set[Stream]] = defaultdict(set)
        self.by_dashboard: dict[int, set[Stream]] = defaultdict(set)
        self.per_ip: dict[str, int] = defaultdict(int)
        self.count = 0
        self._task: asyncio.Task | None = None
        self.listening = asyncio.Event()

    # -- streams ------------------------------------------------------------------

    def full(self, ip: str) -> bool:
        s = get_settings()
        return self.count >= s.max_streams or self.per_ip[ip] >= s.max_streams_per_ip

    def open(self, dashboard_id: int, project_id: int | None, ip: str) -> Stream:
        stream = Stream(dashboard_id, project_id, ip)
        self.by_dashboard[dashboard_id].add(stream)
        if project_id is not None:
            self.by_project[project_id].add(stream)
        self.per_ip[ip] += 1
        self.count += 1
        return stream

    def close(self, stream: Stream) -> None:
        self.by_dashboard[stream.dashboard_id].discard(stream)
        if stream.project_id is not None:
            self.by_project[stream.project_id].discard(stream)
        self.per_ip[stream.ip] -= 1
        if self.per_ip[stream.ip] <= 0:
            del self.per_ip[stream.ip]
        self.count -= 1

    @staticmethod
    def _put(streams: set[Stream], event: dict[str, Any]) -> None:
        for s in list(streams):
            with contextlib.suppress(asyncio.QueueFull):  # a stuck reader misses events
                s.queue.put_nowait(event)

    def dispatch(self, channel: str, payload: str) -> None:
        parts = payload.split(":")
        try:
            key = int(parts[0])
        except (ValueError, IndexError):
            return
        if channel == DATA_CHANNEL and len(parts) >= 3:
            event = {"event": "data", "data_version": int(parts[1]), "status": parts[2]}
            self._put(self.by_project.get(key, set()), event)
        elif channel == LAYOUT_CHANNEL and len(parts) >= 2:
            self._put(
                self.by_dashboard.get(key, set()),
                {"event": "layout", "spec_revision": int(parts[1])},
            )
        elif channel == ACCESS_CHANNEL and len(parts) >= 3:
            self._put(
                self.by_dashboard.get(key, set()),
                {"event": "access", "password_version": int(parts[1]), "mode": parts[2]},
            )

    # -- listening ----------------------------------------------------------------

    def start(self) -> None:
        self._task = asyncio.create_task(self._listen())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _listen(self) -> None:
        dsn = get_settings().database_url.replace("postgresql+asyncpg://", "postgresql://")
        dsn = dsn.replace("ssl=", "sslmode=")
        while True:
            conn = None
            try:
                conn = await asyncpg.connect(dsn)
                for channel in (DATA_CHANNEL, LAYOUT_CHANNEL, ACCESS_CHANNEL):
                    await conn.add_listener(channel, self._heard)
                lost = asyncio.Event()
                conn.add_termination_listener(lambda _c, lost=lost: lost.set())
                self.listening.set()
                while not lost.is_set():
                    try:
                        await asyncio.wait_for(lost.wait(), timeout=HEALTH_CHECK)
                    except TimeoutError:
                        # A silently dead connection never terminates: ask it.
                        await conn.execute("SELECT 1")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("live updates: lost the database listener; reconnecting")
            finally:
                self.listening.clear()
                if conn is not None and not conn.is_closed():
                    with contextlib.suppress(Exception):
                        await conn.close()
            await asyncio.sleep(RECONNECT)

    def _heard(self, conn: Any, pid: int, channel: str, payload: str) -> None:
        self.dispatch(channel, payload)


broker = Broker()
