"""Settings from the environment. The plan is plans/dashboards-plan.md."""

from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings

# The Kobo servers dashboards can read (plan, "Decisions": kf and eu only).
DEFAULT_SERVERS = "https://kf.kobotoolbox.org,https://eu.kobotoolbox.org"


class Settings(BaseSettings):
    # postgresql+asyncpg://user:pass@host:5432/db
    database_url: str = "postgresql+asyncpg://kobo_dash:kobo_dash@127.0.0.1:5433/kobo_dash"
    # This service's public URL, and kobo-mcp's, which signs owners in.
    public_url: str = "https://dash.kobolabs.dev"
    mcp_url: str = "https://mcp.kobolabs.dev"
    # The Ed25519 public key matching kobo-mcp's DASH_SIGNING_KEY: base64url, 32 bytes.
    dash_public_key: str = ""
    # Signs the session and sign-in cookies. Any long random string; SECRET.
    secret_key: str = ""
    session_ttl: int = 12 * 3600
    allowed_servers: str = DEFAULT_SERVERS
    host: str = "127.0.0.1"
    port: int = 8000
    # SECRET. Encrypts dashboard-account tokens: `kid:base64key,...`, current key first
    # (crypto.py: new_key_spec()). Needed by the web app (to store) and the worker (to use).
    cred_keys: str = ""
    # Poller (plan, "Polling").
    kobo_timeout: float = 15.0
    kobo_concurrency: int = 4
    min_poll_seconds: int = 300
    max_submissions: int = 100_000
    reconcile_every: int = 6
    reconcile_always_below: int = 5000
    poll_tick: float = 5.0
    poll_parallel: int = 4
    refresh_now_seconds: int = 60
    # A published narrative needs review when a share moves this many points, or another
    # number by this fraction (secondary-evidence-plan.md, "Drift").
    drift_pct_points: float = 5.0
    drift_relative: float = 0.2
    # Viewer side (plan, "Viewer access", "Live updates in open browsers").
    # Header with the caller's IP behind a proxy (DO: do-connecting-ip); empty = socket peer.
    client_ip_header: str = ""
    max_streams: int = 5000
    max_streams_per_ip: int = 20
    stream_ping_seconds: float = 25.0
    # The basemap under maps: an XYZ raster tile URL ({z}/{x}/{y}), its required credit
    # line and link, and the deepest zoom offered. Empty TILE_URL turns basemaps off.
    # Viewers' browsers fetch tiles from this host directly (CSP img-src allows it): https,
    # or http when PUBLIC_URL is http too (see tile_origin).
    # OpenStreetMap's tile policy: https://operations.osmfoundation.org/policies/tiles/
    tile_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    tile_attribution: str = "© OpenStreetMap contributors"
    tile_attribution_url: str = "https://www.openstreetmap.org/copyright"
    tile_max_zoom: int = 17
    # Pre-fetched geoBoundaries layers (scripts/fetch_boundaries.py writes them as
    # KEN_ADM1.geojson + KEN_ADM1.json). When set, "get administrative areas" reads only
    # from here and never calls geoBoundaries: for an offline box.
    boundaries_dir: str = ""
    # Comma-separated origins whose links are accepted as evidence sources besides public
    # https ones, e.g. an offline box's document library (http://kobo.local).
    local_evidence_origins: str = ""
    # Comma-separated EspoCRM origins accepted besides public https ones, e.g. an offline
    # box's own EspoCRM (http://espo.local); anything else on a private address is refused.
    local_espo_origins: str = ""
    espo_timeout: float = 30.0

    @property
    def local_evidence(self) -> frozenset[str]:
        return frozenset(
            o.strip().rstrip("/").lower()
            for o in self.local_evidence_origins.split(",")
            if o.strip()
        )

    @property
    def local_espo(self) -> frozenset[str]:
        return frozenset(
            o.strip().rstrip("/").lower() for o in self.local_espo_origins.split(",") if o.strip()
        )

    @property
    def tile_origin(self) -> str | None:
        """The tile host's origin, for the CSP. https, or http when this service is itself
        on http (an offline box serving its own tiles): an https page couldn't load http
        tiles anyway (mixed content)."""
        parts = urlsplit(self.tile_url)
        if not parts.netloc:
            return None
        if parts.scheme == "https" or (parts.scheme == "http" and not self.secure_cookies):
            return f"{parts.scheme}://{parts.netloc}"
        return None

    @property
    def basemap(self) -> dict | None:
        if not self.tile_origin:
            return None
        return {
            "url": self.tile_url,
            "attribution": self.tile_attribution,
            "attribution_url": self.tile_attribution_url,
            "max_zoom": self.tile_max_zoom,
        }

    @field_validator("database_url")
    @classmethod
    def _asyncpg_url(cls, value: str) -> str:
        """DO gives `postgresql://...?sslmode=require`; asyncpg wants its own scheme and
        `ssl=` instead of `sslmode=`."""
        parts = urlsplit(value)
        scheme = parts.scheme
        if scheme in ("postgres", "postgresql"):
            scheme = "postgresql+asyncpg"
        query = [("ssl" if k == "sslmode" else k, v) for k, v in parse_qsl(parts.query)]
        return urlunsplit(parts._replace(scheme=scheme, query=urlencode(query)))

    @property
    def servers(self) -> frozenset[str]:
        return frozenset(s.strip().rstrip("/") for s in self.allowed_servers.split(",") if s)

    @property
    def secure_cookies(self) -> bool:
        return self.public_url.startswith("https://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
