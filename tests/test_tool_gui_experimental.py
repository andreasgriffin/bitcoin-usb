import os
from unittest.mock import Mock, patch

import bdkpython as bdk
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication, QCheckBox, QGroupBox, QPushButton

from bitcoin_usb.tool_gui import ToolGui
from bitcoin_usb.usb_gui import USBGui


def test_firmware_controls_require_experimental_opt_in() -> None:
    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        platform = os.environ.get("QT_QPA_PLATFORM", "offscreen")
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": platform}):
            app = QApplication([])
    window = ToolGui(bdk.Network.REGTEST, Mock())
    firmware_group = next(group for group in window.findChildren(QGroupBox) if group.title() == "Firmware")
    checkbox = firmware_group.findChild(QCheckBox)
    assert checkbox is not None
    buttons = firmware_group.findChildren(QPushButton)
    button = next(
        button for button in buttons if button.text() == "Update hardware wallet firmware (experimental)"
    )
    assert window.firmware_version_button in buttons
    assert window.latest_firmware_button in buttons

    with patch.object(USBGui, "update_firmware") as update_firmware:
        assert not checkbox.isChecked()
        assert not button.isEnabled()
        assert window.firmware_version_button.isEnabled()
        assert window.latest_firmware_button.isEnabled()
        button.click()
        update_firmware.assert_not_called()

        checkbox.click()
        assert button.isEnabled()
        button.click()
        update_firmware.assert_called_once_with(window)

        checkbox.click()
        assert not button.isEnabled()
        button.click()
        update_firmware.assert_called_once_with(window)

    window.close()
    assert app is QCoreApplication.instance()
