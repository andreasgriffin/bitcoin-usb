"""Shared read-only device information used by firmware operations."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from hwilib.devices.bitbox02_lib.communication import devices
from hwilib.devices.bitbox02_lib.communication.devices import DeviceInfo
from jadepy import JadeAPI
from trezorlib.client import TrezorClient

from bitcoin_usb.trezor_thp import TrezorThpClient


def bitbox_version(info: DeviceInfo) -> str:
    return str(devices.parse_device_version(info["serial_number"]))


def jade_info(path: str, timeout: int = 15) -> dict[str, Any]:
    with JadeAPI.create_serial(device=path, timeout=timeout) as client:
        return client.get_version_info()


@contextmanager
def trezor_client(path: str) -> Iterator[TrezorClient]:
    connection = TrezorThpClient(path=path, prefix_search=False)
    try:
        connection.refresh_features()
        yield connection.client
    finally:
        connection.close()


def trezor_installed_version(client: TrezorClient) -> str:
    if not client.features.bootloader_mode:
        return ".".join(map(str, client.version))
    features = client.features
    installed = (features.fw_major, features.fw_minor, features.fw_patch)
    if features.firmware_present is False:
        return "not installed"
    if None in installed:
        raise RuntimeError("Bootloader does not report installed firmware version; use Trezor Suite.")
    return ".".join(map(str, installed))
