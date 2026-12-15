"""BitBox02 and BitBox02 Nova: latest official signed release, USB bootloader.

The BitBox bootloader verifies manufacturer signatures on device. The host
checks the container, edition and official GitHub release asset digest before
allowing an erase. Bluetooth updates and recovery are not handled here.
"""

import json
import re
import struct

import hid
from bitcoin_safe_lib.proxy_info import ProxyInfo
from hwilib.devices.bitbox02 import Bitbox02Client
from hwilib.devices.bitbox02_lib.bitbox02 import bootloader as bl
from hwilib.devices.bitbox02_lib.communication import devices, u2fhid
from hwilib.devices.bitbox02_lib.communication.devices import DeviceInfo

from bitcoin_usb.device import DialogNoiseConfig

from .core import (
    Downloader,
    MultipleFirmwareDevices,
    Progress,
    UpdatePlan,
    download,
    one,
    poll,
    require_upgrade,
    verify_sha256,
    version,
)

RELEASE_REPOSITORY = "BitBoxSwiss/bitbox02-firmware"
RELEASES_URL = f"https://api.github.com/repos/{RELEASE_REPOSITORY}/releases?per_page=100"
ASSET_HOSTS = ("release-assets.githubusercontent.com", "objects.githubusercontent.com")


class FirmwareNoiseConfig(DialogNoiseConfig):
    def attestation_check(self, result: bool) -> None:
        if not result:
            raise RuntimeError("BitBox02 attestation failed; firmware installation was stopped.")
        super().attestation_check(result)


def _select_release(releases, edition: str, product: str = "bitbox02") -> tuple[str, str, str]:
    candidates = []
    for release in releases:
        if release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name", "")
        match = re.fullmatch(r"firmware/v([0-9]+\.[0-9]+\.[0-9]+)", tag)
        if not match:
            continue
        target = match.group(1)
        name = f"firmware-{product}-{edition}.v{target}.signed.bin"
        url = f"https://github.com/{RELEASE_REPOSITORY}/releases/download/{tag}/{name}"
        for asset in release.get("assets", []):
            if asset.get("name") == name:
                candidates.append((version(target), target, url, asset.get("digest")))
    if not candidates:
        raise RuntimeError("No official stable BitBox02 firmware release found for this edition.")

    def release_version(candidate):
        return candidate[0]

    _, target, url, digest = max(candidates, key=release_version)
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        raise ValueError("Latest BitBox02 release has no valid SHA-256 asset digest.")
    return target, url, digest.removeprefix("sha256:")


def _connected_devices() -> tuple[list[DeviceInfo], list[DeviceInfo]]:
    normal = devices.get_any_bitbox02s()
    bootloaders = devices.get_any_bitbox02_bootloaders()
    if len(normal) + len(bootloaders) > 1:
        raise MultipleFirmwareDevices(
            "Multiple BitBox devices detected. Connect only one BitBox for firmware updates."
        )
    return normal, bootloaders


def _normal_device() -> DeviceInfo:
    normal, bootloaders = _connected_devices()
    if bootloaders:
        raise RuntimeError("Disconnect all BitBox bootloader devices before starting an upgrade.")
    return one(normal, "normal-mode BitBox02")


def _version(info) -> str:
    return str(devices.parse_device_version(info["serial_number"]))


def _check_intermediate_upgrades(current: int, target: int, boot_version: str) -> None:
    """Reject updates that must pass through BitBoxApp's intermediate releases."""
    boot = version(boot_version)
    if (
        (target > 36 and current <= 36)
        or (target > 50 and (current < 50 or boot < (1, 2, 2)))
        or (target > 56 and (current < 56 or boot < (1, 2, 3)))
    ):
        raise RuntimeError("BitBox02 requires an intermediate upgrade; use BitBoxApp.")


def prepare(
    path: str, progress: Progress, proxy_info: ProxyInfo | None = None, downloader: Downloader | None = None
) -> UpdatePlan:
    fetch = downloader or download
    info = _normal_device()
    if info["path"].decode() != path:
        raise RuntimeError("Selected BitBox02 USB path is no longer available.")
    product = info["product_string"]
    editions = {
        devices.BITBOX02BTC: (
            devices.BB02BTC_BOOTLOADER,
            bl.SIGDATA_MAGIC_BITBOX02_BTCONLY,
            "bitbox02",
            "btconly",
        ),
        devices.BITBOX02MULTI: (
            devices.BB02MULTI_BOOTLOADER,
            bl.SIGDATA_MAGIC_BITBOX02_MULTI,
            "bitbox02",
            "multi",
        ),
        devices.BITBOX02PLUS_BTC: (
            devices.BITBOX02PLUS_BTC_BOOTLOADER,
            bl.SIGDATA_MAGIC_BITBOX02PLUS_BTCONLY,
            "bitbox02nova",
            "btconly",
        ),
        devices.BITBOX02PLUS_MULTI: (
            devices.BITBOX02PLUS_MULTI_BOOTLOADER,
            bl.SIGDATA_MAGIC_BITBOX02PLUS_MULTI,
            "bitbox02nova",
            "multi",
        ),
    }
    if product not in editions:
        raise ValueError("Only BitBox02 and BitBox02 Nova Bitcoin-only and Multi editions are supported.")
    expected_boot, expected_magic, asset_product, edition = editions[product]
    current = _version(info)
    progress("Downloading official BitBox02 release metadata", None)
    releases = json.loads(fetch(RELEASES_URL, "api.github.com", proxy_info=proxy_info))
    target, url, digest = _select_release(releases, edition, asset_product)
    require_upgrade(current, target)
    progress("Downloading signed BitBox02 firmware", None)
    data = fetch(url, "github.com", redirect_hosts=ASSET_HOSTS, proxy_info=proxy_info)
    verify_sha256(data, digest)
    magic, sigdata, payload = bl.parse_signed_firmware(data)
    if magic != expected_magic:
        raise ValueError("BitBox02 firmware edition mismatch.")
    if not payload or len(payload) > bl.MAX_FIRMWARE_SIZE:
        raise ValueError("Invalid BitBox02 firmware payload size.")
    # Reject obviously empty signing material before erasing. Full signature
    # authentication is performed by the production bootloader, not this check.
    if not any(sigdata) or all(value == 255 for value in sigdata):
        raise ValueError("Invalid BitBox02 signing material.")

    def install(report: Progress) -> None:
        fresh = _normal_device()
        if any(fresh[key] != info[key] for key in ("path", "serial_number", "product_string")):
            raise RuntimeError("BitBox02 changed after preparation.")
        client = Bitbox02Client(path=info["path"].decode())
        try:
            client.set_noise_config(FirmwareNoiseConfig())
            report("Confirm BitBox02 pairing and reboot into bootloader on the device", None)
            bb = client.init(expect_initialized=None)
            if not bb.reboot():
                raise RuntimeError("BitBox02 reboot was not approved.")
        finally:
            client.close()

        def boot_probe():
            normal, candidates = _connected_devices()
            if normal or not candidates:
                return None
            return candidates[0]

        boot_info = poll(boot_probe, "BitBox02 bootloader", timeout=30, progress=report)
        if boot_info["product_string"] != expected_boot:
            raise ValueError("BitBox02 bootloader edition mismatch.")
        handle = hid.device()
        handle.open_path(boot_info["path"])
        transport = u2fhid.U2FHid(handle)
        try:
            boot = bl.Bootloader(transport, boot_info)
            if boot.expected_magic != expected_magic:
                raise ValueError("BitBox02 bootloader does not match firmware.")
            # Compare monotonic firmware and signing-key counters before erase.
            # Container layout is defined by the vendored BitBox bootloader API.
            signing_version = struct.unpack_from("<I", sigdata, 0)[0]
            firmware_version = struct.unpack_from("<I", sigdata, bl.SIGNING_PUBKEYS_DATA_LEN)[0]
            old_firmware, old_signing = boot.versions()
            if firmware_version < old_firmware or signing_version < old_signing:
                raise ValueError("BitBox02 firmware/signing-key counter downgrade rejected.")
            _check_intermediate_upgrades(old_firmware, firmware_version, str(boot.version))

            normal, bootloaders = _connected_devices()
            if normal or not bootloaders or bootloaders[0]["path"] != boot_info["path"]:
                raise RuntimeError("BitBox02 bootloader changed before firmware installation.")

            def uploaded(fraction: float) -> None:
                report("Uploading signed BitBox02 firmware", min(99, int(fraction * 100)))

            report("Uploading signed BitBox02 firmware", 0)
            boot.flash_signed_firmware(data, progress_callback=uploaded)
            report("Waiting for BitBox02 reboot", None)
            boot.reboot()  # closes transport on success
        except BaseException:
            transport.close()
            raise

        def normal_probe() -> tuple[str, str] | None:
            candidates, bootloaders = _connected_devices()
            if bootloaders or not candidates:
                return None
            result = candidates[0]
            reported = _version(result)
            return (result["product_string"], reported) if reported != current else None

        if poll(normal_probe, "BitBox02 installed firmware", progress=report) != (product, target):
            raise RuntimeError("BitBox02 reported an unexpected edition or firmware version.")

    return UpdatePlan(
        product,
        current,
        target,
        "Official release asset SHA-256; device-side signature verification",
        install,
    )
