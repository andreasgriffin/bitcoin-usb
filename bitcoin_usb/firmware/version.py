"""Read installed firmware versions from supported USB wallets."""

from collections.abc import Callable

import hid
from hwilib.devices.bitbox02_lib.communication import devices
from hwilib.devices.coldcard import ColdcardClient
from hwilib.devices.digitalbitbox import get_firmware_version
from hwilib.devices.keepkey import KeepkeyClient

from .device_info import bitbox_version, jade_info, trezor_client, trezor_installed_version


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
