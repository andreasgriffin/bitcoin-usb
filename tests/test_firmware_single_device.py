"""One-device checks for the firmware update flow."""

from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest
from PyQt6.QtWidgets import QMessageBox

from bitcoin_usb.firmware import bitbox02, core, dialog, jade, trezor
from bitcoin_usb.usb_gui import USBGui


def progress(message: str, percent: int | None) -> None:
    pass


@pytest.mark.parametrize(
    "selected_device",
    [
        {"type": "ledger", "path": "usb:ledger"},
        {"type": "jade", "path": "ble:jade", "transport": "bluetooth"},
        {"type": "bitbox02", "path": dialog.BITBOX02_SIMULATOR_PATH, "model": "bitbox02_btconly"},
        {"type": "jade", "path": dialog.JADE_SIMULATOR_PATH, "model": "jade"},
        {"type": "trezor", "path": "udp:127.0.0.1", "model": "trezor_t_simulator"},
        {"type": "trezor", "path": "udp:127.0.0.1", "model": "Trezor Safe 7"},
        {"type": "trezor", "path": "hid:trezor", "model": "trezor_1"},
    ],
)
def test_firmware_selection_rejects_unsupported_devices_before_preparation(
    selected_device: dict[str, Any],
) -> None:
    gui = USBGui(network=object(), loop_in_thread=object())
    completed = Mock()
    gui.signal_end_hwi_blocker.connect(completed)
    with (
        patch.object(gui, "get_device", return_value=selected_device) as picker,
        patch.object(QMessageBox, "information") as message,
        patch.object(dialog, "_run") as prepare,
    ):
        assert gui.update_firmware() is False
    picker.assert_called_once_with(firmware_only=True)
    message.assert_called_once()
    text = message.call_args.args[2]
    assert all(name in text for name in ("Trezor", "Jade", "BitBox02", "USB"))
    prepare.assert_not_called()
    completed.assert_called_once_with()


@pytest.mark.parametrize(
    "selected_device",
    [
        {"type": "jade", "path": "/dev/jade"},
        {"type": "bitbox02", "path": "usb:nova", "model": "bitbox02_nova_btconly"},
        {"type": "bitbox02", "path": "usb:nova", "model": "bitbox02_nova_multi"},
    ],
)
def test_firmware_selection_passes_supported_device_to_update_dialog(selected_device: dict[str, Any]) -> None:
    gui = USBGui(network=object(), loop_in_thread=object())
    with (
        patch.object(gui, "get_device", return_value=selected_device) as picker,
        patch("bitcoin_usb.usb_gui.show_firmware_dialog", return_value=True) as update,
    ):
        assert gui.update_firmware() is True
    picker.assert_called_once_with(firmware_only=True)
    assert update.call_args.args[2] == selected_device


@pytest.mark.parametrize("model", ["bitbox02_nova_btconly", "bitbox02_nova_multi"])
def test_nova_reaches_firmware_confirmation(model: str) -> None:
    plan = core.UpdatePlan("BitBox02 Nova", "9.28.0", "9.29.0", "verified", lambda report: None)
    with (
        patch.object(dialog, "_run", return_value=plan) as prepare,
        patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.No) as confirmation,
        patch.object(QMessageBox, "information") as unsupported,
    ):
        assert not dialog.show_firmware_dialog(
            None, None, {"type": "bitbox02", "model": model, "path": "usb:nova"}, run_in_worker=True
        )
    prepare.assert_called_once()
    confirmation.assert_called_once()
    unsupported.assert_not_called()


@pytest.mark.parametrize(
    "vendor,count", [("Jade", 0), ("Jade", 1), ("Jade", 2), ("Trezor", 0), ("Trezor", 1), ("Trezor", 2)]
)
def test_single_device_check_only_counts_the_selected_vendor(vendor: str, count: int) -> None:
    devices = ["path"] * count
    with (
        patch.object(bitbox02, "_connected_devices", side_effect=AssertionError("unexpected BitBox scan")),
        patch.object(jade, "_ports", side_effect=AssertionError("unexpected Jade scan")),
        patch.object(trezor, "_paths", side_effect=AssertionError("unexpected Trezor scan")),
    ):
        if count > 1:
            with pytest.raises(core.MultipleFirmwareDevices, match="Connect only one"):
                core.ensure_single_firmware_device(devices, vendor)
        else:
            assert core.ensure_single_firmware_device(devices, vendor) is devices


@pytest.mark.parametrize("adapter", [jade, trezor])
def test_each_updater_checks_before_preparation(adapter: Any) -> None:
    with (
        patch.object(adapter, "_ports" if adapter is jade else "_paths", return_value=["path"]),
        patch.object(
            adapter,
            "ensure_single_firmware_device",
            side_effect=core.MultipleFirmwareDevices("Connect only one"),
        ),
        pytest.raises(core.MultipleFirmwareDevices, match="Connect only one"),
    ):
        adapter.prepare("path", progress)


def test_multiple_jades_before_upload_are_rejected() -> None:
    connection = Mock()
    connection.get_version_info.return_value = {
        "JADE_FEATURES": "SB",
        "BOARD_TYPE": "JADE",
        "JADE_CONFIG": "BLE",
        "JADE_VERSION": "1.0.0",
        "EFUSEMAC": "246F288F6364",
        "JADE_OTA_MAX_CHUNK": 4096,
        "JADE_STATE": "READY",
    }
    context = MagicMock()
    context.__enter__.return_value = connection
    release = {
        "version": "1.0.1",
        "filename": "fw.bin",
        "cmphash": "a" * 64,
        "fwhash": "b" * 64,
        "fwsize": 10,
    }
    with (
        patch.object(
            jade, "ensure_single_firmware_device", wraps=core.ensure_single_firmware_device
        ) as check,
        patch.object(jade, "_ports", return_value=["jade"]),
        patch.object(jade.JadeAPI, "create_serial", return_value=context),
        patch.object(jade, "download", side_effect=[b"{}", b"image"]),
        patch.object(jade, "_select_release", return_value=release),
        patch.object(jade, "verify_sha256"),
    ):
        plan = jade.prepare("jade", progress)
        check.side_effect = [["jade"], core.MultipleFirmwareDevices("Connect only one")]
        with pytest.raises(core.MultipleFirmwareDevices, match="Connect only one"):
            plan.install(progress)
    connection.ota_update.assert_not_called()


def test_multiple_bitboxes_show_clear_error_in_firmware_dialog() -> None:
    messages: list[str] = []

    def run(parent: Any, loop: Any, operation: Any, run_in_worker: bool) -> Any:
        return operation(progress)

    def critical(parent: Any, title: str, message: str) -> None:
        messages.append(message)

    with (
        patch.object(bitbox02.devices, "get_any_bitbox02s", return_value=[{}, {}]),
        patch.object(bitbox02.devices, "get_any_bitbox02_bootloaders", return_value=[]),
        patch.object(dialog, "_run", side_effect=run),
        patch.object(QMessageBox, "critical", side_effect=critical),
        patch.object(QMessageBox, "warning") as confirmation,
    ):
        assert not dialog.show_firmware_dialog(
            None, None, {"type": "bitbox02", "path": "path"}, run_in_worker=True
        )
    assert len(messages) == 1
    assert "Multiple BitBox devices" in messages[0]
    assert "Connect only one BitBox" in messages[0]
    confirmation.assert_not_called()


@pytest.mark.parametrize("vendor,display", [("bitbox02", "BitBox"), ("jade", "Jade"), ("trezor", "Trezor")])
def test_confirmation_only_requests_other_devices_of_same_vendor_be_disconnected(
    vendor: str, display: str
) -> None:
    plan = core.UpdatePlan("model", "1.0.0", "1.0.1", "verified", lambda report: None)
    with (
        patch.object(dialog, "_run", return_value=plan),
        patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.No) as warning,
    ):
        assert not dialog.show_firmware_dialog(
            None, None, {"type": vendor, "path": "path"}, run_in_worker=True
        )
    assert f"disconnect other {display} devices" in warning.call_args.args[2]


def test_firmware_picker_scans_physical_usb_without_jade_authentication() -> None:
    from types import SimpleNamespace

    import bdkpython as bdk

    from bitcoin_usb import trezor_thp, usb_gui
    from bitcoin_usb.dialogs import AutoScanMode

    gui = USBGui(
        network=bdk.Network.REGTEST,
        loop_in_thread=Mock(),
        autoscan_mode=AutoScanMode.BLUETOOTH,
        autoselect_if_1_device=True,
    )
    jade_port = SimpleNamespace(device="/dev/jade", vid=0x10C4, pid=0xEA60)
    udp = Mock(PATH_PREFIX="udp")
    with (
        patch.object(usb_gui, "DeviceDialog") as picker,
        patch.object(usb_gui.list_ports, "comports", return_value=[jade_port]),
        patch.object(usb_gui.bitbox_devices, "get_any_bitbox02s", return_value=[]),
        patch.object(usb_gui.hwi_commands, "enumerate") as hwi_scan,
        patch.object(usb_gui.hwi_trezor, "enumerate", return_value=[]) as trezor_scan,
        patch.object(trezor_thp, "trezorlib_all_transports", return_value=[udp]),
    ):
        picker.return_value.exec.return_value = False
        assert not gui.update_firmware()
        options = picker.call_args.kwargs
        assert options["bluetooth_scan_callback"] is None
        assert options["autoscan_mode"] is AutoScanMode.USB
        assert [item["path"] for item in options["usb_scan_callback"]()] == [jade_port.device]
        hwi_scan.assert_not_called()
        udp.enumerate.assert_not_called()
        assert trezor_scan.call_args.kwargs["allow_emulators"] is False
        gui.get_device()
        assert picker.call_args.kwargs["autoscan_mode"] is AutoScanMode.BLUETOOTH
        assert picker.call_args.kwargs["bluetooth_scan_callback"] == gui.get_bluetooth_devices
