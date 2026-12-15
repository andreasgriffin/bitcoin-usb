"""Trezor: official signed stable images via trezorlib 0.20.x.

Use the official automatic upgrade command; never request manual bootloader entry.
"""

import json
import logging
from contextlib import contextmanager

from bitcoin_safe_lib.proxy_info import ProxyInfo
from trezorlib import device, firmware, messages
from trezorlib.cli import firmware as cli
from trezorlib.models import USBID_TREZOR_CORE, USBID_TREZOR_CORE_BOOTLOADER
from trezorlib.transport import TransportException, all_transports
from trezorlib.transport.webusb import WebUsbTransport
from usb1 import USBErrorIO, USBErrorNoDevice, USBErrorPipe, USBErrorTimeout

from bitcoin_usb.trezor_thp import TrezorThpClient

from .core import (
    Downloader,
    MultipleFirmwareDevices,
    Progress,
    UpdatePlan,
    download,
    ensure_single_firmware_device,
    poll,
    require_upgrade,
    version,
)

logger = logging.getLogger(__name__)

HOST = "data.trezor.io"
RESTART_ERRORS = (TransportException, USBErrorIO, USBErrorNoDevice, USBErrorPipe, USBErrorTimeout)


def _paths():
    return [
        transport.get_path()
        for cls in all_transports()
        if cls.PATH_PREFIX in {"hid", "webusb"}
        for transport in cls.enumerate()
    ]


@contextmanager
def _client(path):
    connection = TrezorThpClient(path=path, prefix_search=False)
    try:
        # Share Qt pairing/PIN callbacks and cached THP credentials with signing.
        connection.refresh_features()
        yield connection.client
    finally:
        connection.close()


def _snapshot(client):
    f = client.features
    installed = (f.fw_major, f.fw_minor, f.fw_patch)
    if f.firmware_present is False:
        current = "not installed"
    elif None in installed:
        raise RuntimeError("Bootloader does not report installed firmware version; use Trezor Suite.")
    else:
        current = ".".join(map(str, installed))
    return client.model.internal_name, tuple(client.version), current, bool(f.unit_btconly)


def _select_release(releases, boot_version, current, bitcoin_only):
    key = "url_bitcoinonly" if bitcoin_only else "url"
    candidates = [r for r in releases if key in r and len(r.get("version", [])) == 3]
    if not candidates:
        raise RuntimeError("No compatible official firmware release found.")

    def release_version(entry):
        return tuple(entry["version"])

    release = max(candidates, key=release_version)
    target = ".".join(map(str, release["version"]))
    version(target)
    if current != "not installed":
        require_upgrade(current, target)
    if boot_version is not None and tuple(release.get("min_bootloader_version", [])) > boot_version:
        raise RuntimeError("Intermediate bootloader update required; use Trezor Suite.")
    return release, target


def _running_version(client) -> str:
    return ".".join(map(str, client.version))


def _installed(client) -> tuple[str, str, bool]:
    if client.features.bootloader_mode:
        raise RuntimeError("Connect Trezor in normal mode to detect its installed firmware edition.")
    current = _running_version(client)
    return client.model.internal_name, current, cli._should_use_bitcoin_only(client.features)


def _automatic_upgrade_header(client, data: bytes) -> bytes:
    """Only allow the vendor's same-vendor, production-signed upgrade flow."""
    if not cli._is_strict_update(client, data):
        raise RuntimeError("Automatic firmware upgrade is unavailable for this Trezor. Use Trezor Suite.")
    size = cli._get_firmware_header_size(data)
    if not 0 < size < len(data):
        raise ValueError("Invalid Trezor firmware header size.")
    return data[:size]


def _usb_mode_path(path: str, usb_id: tuple[int, int]) -> str | None:
    """Observe USB descriptors without starting a THP session or pairing."""
    paths = ensure_single_firmware_device(_paths(), "Trezor")
    if not paths:
        return None
    if paths != [path]:
        raise RuntimeError("Trezor USB connection changed during firmware update.")
    for transport in WebUsbTransport.enumerate():
        usb_device = transport.device
        if transport.get_path() == path and (usb_device.getVendorID(), usb_device.getProductID()) == usb_id:
            return path
    return None


def prepare(
    path: str, progress: Progress, proxy_info: ProxyInfo | None = None, downloader: Downloader | None = None
) -> UpdatePlan:
    fetch = downloader or download
    if _usb_mode_path(path, USBID_TREZOR_CORE) is None:
        raise RuntimeError("Automatic firmware upgrade is unavailable for this Trezor. Use Trezor Suite.")
    with _client(path) as client:
        model, current, bitcoin_only = _installed(client)
        device_id = client.features.device_id
        if not device_id:
            raise RuntimeError("Cannot identify the Trezor for an automatic firmware upgrade.")
        progress("Downloading official Trezor release metadata", None)
        releases = json.loads(
            fetch(f"https://{HOST}/firmware/{model.lower()}/releases.json", HOST, proxy_info=proxy_info)
        )
        release, target = _select_release(releases, None, current, bitcoin_only)
        if tuple(release.get("min_firmware_version", [])) > version(current):
            raise RuntimeError("Intermediate firmware update required; use Trezor Suite.")
        url, fingerprint = cli.get_url_and_fingerprint_from_release(release, bitcoin_only)
        progress("Downloading signed Trezor firmware", None)
        data = fetch(url, HOST, proxy_info=proxy_info)
        image = firmware.parse(data)
        image.verify()  # production keys only; never accept unsigned or developer images
        if not fingerprint or image.digest().hex() != fingerprint.lower():
            raise ValueError("Trezor firmware fingerprint mismatch.")
        if image.model() is None or image.model().name != model:
            raise ValueError("Firmware does not match the exact Trezor hardware model.")
        if not isinstance(image, firmware.VendorFirmware):
            raise ValueError("Cannot verify the version of this Trezor firmware image.")
        if tuple(image.firmware.header.version[:3]) != version(target):
            raise ValueError("Trezor firmware image version does not match the advertised release.")
        header = _automatic_upgrade_header(client, data)

    def install(report: Progress) -> None:
        if _usb_mode_path(path, USBID_TREZOR_CORE) is None:
            raise RuntimeError("Trezor changed after firmware preparation.")
        reboot_requested = False
        try:
            with _client(path) as client:
                if (
                    _installed(client) != (model, current, bitcoin_only)
                    or client.features.device_id != device_id
                ):
                    raise RuntimeError("Trezor changed after firmware preparation.")
                if _automatic_upgrade_header(client, data) != header:
                    raise RuntimeError("Trezor automatic upgrade eligibility changed.")
                report("Approve the firmware upgrade on your Trezor", None)
                session = client.get_session(passphrase=None)
                reboot_requested = True
                device.reboot_to_bootloader(
                    session,
                    boot_command=messages.BootCommand.INSTALL_UPGRADE,
                    firmware_header=header,
                )
        except RESTART_ERRORS as exc:
            if not reboot_requested:
                raise
            # Firmware may reboot before acknowledging RebootToBootloader.
            # Continue only if the selected USB port actually enters bootloader mode.
            logger.warning("Trezor USB connection lost during bootloader reboot: %s", exc)

        report("Waiting for Trezor to restart automatically", None)

        def boot_probe() -> str | None:
            try:
                return _usb_mode_path(path, USBID_TREZOR_CORE_BOOTLOADER)
            except RESTART_ERRORS as exc:
                logger.debug("Trezor USB enumeration not ready during reboot: %s", exc)
                return None

        try:
            poll(boot_probe, "automatic Trezor bootloader entry", timeout=60, progress=report)
        except MultipleFirmwareDevices:
            raise
        except RuntimeError as exc:
            raise RuntimeError(
                "Automatic Trezor bootloader entry was not confirmed. Use Trezor Suite to check the device."
            ) from exc

        def flash_when_ready() -> bool | None:
            flash_started = False
            try:
                if boot_probe() is None:
                    return None
                with _client(path) as client:
                    if not client.features.bootloader_mode:
                        raise RuntimeError("Automatic Trezor bootloader entry failed. Use Trezor Suite.")
                    boot_model, boot_version, boot_current, unit_btc = _snapshot(client)
                    if boot_model != model or boot_current != current or (unit_btc and not bitcoin_only):
                        raise RuntimeError(
                            "Trezor model, edition or installed version changed after preparation."
                        )
                    if tuple(release.get("min_bootloader_version", [])) > boot_version:
                        raise RuntimeError("Intermediate bootloader update required; use Trezor Suite.")
                    onev2 = cli._is_bootloader_onev2(client)
                    cli.check_device_match(image, client.model, onev2)
                    payload = cli.extract_embedded_fw(data, onev2)
                    sent = 0

                    def uploaded(count: int) -> None:
                        nonlocal sent
                        sent += count
                        report("Uploading signed Trezor firmware", min(99, sent * 100 // len(payload)))

                    report("Installing signed Trezor firmware", None)
                    session = client.get_session(passphrase=None)
                    if ensure_single_firmware_device(_paths(), "Trezor") != [path]:
                        raise RuntimeError("Trezor USB connection changed before firmware installation.")
                    flash_started = True
                    firmware.update(session, payload, uploaded)
            except RESTART_ERRORS as exc:
                if not flash_started:
                    logger.debug("Trezor bootloader not ready for upload: %s", exc)
                    return None
                # The device can reboot before the final upload reply reaches us.
                # Do not retry the upload or assume success: verify the running firmware.
                logger.warning("Trezor USB connection lost during firmware upload: %s", exc)
            return True

        # Retry connection/session setup only; once flashing starts, always
        # proceed to version verification rather than retrying the upload.
        poll(flash_when_ready, "Trezor bootloader ready for upload", timeout=30, progress=report)
        report("Waiting for Trezor to restart and verify its firmware", None)

        def normal_probe():
            try:
                if _usb_mode_path(path, USBID_TREZOR_CORE) is None:
                    return None
                # USB enumeration can finish before the device accepts requests.
                with _client(path) as client:
                    return client.features.device_id, _installed(client)
            except RESTART_ERRORS as exc:
                logger.debug("Trezor not ready after restart: %s", exc)
                return None

        try:
            verified_id, installed = poll(
                normal_probe, "automatic Trezor restart", timeout=90, progress=report
            )
        except MultipleFirmwareDevices:
            raise
        except RuntimeError as exc:
            raise RuntimeError(
                "Trezor restart was not confirmed. Check the device with Trezor Suite."
            ) from exc
        if verified_id != device_id:
            raise RuntimeError("Trezor identity changed after update.")
        if installed != (model, target, bitcoin_only):
            raise RuntimeError("Trezor reported an unexpected model or firmware version.")

    edition = "Bitcoin-only" if bitcoin_only else "Universal"
    return UpdatePlan(
        f"Trezor {model} ({edition})",
        current,
        target,
        "Production signatures and official firmware fingerprint",
        install,
    )
