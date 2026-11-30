"""Trezor automatic upgrade flow without physical hardware."""

import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from typing_extensions import Any

from bitcoin_usb.firmware import trezor


@pytest.fixture
def upgrade(monkeypatch):
    path = "webusb:001:2"
    firmware_data = b"header-payload"
    model = SimpleNamespace(internal_name="T3W1")
    current = SimpleNamespace(
        model=model,
        version=(2, 8, 0),
        features=SimpleNamespace(bootloader_mode=False, device_id="test-device"),
        get_session=Mock(return_value=Mock()),
    )
    bootloader = SimpleNamespace(
        model=model,
        version=(2, 1, 0),
        features=SimpleNamespace(
            bootloader_mode=True,
            fw_major=2,
            fw_minor=8,
            fw_patch=0,
            firmware_present=True,
            unit_btconly=True,
        ),
        get_session=Mock(return_value=Mock()),
    )
    updated = SimpleNamespace(
        model=model,
        version=(2, 9, 0),
        features=current.features,
    )
    mode = {"value": trezor.USBID_TREZOR_CORE}
    active: list[SimpleNamespace] = []
    image = Mock()
    image.model.return_value = SimpleNamespace(name="T3W1")
    image.digest.return_value = bytes.fromhex("ab" * 32)
    metadata = json.dumps([{"version": [2, 9, 0], "url_bitcoinonly": "image"}]).encode()

    def download(url, _host):
        return metadata if url.endswith("releases.json") else firmware_data

    @contextmanager
    def connect(_path):
        assert _path == path
        if mode["value"] == trezor.USBID_TREZOR_CORE_BOOTLOADER:
            client = bootloader
        elif active and active[-1] is bootloader:
            client = updated
        else:
            client = current
        active.append(client)
        yield client

    def usb_mode(_path, usb_id):
        return path if usb_id == mode["value"] else None

    def reboot(*_args, **_kwargs):
        mode["value"] = trezor.USBID_TREZOR_CORE_BOOTLOADER

    def flash(*_args, **_kwargs):
        mode["value"] = trezor.USBID_TREZOR_CORE

    monkeypatch.setattr(trezor, "_paths", Mock(return_value=[path]))
    monkeypatch.setattr(trezor, "_usb_mode_path", usb_mode)
    monkeypatch.setattr(trezor, "_client", connect)
    monkeypatch.setattr(trezor, "download", download)
    monkeypatch.setattr(trezor.cli, "_should_use_bitcoin_only", Mock(return_value=True))
    monkeypatch.setattr(trezor.cli, "_is_strict_update", Mock(return_value=True))
    monkeypatch.setattr(trezor.cli, "_get_firmware_header_size", Mock(return_value=6))
    monkeypatch.setattr(
        trezor.cli, "get_url_and_fingerprint_from_release", Mock(return_value=("image", "ab" * 32))
    )
    monkeypatch.setattr(trezor.firmware, "parse", Mock(return_value=image))
    monkeypatch.setattr(trezor.cli, "_is_bootloader_onev2", Mock(return_value=False))
    monkeypatch.setattr(trezor.cli, "check_device_match", Mock())
    monkeypatch.setattr(trezor.cli, "extract_embedded_fw", Mock(return_value=firmware_data))
    monkeypatch.setattr(trezor.device, "reboot_to_bootloader", Mock(side_effect=reboot))
    monkeypatch.setattr(trezor.firmware, "update", Mock(side_effect=flash))
    return SimpleNamespace(path=path, current=current, bootloader=bootloader, updated=updated, active=active)


def test_automatic_upgrade_requests_reboot_only_after_confirmation(upgrade):
    plan = trezor.prepare(upgrade.path, Mock())
    assert (plan.current, plan.target) == ("2.8.0", "2.9.0")
    trezor.device.reboot_to_bootloader.assert_not_called()
    trezor.firmware.update.assert_not_called()

    plan.install(Mock())

    trezor.device.reboot_to_bootloader.assert_called_once_with(
        upgrade.current.get_session.return_value,
        boot_command=trezor.messages.BootCommand.INSTALL_UPGRADE,
        firmware_header=b"header",
    )
    trezor.firmware.update.assert_called_once()
    assert upgrade.active == [upgrade.current, upgrade.current, upgrade.bootloader, upgrade.updated]


def test_non_strict_update_rejected_before_confirmation(upgrade):
    trezor.cli._is_strict_update.return_value = False
    with pytest.raises(RuntimeError, match="Automatic firmware upgrade is unavailable"):
        trezor.prepare(upgrade.path, Mock())
    trezor.device.reboot_to_bootloader.assert_not_called()
    trezor.firmware.update.assert_not_called()


def test_missing_automatic_bootloader_does_not_flash(upgrade, monkeypatch):
    plan = trezor.prepare(upgrade.path, Mock())

    def failed_poll(_probe, _description, timeout):
        raise RuntimeError("timeout")

    monkeypatch.setattr(trezor, "poll", failed_poll)
    with pytest.raises(RuntimeError, match="Automatic Trezor bootloader entry was not confirmed"):
        plan.install(Mock())
    trezor.firmware.update.assert_not_called()


def test_usb_mode_detection_does_not_open_device(monkeypatch):
    path = "webusb:001:2"
    transport = Mock()
    transport.get_path.return_value = path
    transport.device.getVendorID.return_value = trezor.USBID_TREZOR_CORE[0]
    transport.device.getProductID.return_value = trezor.USBID_TREZOR_CORE[1]
    monkeypatch.setattr(trezor, "_paths", Mock(return_value=[path]))
    monkeypatch.setattr(trezor.WebUsbTransport, "enumerate", Mock(return_value=[transport]))
    connect = Mock()
    monkeypatch.setattr(trezor, "_client", connect)

    assert trezor._usb_mode_path(path, trezor.USBID_TREZOR_CORE_BOOTLOADER) is None
    assert trezor._usb_mode_path(path, trezor.USBID_TREZOR_CORE) == path
    connect.assert_not_called()
    transport.open.assert_not_called()
