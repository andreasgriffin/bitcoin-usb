"""BitBox02: local vendor-signed image, verified digest, USB bootloader.

The BitBox bootloader verifies manufacturer signatures on device. The host
checks the container, edition, and user-supplied authenticated SHA-256 before
allowing an erase. Nova radio firmware and recovery are not handled here.
"""

import struct
from pathlib import Path

import hid
from hwilib.devices.bitbox02 import Bitbox02Client
from hwilib.devices.bitbox02_lib.bitbox02 import bootloader as bl
from hwilib.devices.bitbox02_lib.communication import devices, u2fhid
from hwilib.devices.bitbox02_lib.communication.devices import DeviceInfo

from bitcoin_usb.device import DialogNoiseConfig

from .core import Progress, UpdatePlan, one, poll, read_image, require_upgrade


def _normal_device() -> DeviceInfo:
    if devices.get_any_bitbox02_bootloaders():
        raise RuntimeError("Disconnect all BitBox bootloader devices before starting an upgrade.")
    return one(devices.get_any_bitbox02s(), "normal-mode BitBox02")


def _version(info) -> str:
    return str(devices.parse_device_version(info["serial_number"]))


def prepare(path: Path, digest: str, target: str, progress: Progress) -> UpdatePlan:
    info = _normal_device()
    product = info["product_string"]
    editions = {
        devices.BITBOX02BTC: (devices.BB02BTC_BOOTLOADER, bl.SIGDATA_MAGIC_BITBOX02_BTCONLY),
        devices.BITBOX02MULTI: (devices.BB02MULTI_BOOTLOADER, bl.SIGDATA_MAGIC_BITBOX02_MULTI),
    }
    if product not in editions:
        raise ValueError(
            "Only original BitBox02 Bitcoin-only and Multi editions are supported in this patch."
        )
    expected_boot, expected_magic = editions[product]
    current = _version(info)
    require_upgrade(current, target)
    progress("Checking local BitBox02 signed firmware container", None)
    data = read_image(path, digest)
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
            client.set_noise_config(DialogNoiseConfig())
            report("Confirm BitBox02 pairing and reboot into bootloader on the device", None)
            bb = client.init(expect_initialized=None)
            if not bb.reboot():
                raise RuntimeError("BitBox02 reboot was not approved.")
        finally:
            client.close()

        def boot_probe():
            candidates = devices.get_any_bitbox02_bootloaders()
            normal = devices.get_any_bitbox02s()
            if len(candidates) > 1 or len(normal) > 1:
                raise RuntimeError("Multiple BitBox devices detected during reboot.")
            if normal or not candidates:
                return None
            return candidates[0]

        boot_info = poll(boot_probe, "BitBox02 bootloader", timeout=30)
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
            report("Uploading signed BitBox02 firmware", 0)
            boot.flash_signed_firmware(
                data,
                progress_callback=lambda n: report(
                    "Uploading signed BitBox02 firmware", min(99, int(n * 100))
                ),
            )
            report("Waiting for BitBox02 reboot", None)
            boot.reboot()  # closes transport on success
        except BaseException:
            transport.close()
            raise

        def normal_probe() -> tuple[str, str] | None:
            candidates = devices.get_any_bitbox02s()
            if len(candidates) > 1:
                raise RuntimeError("Multiple BitBox devices detected during verification.")
            if devices.get_any_bitbox02_bootloaders() or not candidates:
                return None
            result = candidates[0]
            reported = _version(result)
            return (result["product_string"], reported) if reported != current else None

        if poll(normal_probe, "BitBox02 installed firmware") != (product, target):
            raise RuntimeError("BitBox02 reported an unexpected edition or firmware version.")

    return UpdatePlan(
        product, current, target, "Supplied SHA-256; device-side signature verification", install
    )
