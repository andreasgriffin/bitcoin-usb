"""One-device checks for the firmware update flow."""

from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest
from PyQt6.QtWidgets import QMessageBox

from bitcoin_usb.firmware import bitbox02, core, dialog, jade, trezor


def progress(message: str, percent: int | None) -> None:
    pass


@pytest.mark.parametrize(
    "normal,bootloaders,jades,trezors,too_many",
    [
        (0, 0, 0, 0, False),
        (1, 0, 0, 0, False),
        (0, 1, 0, 0, False),
        (0, 0, 1, 0, False),
        (0, 0, 0, 1, False),
        (1, 0, 1, 0, True),
        (0, 1, 0, 1, True),
        (0, 0, 1, 1, True),
        (0, 0, 2, 0, True),
        (0, 0, 0, 2, True),
    ],
)
def test_single_device_check_across_all_supported_wallets(
    normal: int, bootloaders: int, jades: int, trezors: int, too_many: bool
) -> None:
    with (
        patch.object(bitbox02.devices, "get_any_bitbox02s", return_value=[{}] * normal),
        patch.object(bitbox02.devices, "get_any_bitbox02_bootloaders", return_value=[{}] * bootloaders),
        patch.object(jade, "_ports", return_value=["jade"] * jades),
        patch.object(trezor, "_paths", return_value=["trezor"] * trezors),
    ):
        if too_many:
            with pytest.raises(core.MultipleFirmwareDevices, match="Connect only one"):
                core.ensure_single_firmware_device()
        else:
            core.ensure_single_firmware_device()


@pytest.mark.parametrize("adapter", [bitbox02, jade, trezor])
def test_each_updater_checks_before_preparation(adapter: Any) -> None:
    with (
        patch.object(
            adapter,
            "ensure_single_firmware_device",
            side_effect=core.MultipleFirmwareDevices("Connect only one"),
        ),
        pytest.raises(core.MultipleFirmwareDevices, match="Connect only one"),
    ):
        adapter.prepare("path", progress)


def test_other_wallet_before_jade_upload_is_rejected() -> None:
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
        patch.object(jade, "ensure_single_firmware_device") as check,
        patch.object(jade, "_ports", return_value=["jade"]),
        patch.object(jade.JadeAPI, "create_serial", return_value=context),
        patch.object(jade, "download", side_effect=[b"{}", b"image"]),
        patch.object(jade, "_select_release", return_value=release),
        patch.object(jade, "verify_sha256"),
    ):
        plan = jade.prepare("jade", progress)
        check.side_effect = [None, core.MultipleFirmwareDevices("Connect only one")]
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
