"""Trezor: official signed stable images via trezorlib 0.20.x.

Detect the installed firmware in normal mode; enter bootloader after confirmation.
"""

import json
from contextlib import contextmanager

from trezorlib import firmware
from trezorlib.cli import firmware as cli
from trezorlib.transport import all_transports

from bitcoin_usb.trezor_thp import TrezorThpClient

from .core import Progress, UpdatePlan, download, one, poll, require_upgrade, version

HOST = "data.trezor.io"


def _paths():
    return [
        transport.get_path()
        for cls in all_transports()
        if cls.PATH_PREFIX in {"hid", "webusb"}
        for transport in cls.enumerate()
    ]


@contextmanager
def _client(path):
    connection = TrezorThpClient(path=path)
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


def _installed(client) -> tuple[str, str, bool]:
    if client.features.bootloader_mode:
        raise RuntimeError("Connect Trezor in normal mode to detect its installed firmware edition.")
    current = ".".join(map(str, client.version))
    return client.model.internal_name, current, cli._should_use_bitcoin_only(client.features)


def prepare(path: str, progress: Progress) -> UpdatePlan:
    if one(_paths(), "USB Trezor") != path:
        raise RuntimeError("Selected Trezor USB path is no longer available.")
    with _client(path) as client:
        model, current, bitcoin_only = _installed(client)
        device_id = client.features.device_id
    progress("Downloading official Trezor release metadata", None)
    releases = json.loads(download(f"https://{HOST}/firmware/{model.lower()}/releases.json", HOST))
    release, target = _select_release(releases, None, current, bitcoin_only)
    if tuple(release.get("min_firmware_version", [])) > version(current):
        raise RuntimeError("Intermediate firmware update required; use Trezor Suite.")
    url, fingerprint = cli.get_url_and_fingerprint_from_release(release, bitcoin_only)
    data = download(url, HOST)
    image = firmware.parse(data)
    image.verify()  # production keys only; never accept unsigned or developer images
    if not fingerprint or image.digest().hex() != fingerprint.lower():
        raise ValueError("Trezor firmware fingerprint mismatch.")
    if image.model() is None or image.model().name != model:
        raise ValueError("Firmware does not match the exact Trezor hardware model.")

    def install(report: Progress) -> None:
        if one(_paths(), "USB Trezor") != path:
            raise RuntimeError("Trezor changed after firmware preparation.")
        with _client(path) as client:
            if _installed(client) != (model, current, bitcoin_only) or client.features.device_id != device_id:
                raise RuntimeError("Trezor changed after firmware preparation.")

        report(
            "Reconnect the same Trezor in bootloader mode (see Trezor instructions). Do not swap devices.",
            None,
        )

        def boot_probe():
            paths = _paths()
            if len(paths) > 1:
                raise RuntimeError("Multiple Trezors connected during bootloader entry.")
            if not paths:
                return None
            try:
                with _client(paths[0]) as client:
                    if client.features.bootloader_mode:
                        return paths[0]
            except Exception:
                return None
            return None

        boot_path = poll(boot_probe, "Trezor bootloader", timeout=120)
        if one(_paths(), "USB Trezor") != boot_path:
            raise RuntimeError("Trezor changed during bootloader entry.")
        with _client(boot_path) as client:
            if not client.features.bootloader_mode:
                raise RuntimeError("Trezor is no longer in bootloader mode.")
            boot_model, boot_version, boot_current, unit_btc = _snapshot(client)
            if boot_model != model or boot_current != current or (unit_btc and not bitcoin_only):
                raise RuntimeError("Trezor model, edition or installed version changed after preparation.")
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

            report("Confirm the firmware installation on Trezor", None)
            firmware.update(client.get_session(passphrase=None), payload, uploaded)
        report("Reconnect Trezor in normal mode to verify the installed firmware", None)

        def probe():
            paths = _paths()
            if len(paths) > 1:
                raise RuntimeError("Multiple Trezors connected during verification.")
            if not paths:
                return None
            try:
                with _client(paths[0]) as client:
                    if client.features.bootloader_mode:
                        return None
                    if client.features.device_id != device_id:
                        raise RuntimeError("Trezor identity changed after update.")
                    return _installed(client)
            except Exception:
                return None

        if poll(probe, "Trezor installed firmware") != (model, target, bitcoin_only):
            raise RuntimeError("Trezor reported an unexpected model or firmware version.")

    edition = "Bitcoin-only" if bitcoin_only else "Universal"
    return UpdatePlan(
        f"Trezor {model} ({edition})",
        current,
        target,
        "Production signatures and official firmware fingerprint",
        install,
    )
