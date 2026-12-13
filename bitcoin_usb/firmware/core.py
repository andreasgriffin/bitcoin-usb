"""Shared, GUI-independent firmware update types and validation."""

import hashlib
import re
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

import requests
from bitcoin_safe_lib.proxy_info import ProxyInfo

Progress = Callable[[str, int | None], None]
DEVICE_OPERATION_LOCK = threading.Lock()
MAX_IMAGE_BYTES = 32 * 1024 * 1024


class Downloader(Protocol):
    def __call__(
        self,
        url: str,
        host: str,
        limit: int = MAX_IMAGE_BYTES,
        redirect_hosts: tuple[str, ...] = (),
        proxy_info: ProxyInfo | None = None,
    ) -> bytes: ...


@dataclass(frozen=True)
class UpdatePlan:
    model: str
    current: str
    target: str
    verification: str
    install: Callable[[Progress], None]


def one[T](items: Iterable[T], description: str) -> T:
    values = list(items)
    if len(values) != 1:
        raise RuntimeError(f"Connect exactly one {description}; found {len(values)}.")
    return values[0]


class MultipleFirmwareDevices(RuntimeError):
    """More than one firmware-capable USB wallet was detected."""


def ensure_single_firmware_device[T](devices: Sequence[T], vendor: str) -> Sequence[T]:
    """Reject multiple devices of the vendor being updated."""
    if len(devices) > 1:
        raise MultipleFirmwareDevices(
            f"Multiple {vendor} devices detected. Connect only one for firmware updates."
        )
    return devices


def version(value: str) -> tuple[int, int, int]:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        raise ValueError(f"Unsupported stable firmware version: {value}")
    major, minor, patch = map(int, value.split("."))
    return major, minor, patch


class FirmwareUpToDate(ValueError):
    """The installed version is already the latest stable release."""

    def __init__(self, current: str, target: str) -> None:
        self.current = current
        self.target = target
        super().__init__(f"Only upgrades are supported ({current} → {target}).")


def require_upgrade(current: str, target: str) -> None:
    if version(target) == version(current):
        raise FirmwareUpToDate(current, target)
    if version(target) < version(current):
        raise ValueError(f"Only upgrades are supported ({current} → {target}).")


def verify_sha256(data: bytes, expected: str) -> None:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("A complete SHA-256 digest is required.")
    if hashlib.sha256(data).hexdigest() != expected.lower():
        raise ValueError("Firmware SHA-256 mismatch.")


def read_image(path: Path, sha256: str) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(MAX_IMAGE_BYTES + 1)
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Invalid firmware image size.")
    verify_sha256(data, sha256)
    return data


def download(
    url: str,
    host: str,
    limit: int = MAX_IMAGE_BYTES,
    redirect_hosts: tuple[str, ...] = (),
    proxy_info: ProxyInfo | None = None,
) -> bytes:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != host or parsed.fragment:
        raise ValueError("Unexpected firmware download URL.")
    with requests.get(
        url,
        timeout=(10, 30),
        stream=True,
        allow_redirects=False,
        proxies=proxy_info.get_requests_proxy_dict() if proxy_info else None,
    ) as response:
        if response.status_code in {301, 302, 303, 307, 308} and redirect_hosts:
            location = response.headers.get("Location", "")
            destination = urlsplit(location).netloc
            if destination not in redirect_hosts:
                raise ValueError("Unexpected firmware download redirect.")
            # Permit one redirect to an explicitly trusted release-asset host.
            return download(location, destination, limit, proxy_info=proxy_info)
        if response.status_code != 200:
            raise RuntimeError(f"Firmware server returned HTTP {response.status_code}.")
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError("Firmware response too large.")
        if not data:
            raise ValueError("Empty firmware response.")
    return bytes(data)


def poll[T](
    probe: Callable[[], T | None], description: str, timeout: float = 60, progress: Progress | None = None
) -> T:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if result is not None:
            return result
        if progress is not None:
            progress(f"Waiting for {description}", None)
        time.sleep(0.5)
    raise RuntimeError(
        f"Could not confirm {description}. Reconnect and check manually; do not retry blindly."
    )


def exclusive[T](task: Callable[[], T]) -> T:
    if not DEVICE_OPERATION_LOCK.acquire(blocking=False):
        raise RuntimeError("Another hardware wallet operation is active.")
    try:
        return task()
    finally:
        DEVICE_OPERATION_LOCK.release()
