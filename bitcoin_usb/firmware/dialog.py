"""Opt-in Qt firmware update workflow, separate from ordinary device selection."""

import platform
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QEventLoop, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
)

from bitcoin_usb.util import run_device_task

from . import bitbox02, jade, trezor
from .core import exclusive


class FirmwareProgress(QDialog):
    changed = pyqtSignal(str, object, arguments=["message", "percent"])

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Hardware wallet firmware"))
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.label = QLabel(self.tr("Preparing firmware update…"), self)
        self.label.setWordWrap(True)
        self.bar = QProgressBar(self)
        self.bar.setRange(0, 0)
        layout = QVBoxLayout(self)
        layout.addWidget(self.label)
        layout.addWidget(self.bar)
        self.setMinimumWidth(440)
        self.changed.connect(self._progress)

    @pyqtSlot(str, object)
    def _progress(self, message, percent):
        self.label.setText(message)
        self.bar.setRange(0, 0 if percent is None else 100)
        if percent is not None:
            self.bar.setValue(percent)
        if platform.system() == "Darwin":
            QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def reject(self):
        # No cancellation while an operation may be erasing or writing flash.
        pass

    def closeEvent(self, event):
        event.ignore()


def _run(parent, loop_in_thread, operation):
    dialog = FirmwareProgress(parent)
    dialog.show()
    QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def task():
        try:
            return exclusive(lambda: operation(dialog.changed.emit))
        except SystemExit as exc:
            # trezorlib CLI helper functions may terminate on invalid metadata.
            raise RuntimeError(f"Firmware vendor library stopped (exit {exc.code}).") from exc

    try:
        # Match USBGui's macOS USB threading policy.
        if platform.system() == "Darwin":
            return task()
        return run_device_task(loop_in_thread, task)
    finally:
        dialog.hide()
        dialog.deleteLater()


def show_firmware_dialog(parent, loop_in_thread) -> bool:
    def tr(text: str) -> str:
        return QCoreApplication.translate("FirmwareDialog", text)

    title = tr("Hardware wallet firmware")
    vendors = ["Trezor", "Blockstream Jade", "BitBox02"]
    vendor, ok = QInputDialog.getItem(parent, title, tr("Select manufacturer (USB only):"), vendors, 0, False)
    if not ok:
        return False
    if (
        QMessageBox.warning(
            parent,
            title,
            tr(
                "Use a test device first. Make sure your recovery backup is correct. "
                "Close other wallet applications and disconnect all other hardware wallets. "
                "Keep only the intended device connected throughout the entire update. "
                "Never unplug it while firmware is being written. Continue?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        != QMessageBox.StandardButton.Yes
    ):
        return False

    try:
        if vendor == "Trezor":
            edition, ok = QInputDialog.getItem(
                parent,
                title,
                tr(
                    "Enter Trezor bootloader mode following the official instructions. "
                    "Select the same firmware edition as currently installed:"
                ),
                [tr("Bitcoin-only"), tr("Universal")],
                0,
                False,
            )
            if not ok:
                return False
            plan = _run(
                parent, loop_in_thread, lambda report: trezor.prepare(edition == tr("Bitcoin-only"), report)
            )
        elif vendor == "Blockstream Jade":
            plan = _run(parent, loop_in_thread, jade.prepare)
        else:
            QMessageBox.information(
                parent,
                title,
                tr(
                    "Download the correct signed BitBox02 firmware from the official vendor. "
                    "Obtain its SHA-256 from authenticated release information and verify the release version. "
                    "Connect BitBox02 in normal mode. Nova is not supported by this updater."
                ),
            )
            filename, _ = QFileDialog.getOpenFileName(parent, title, "", "Firmware (*.bin);;All files (*)")
            if not filename:
                return False
            digest, ok = QInputDialog.getText(
                parent, title, tr("Authenticated SHA-256 of the signed firmware:")
            )
            if not ok:
                return False
            target, ok = QInputDialog.getText(parent, title, tr("Target firmware version (e.g. 9.24.0):"))
            if not ok:
                return False
            plan = _run(
                parent,
                loop_in_thread,
                lambda report: bitbox02.prepare(Path(filename), digest.strip(), target.strip(), report),
            )
        if plan is None:
            raise RuntimeError("Firmware preparation did not return an update plan.")
        if (
            QMessageBox.warning(
                parent,
                title,
                tr(
                    "Device: {model}\nCurrent firmware: {current}\nTarget firmware: {target}\n"
                    "Verification: {verification}\n\nInstall now? Do not disconnect during flashing."
                ).format(
                    model=plan.model, current=plan.current, target=plan.target, verification=plan.verification
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return False

        def install(report):
            plan.install(report)
            return True

        if _run(parent, loop_in_thread, install) is not True:
            raise RuntimeError("Firmware installation was not confirmed.")
        QMessageBox.information(
            parent, title, tr("Installed firmware version verified: {version}").format(version=plan.target)
        )
        return True
    except Exception as exc:
        QMessageBox.critical(
            parent,
            title,
            tr(
                "Firmware update not confirmed. If flashing started, follow the manufacturer's recovery "
                "instructions before attempting another update.\n\n{error}"
            ).format(error=exc),
        )
        return False
