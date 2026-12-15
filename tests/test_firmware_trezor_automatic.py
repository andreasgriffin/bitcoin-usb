"""Trezor automatic upgrade flow without physical hardware."""

import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from typing_extensions import Any

from bitcoin_usb.firmware import core, trezor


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
    image = Mock(spec=trezor.firmware.VendorFirmware)
    image.firmware = SimpleNamespace(header=SimpleNamespace(version=(2, 9, 0, 0)))
    image.model.return_value = SimpleNamespace(name="T3W1")
    image.digest.return_value = bytes.fromhex("ab" * 32)
    metadata = json.dumps([{"version": [2, 9, 0], "url_bitcoinonly": "image"}]).encode()

    def download(url, _host, proxy_info=None):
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
        trezor.ensure_single_firmware_device(trezor._paths(), "Trezor")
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
    with patch.object(trezor, "ensure_single_firmware_device", wraps=core.ensure_single_firmware_device):
        yield SimpleNamespace(
            path=path, current=current, bootloader=bootloader, updated=updated, active=active, image=image
        )


def test_automatic_upgrade_requests_reboot_only_after_confirmation(upgrade):
    plan = trezor.prepare(upgrade.path, Mock())
    assert (plan.current, plan.target) == ("2.8.0", "2.9.0")
    trezor.device.reboot_to_bootloader.assert_not_called()
    trezor.firmware.update.assert_not_called()

    report = Mock()
    with patch.object(trezor, "poll", wraps=core.poll) as poll:
        plan.install(report)
    assert len(poll.call_args_list) == 3
    assert all(call.kwargs["progress"] is report for call in poll.call_args_list)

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


def test_image_version_mismatch_rejected_before_confirmation(upgrade):
    upgrade.image.firmware.header.version = (2, 8, 1, 0)
    with pytest.raises(ValueError, match="image version does not match"):
        trezor.prepare(upgrade.path, Mock())
    upgrade.image.verify.assert_called_once()
    trezor.device.reboot_to_bootloader.assert_not_called()
    trezor.firmware.update.assert_not_called()


def test_missing_automatic_bootloader_does_not_flash(upgrade, monkeypatch):
    plan = trezor.prepare(upgrade.path, Mock())

    def failed_poll(_probe, _description, timeout, progress=None):
        raise RuntimeError("timeout")

    monkeypatch.setattr(trezor, "poll", failed_poll)
    with pytest.raises(RuntimeError, match="Automatic Trezor bootloader entry was not confirmed"):
        plan.install(Mock())
    trezor.firmware.update.assert_not_called()


def test_multiple_devices_error_during_bootloader_wait_is_preserved(upgrade):
    plan = trezor.prepare(upgrade.path, Mock())
    with (
        patch.object(
            trezor,
            "ensure_single_firmware_device",
            side_effect=[None, trezor.MultipleFirmwareDevices("Connect only one")],
        ),
        pytest.raises(trezor.MultipleFirmwareDevices, match="Connect only one"),
    ):
        plan.install(Mock())
    trezor.firmware.update.assert_not_called()


def test_multiple_trezors_before_upload_are_rejected(upgrade):
    plan = trezor.prepare(upgrade.path, Mock())

    def check_devices(find_devices: Any, vendor: str) -> Any:
        if upgrade.bootloader.get_session.call_count:
            raise trezor.MultipleFirmwareDevices("Connect only one")
        return find_devices

    with (
        patch.object(trezor, "ensure_single_firmware_device", side_effect=check_devices),
        pytest.raises(trezor.MultipleFirmwareDevices, match="Connect only one"),
    ):
        plan.install(Mock())
    trezor.firmware.update.assert_not_called()


def test_multiple_trezors_during_verification_are_reported(upgrade):
    plan = trezor.prepare(upgrade.path, Mock())

    def check_devices(find_devices: Any, vendor: str) -> Any:
        if trezor.firmware.update.called:
            raise trezor.MultipleFirmwareDevices("Connect only one")
        return find_devices

    with (
        patch.object(trezor, "ensure_single_firmware_device", side_effect=check_devices),
        pytest.raises(trezor.MultipleFirmwareDevices, match="Connect only one"),
    ):
        plan.install(Mock())
    trezor.firmware.update.assert_called_once()


@pytest.mark.parametrize("final_paths", ["selected", "none", "different", "multiple"])
def test_final_preupload_enumeration_requires_selected_trezor(upgrade, final_paths: str) -> None:
    plan = trezor.prepare(upgrade.path, Mock())
    paths_by_case = {
        "selected": [upgrade.path],
        "none": [],
        "different": ["webusb:other"],
        "multiple": [upgrade.path, "webusb:other"],
    }

    def paths() -> list[str]:
        if upgrade.bootloader.get_session.call_count and not trezor.firmware.update.called:
            return paths_by_case[final_paths]
        return [upgrade.path]

    with patch.object(trezor, "_paths", side_effect=paths):
        if final_paths == "selected":
            plan.install(Mock())
        else:
            message = (
                "Connect only one" if final_paths == "multiple" else "connection changed before firmware"
            )
            with pytest.raises(RuntimeError, match=message):
                plan.install(Mock())

    assert trezor.firmware.update.call_count == (1 if final_paths == "selected" else 0)


@pytest.mark.parametrize("phase", ["bootloader", "verification"])
def test_single_device_check_retries_transient_errors_during_restart(upgrade, phase: str) -> None:
    failed = False

    def paths() -> list[str]:
        nonlocal failed
        restarting = trezor.device.reboot_to_bootloader.called and not trezor.firmware.update.called
        verifying = trezor.firmware.update.called
        if not failed and ((phase == "bootloader" and restarting) or (phase == "verification" and verifying)):
            failed = True
            raise trezor.USBErrorIO()
        return [upgrade.path]

    with (
        patch.object(trezor, "_paths", side_effect=paths),
        patch.object(trezor, "ensure_single_firmware_device", wraps=core.ensure_single_firmware_device),
    ):
        plan = trezor.prepare(upgrade.path, Mock())
        plan.install(Mock())

    assert failed
    trezor.firmware.update.assert_called_once()
    assert upgrade.active[-1] is upgrade.updated


def test_usb_mode_detection_does_not_open_device() -> None:
    path = "webusb:001:2"
    transport = Mock()
    transport.get_path.return_value = path
    transport.device.getVendorID.return_value = trezor.USBID_TREZOR_CORE[0]
    transport.device.getProductID.return_value = trezor.USBID_TREZOR_CORE[1]
    paths = Mock(return_value=[path])
    connect = Mock()
    with (
        patch.object(trezor, "_paths", paths),
        patch.object(trezor.WebUsbTransport, "enumerate", return_value=[transport]),
        patch.object(trezor, "_client", connect),
    ):
        assert trezor._usb_mode_path(path, trezor.USBID_TREZOR_CORE_BOOTLOADER) is None
        assert trezor._usb_mode_path(path, trezor.USBID_TREZOR_CORE) == path
    assert paths.call_count == 2
    connect.assert_not_called()
    transport.open.assert_not_called()


@pytest.mark.parametrize("error", [trezor.USBErrorIO, trezor.USBErrorNoDevice, trezor.TransportException])
def test_upload_disconnect_is_verified_after_reboot(upgrade, error):
    plan = trezor.prepare(upgrade.path, Mock())
    flash = trezor.firmware.update.side_effect

    def flash_and_disconnect(*args, **kwargs):
        flash(*args, **kwargs)
        raise error()

    trezor.firmware.update.side_effect = flash_and_disconnect
    plan.install(Mock())

    trezor.firmware.update.assert_called_once()
    assert upgrade.active[-1] is upgrade.updated


def test_reconnect_retries_transient_usb_error(upgrade, monkeypatch):
    plan = trezor.prepare(upgrade.path, Mock())
    connect = trezor._client
    attempts = 0

    @contextmanager
    def reconnect(path):
        nonlocal attempts
        if upgrade.active[-1] is upgrade.bootloader:
            attempts += 1
            if attempts == 1:
                raise trezor.USBErrorIO()
        with connect(path) as client:
            yield client

    monkeypatch.setattr(trezor, "_client", reconnect)
    plan.install(Mock())

    assert attempts == 2
    assert upgrade.active[-1] is upgrade.updated
    trezor.firmware.update.assert_called_once()


@pytest.mark.parametrize("wrong_identity", [False, True])
def test_upload_disconnect_does_not_hide_failed_verification(upgrade, wrong_identity):
    plan = trezor.prepare(upgrade.path, Mock())
    flash = trezor.firmware.update.side_effect
    if wrong_identity:
        upgrade.updated.features = SimpleNamespace(bootloader_mode=False, device_id="other-device")
        expected_error = "identity changed"
    else:
        upgrade.updated.version = upgrade.current.version
        expected_error = "unexpected model or firmware version"

    def flash_and_disconnect(*args, **kwargs):
        flash(*args, **kwargs)
        raise trezor.USBErrorIO()

    trezor.firmware.update.side_effect = flash_and_disconnect
    with pytest.raises(RuntimeError, match=expected_error):
        plan.install(Mock())
    trezor.firmware.update.assert_called_once()


def test_non_transport_failure_is_not_ignored(upgrade):
    plan = trezor.prepare(upgrade.path, Mock())
    trezor.firmware.update.side_effect = ValueError("rejected firmware")
    with pytest.raises(ValueError, match="rejected firmware"):
        plan.install(Mock())
    trezor.firmware.update.assert_called_once()


def test_persistent_usb_error_before_upload_does_not_flash(upgrade, monkeypatch):
    plan = trezor.prepare(upgrade.path, Mock())
    upgrade.bootloader.get_session.side_effect = trezor.USBErrorIO()

    def immediate_poll(probe, description, timeout, progress=None):
        for _ in range(2):
            result = probe()
            if result is not None:
                return result
        raise RuntimeError(f"Could not confirm {description}")

    monkeypatch.setattr(trezor, "poll", immediate_poll)
    with pytest.raises(RuntimeError, match="bootloader ready for upload"):
        plan.install(Mock())
    trezor.firmware.update.assert_not_called()


@pytest.mark.parametrize("error", [trezor.USBErrorIO, trezor.USBErrorNoDevice, trezor.TransportException])
def test_reboot_disconnect_continues_to_upload(upgrade, error):
    plan = trezor.prepare(upgrade.path, Mock())
    reboot = trezor.device.reboot_to_bootloader.side_effect

    def reboot_and_disconnect(*args, **kwargs):
        reboot(*args, **kwargs)
        raise error()

    trezor.device.reboot_to_bootloader.side_effect = reboot_and_disconnect
    plan.install(Mock())
    trezor.device.reboot_to_bootloader.assert_called_once()
    trezor.firmware.update.assert_called_once()
    assert upgrade.active[-1] is upgrade.updated


def test_reboot_error_without_bootloader_never_flashes(upgrade, monkeypatch):
    plan = trezor.prepare(upgrade.path, Mock())
    trezor.device.reboot_to_bootloader.side_effect = trezor.USBErrorIO()

    def immediate_poll(probe, description, timeout, progress=None):
        assert probe() is None
        raise RuntimeError("timeout")

    monkeypatch.setattr(trezor, "poll", immediate_poll)
    with pytest.raises(RuntimeError, match="bootloader entry was not confirmed"):
        plan.install(Mock())
    trezor.device.reboot_to_bootloader.assert_called_once()
    trezor.firmware.update.assert_not_called()


def test_bootloader_enumeration_retries_transient_error(upgrade, monkeypatch):
    plan = trezor.prepare(upgrade.path, Mock())
    usb_mode = trezor._usb_mode_path
    attempts = 0

    def enumerate_usb(path, usb_id):
        nonlocal attempts
        if usb_id == trezor.USBID_TREZOR_CORE_BOOTLOADER:
            attempts += 1
            if attempts == 1:
                raise trezor.USBErrorIO()
        return usb_mode(path, usb_id)

    monkeypatch.setattr(trezor, "_usb_mode_path", enumerate_usb)
    plan.install(Mock())
    assert attempts >= 2
    trezor.firmware.update.assert_called_once()


def test_bootloader_session_retries_transient_error(upgrade):
    plan = trezor.prepare(upgrade.path, Mock())
    session = upgrade.bootloader.get_session.return_value
    upgrade.bootloader.get_session.side_effect = [trezor.USBErrorIO(), session]
    plan.install(Mock())
    assert upgrade.bootloader.get_session.call_count == 2
    trezor.firmware.update.assert_called_once()


def test_reboot_session_error_before_command_is_not_ignored(upgrade):
    plan = trezor.prepare(upgrade.path, Mock())
    upgrade.current.get_session.side_effect = trezor.USBErrorIO()
    with pytest.raises(trezor.USBErrorIO):
        plan.install(Mock())
    trezor.device.reboot_to_bootloader.assert_not_called()
    trezor.firmware.update.assert_not_called()


def test_non_transport_reboot_failure_is_not_ignored(upgrade):
    plan = trezor.prepare(upgrade.path, Mock())
    trezor.device.reboot_to_bootloader.side_effect = ValueError("reboot rejected")
    with pytest.raises(ValueError, match="reboot rejected"):
        plan.install(Mock())
    trezor.firmware.update.assert_not_called()
