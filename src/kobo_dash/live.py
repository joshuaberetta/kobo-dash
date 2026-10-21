"""Live updates for open dashboards (plan, "Live updates in open browsers").

One LISTEN connection per web process hears the poller (`dash_updates`:
"project:data_version:status"), spec saves (`dash_layout`: "dashboard:revision") and
access changes (`dash_access`: "dashboard:password_version:mode"), and hands each
event to the queues of the streams watching that project or dashboard. A dashboard
may read several projects: its `data` events carry the sum of their versions and the
worst of their states (dashboards.data_version, dashboards.worst). Events carry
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
from kobo_dash.dashboards import worst as _worst
from kobo_dash.poller import CHANNEL as DATA_CHANNEL
from kobo_dash.views import LAYOUT_CHANNEL

log = logging.getLogger("kobo_dash.live")
RECONNECT = 5.0
HEALTH_CHECK = 60.0
QUEUE = 100


@dataclass(eq=False)  # one per connection, compared by identity
class Stream:
    dashboard_id: int
    # The dashboard's projects, each with its last known (data_version, status): a
    # `data` event carries the dashboard's version and state over all of them.
    projects: dict[int, tuple[int, str]]
    ip: str
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(QUEUE))
    # The dashboard's uploaded tables and their versions, which count in data_version.
    tables: dict[int, int] = field(default_factory=dict)

    def heard(self, project_id: int, data_version: int, status: str) -> dict[str, Any]:
        self.projects[project_id] = (data_version, status)
        return self._event()

    def heard_table(self, table_id: int, version: int) -> dict[str, Any]:
        self.tables[table_id] = version
        return self._event()

    def _event(self) -> dict[str, Any]:
        return {
            "event": "data",
            "data_version": sum(v for v, _ in self.projects.values()) + sum(self.tables.values()),
            "status": _worst([st for _, st in self.projects.values()]),
        }


class Broker:
    def __init__(self) -> None:
        self.by_project: dict[int, set[Stream]] = defaultdict(set)
        self.by_table: dict[int, set[Stream]] = defaultdict(set)
        self.by_dashboard: dict[int, set[Stream]] = defaultdict(set)
        self.per_ip: dict[str, int] = defaultdict(int)
        self.count = 0
        self._task: asyncio.Task | None = None
        self.listening = asyncio.Event()

    # -- streams ------------------------------------------------------------------

    def full(self, ip: str) -> bool:
        s = get_settings()
        return self.count >= s.max_streams or self.per_ip[ip] >= s.max_streams_per_ip

    def open(
        self,
        dashboard_id: int,
        projects: dict[int, tuple[int, str]],
        ip: str,
        tables: dict[int, int] | None = None,
    ) -> Stream:
        stream = Stream(dashboard_id, dict(projects), ip, tables=dict(tables or {}))
        self.by_dashboard[dashboard_id].add(stream)
        for project_id in projects:
            self.by_project[project_id].add(stream)
        for table_id in stream.tables:
            self.by_table[table_id].add(stream)
        self.per_ip[ip] += 1
        self.count += 1
        return stream

    def close(self, stream: Stream) -> None:
        self.by_dashboard[stream.dashboard_id].discard(stream)
        for project_id in stream.projects:
            self.by_project[project_id].discard(stream)
        for table_id in stream.tables:
            self.by_table[table_id].discard(stream)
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
        if channel == DATA_CHANNEL and parts[0] == "table" and len(parts) == 3:
            # An uploaded table's new version (tables.py): "table:<id>:<version>".
            try:
                table_id, version = int(parts[1]), int(parts[2])
            except ValueError:
                return
            for stream in list(self.by_table.get(table_id, set())):
                self._put({stream}, stream.heard_table(table_id, version))
            return
        try:
            key = int(parts[0])
        except (ValueError, IndexError):
            return
        if channel == DATA_CHANNEL and len(parts) >= 3:
            for stream in list(self.by_project.get(key, set())):
                self._put({stream}, stream.heard(key, int(parts[1]), parts[2]))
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
