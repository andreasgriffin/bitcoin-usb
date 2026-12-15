"""Read installed firmware versions from supported USB wallets."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import hid
from hwilib.devices.bitbox02_lib.communication import devices
from hwilib.devices.bitbox02_lib.communication.devices import DeviceInfo
from hwilib.devices.coldcard import ColdcardClient
from hwilib.devices.digitalbitbox import get_firmware_version
from hwilib.devices.keepkey import KeepkeyClient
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


def _bitbox_version(path: str) -> str:
    for info in devices.get_any_bitbox02s():
        if info["path"].decode() == path:
            return bitbox_version(info)
    raise RuntimeError("Selected BitBox02 is no longer available in normal mode.")


def _jade_version(path: str) -> str:
    return str(jade_info(path)["JADE_VERSION"])


def _trezor_version(path: str) -> str:
    with trezor_client(path) as client:
        return trezor_installed_version(client)


def _coldcard_version(path: str) -> str:
    client = ColdcardClient(path)
    try:
        return str(client.device.firmware_version()[1])
    finally:
        client.close()


def _bitbox01_version(path: str) -> str:
    device = hid.device()
    try:
        device.open_path(path.encode())
        return ".".join(map(str, get_firmware_version(device)))
    finally:
        device.close()


def _keepkey_version(path: str) -> str:
    client = KeepkeyClient(path)
    try:
        features = client.client.refresh_features()
        return f"{features.major_version}.{features.minor_version}.{features.patch_version}"
    finally:
        client.close()


READERS: dict[str, Callable[[str], str]] = {
    "bitbox02": _bitbox_version,
    "coldcard": _coldcard_version,
    "digitalbitbox": _bitbox01_version,
    "jade": _jade_version,
    "keepkey": _keepkey_version,
    "trezor": _trezor_version,
}


def installed_version(device_type: str, path: str) -> str:
    reader = READERS.get(device_type.lower())
    if reader is None:
        raise ValueError("Firmware version lookup is not supported for this device.")
    return reader(path)
