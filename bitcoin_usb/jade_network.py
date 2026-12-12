"""HTTP transport for Jade's PIN server requests."""

import json
import logging
from typing import Any
from urllib.parse import urlsplit

import requests
from bitcoin_safe_lib.proxy_info import ProxyInfo

logger = logging.getLogger(__name__)


def jade_http_request(params: dict[str, Any], proxy_info: ProxyInfo) -> dict[str, Any]:
    """Implement Jade's HTTP callback while keeping requests on the configured proxy."""
    urls = params["urls"]
    onion_urls = [url for url in urls if (urlsplit(url).hostname or "").endswith(".onion")]
    clearnet_urls = [url for url in urls if url not in onion_urls]
    candidates = onion_urls + clearnet_urls if proxy_info.scheme.endswith("h") else clearnet_urls
    if not candidates:
        raise ValueError("Jade did not supply a URL compatible with the proxy.")
    method = params["method"]
    if method not in {"GET", "POST"}:
        raise ValueError(f"Unsupported Jade HTTP method: {method}")
    use_json = params.get("accept") in {"json", "application/json"}
    data = params.get("data")
    if method == "POST" and use_json:
        data = json.dumps(data)
    try:
        response = requests.request(
            method, candidates[0], data=data, proxies=proxy_info.get_requests_proxy_dict(), timeout=(10, 30)
        )
        response.raise_for_status()
        body = response.json() if use_json else response.text if response.encoding else response.content
        return {"body": body}
    except requests.RequestException as exc:
        logger.warning("Jade HTTP request failed: %s", exc)
        return {"body": None}
