"""One download, for the catalogue importers. Failures are OSError."""
import urllib.request

from http_config import EDSM_USER_AGENT


def get(url: str, timeout: float = 30) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": EDSM_USER_AGENT}), timeout=timeout) as r:
        return r.read()
