"""Trezor: official signed stable images via trezorlib 0.20.x.

Enter bootloader mode using the manufacturer's instructions before preparing.
"""

import json
from contextlib import contextmanager

from trezorlib import firmware
from trezorlib.cli import TrezorConnection
from trezorlib.cli import firmware as cli
from trezorlib.transport import all_transports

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
    connection = TrezorConnection(path=path, script=False, app_name="bitcoin-usb")
    try:
        yield connection.get_client()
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
    release = max(candidates, key=lambda r: tuple(r["version"]))
    target = ".".join(map(str, release["version"]))
    version(target)
    if current != "not installed":
        require_upgrade(current, target)
    if tuple(release.get("min_bootloader_version", [])) > boot_version:
        raise RuntimeError("Intermediate bootloader update required; use Trezor Suite.")
    return release, target


def prepare(bitcoin_only: bool, progress: Progress) -> UpdatePlan:
    path = one(_paths(), "USB Trezor")
    with _client(path) as client:
        if not client.features.bootloader_mode:
            raise RuntimeError("Restart Trezor in bootloader mode first (see official instructions).")
        model, boot_version, current, unit_btc = snapshot = _snapshot(client)
        if unit_btc and not bitcoin_only:
            raise ValueError("This device requires Bitcoin-only firmware.")
        progress("Downloading official Trezor release metadata", None)
        releases = json.loads(download(f"https://{HOST}/firmware/{model.lower()}/releases.json", HOST))
        release, target = _select_release(releases, boot_version, current, bitcoin_only)
        url, fingerprint = cli.get_url_and_fingerprint_from_release(release, bitcoin_only)
        data = download(url, HOST)
        image = firmware.parse(data)
        image.verify()  # production keys only; never accept unsigned or developer images
        if not fingerprint or image.digest().hex() != fingerprint.lower():
            raise ValueError("Trezor firmware fingerprint mismatch.")
        if image.model() is None or image.model().name != model:
            raise ValueError("Firmware does not match the exact Trezor hardware model.")
        onev2 = cli._is_bootloader_onev2(client)
        cli.check_device_match(image, client.model, onev2)
        payload = cli.extract_embedded_fw(data, onev2)

    def install(report: Progress) -> None:
        if one(_paths(), "USB Trezor") != path:
            raise RuntimeError("Trezor changed after firmware preparation.")
        with _client(path) as client:
            if not client.features.bootloader_mode or _snapshot(client) != snapshot:
                raise RuntimeError("Trezor changed after firmware preparation.")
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
                    return client.model.internal_name, ".".join(map(str, client.version))
            except Exception:
                return None

        if poll(probe, "Trezor installed firmware") != (model, target):
            raise RuntimeError("Trezor reported an unexpected model or firmware version.")

    edition = "Bitcoin-only" if bitcoin_only else "Universal"
    return UpdatePlan(
        f"Trezor {model} ({edition})",
        current,
        target,
        "Production signatures and official firmware fingerprint",
        install,
    )
