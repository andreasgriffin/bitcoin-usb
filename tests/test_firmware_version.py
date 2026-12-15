import os
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import bdkpython as bdk
import pytest
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication, QMessageBox

from bitcoin_usb.firmware import version
from bitcoin_usb.tool_gui import ToolGui
from bitcoin_usb.usb_gui import USBGui


def test_bitbox_version_matches_selected_path() -> None:
    devices = [
        {"path": b"other", "serial_number": "other"},
        {"path": b"selected", "serial_number": "selected-serial"},
    ]
    with (
        patch.object(version.devices, "get_any_bitbox02s", return_value=devices),
        patch.object(version.devices, "parse_device_version", return_value="9.1.2") as parse,
    ):
        assert version.installed_version("bitbox02", "selected") == "9.1.2"
        parse.assert_called_once_with("selected-serial")
        with pytest.raises(RuntimeError, match="no longer available"):
            version.installed_version("bitbox02", "missing")


def test_jade_and_trezor_versions() -> None:
    jade = Mock()
    jade.get_version_info.return_value = {"JADE_VERSION": "1.2.3"}
    client = SimpleNamespace(features=SimpleNamespace(bootloader_mode=False), version=(2, 9, 0))
    with (
        patch.object(version.JadeAPI, "create_serial", return_value=nullcontext(jade)),
        patch.object(version.trezor, "_client", return_value=nullcontext(client)),
    ):
        assert version.installed_version("jade", "port") == "1.2.3"
        assert version.installed_version("trezor", "path") == "2.9.0"
    with pytest.raises(ValueError, match="supported"):
        version.installed_version("other", "path")


def test_other_wallet_versions_close_connections() -> None:
    coldcard = Mock()
    coldcard.device.firmware_version.return_value = ("date", "5.4.3", "build")
    bitbox = Mock()
    keepkey = Mock()
    keepkey.client.refresh_features.return_value = SimpleNamespace(
        major_version=7, minor_version=8, patch_version=9
    )
    with (
        patch.object(version, "ColdcardClient", return_value=coldcard),
        patch.object(version.hid, "device", return_value=bitbox),
        patch.object(version, "get_firmware_version", return_value=(1, 2, 3)),
        patch.object(version, "KeepkeyClient", return_value=keepkey),
    ):
        assert version.installed_version("coldcard", "path") == "5.4.3"
        assert version.installed_version("digitalbitbox", "path") == "1.2.3"
        assert version.installed_version("keepkey", "path") == "7.8.9"
    coldcard.close.assert_called_once()
    bitbox.close.assert_called_once()
    keepkey.close.assert_called_once()


def test_version_button_shows_result_and_cancellation() -> None:
    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        platform = os.environ.get("QT_QPA_PLATFORM", "offscreen")
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": platform}):
            app = QApplication([])
    window = ToolGui(bdk.Network.REGTEST, Mock())
    with (
        patch.object(USBGui, "get_firmware_version", side_effect=["1.2.3", None]),
        patch.object(QMessageBox, "information") as information,
    ):
        window.firmware_version_button.click()
        information.assert_called_once_with(window, "Firmware version", "Installed firmware version: 1.2.3")
        window.firmware_version_button.click()
        information.assert_called_once()
    window.close()
    assert app is QCoreApplication.instance()
