"""Opt-in Qt firmware update workflow for an already selected USB device."""

import platform
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

from bitcoin_safe_lib.proxy_info import ProxyInfo
from hwilib.devices.bitbox02 import SIMULATOR_PATH as BITBOX02_SIMULATOR_PATH
from hwilib.devices.jade import SIMULATOR_PATH as JADE_SIMULATOR_PATH
from PyQt6.QtCore import QCoreApplication, QEventLoop, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QDialog,
    QLabel,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
)

from bitcoin_usb.util import run_device_task

from . import bitbox02, jade, trezor
from .core import MAX_IMAGE_BYTES, FirmwareUpToDate, download, exclusive

UPDATERS = {"trezor": trezor.prepare, "jade": jade.prepare, "bitbox02": bitbox02.prepare}


def _download_with_events(
    url: str,
    host: str,
    limit: int = MAX_IMAGE_BYTES,
    redirect_hosts: tuple[str, ...] = (),
    proxy_info: ProxyInfo | None = None,
) -> bytes:
    """Keep Qt responsive while network I/O runs away from the USB thread."""
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(download, url, host, limit, redirect_hosts, proxy_info)
        loop = QEventLoop()
        timer = QTimer()
        timer.timeout.connect(lambda: loop.quit() if future.done() else None)
        timer.start(50)
        if not future.done():
            loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        timer.stop()
        return future.result()


def supported_devices_text() -> str:
    return QCoreApplication.translate(
        "FirmwareDialog",
        "Supported over USB: Trezor Model T and Safe models; Blockstream Jade Classic, Jade Plus, "
        "and Jade Core; BitBox02 and BitBox02 Nova (Bitcoin-only and Multi).",
    )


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


def _run(parent, loop_in_thread, operation, run_in_worker: bool):
    dialog = FirmwareProgress(parent)
    dialog.show()
    QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def task():
        try:
            return exclusive(partial(operation, dialog.changed.emit))
        except SystemExit as exc:
            # trezorlib CLI helper functions may terminate on invalid metadata.
            raise RuntimeError(f"Firmware vendor library stopped (exit {exc.code}).") from exc

    try:
        if not run_in_worker:
            return task()
        return run_device_task(loop_in_thread, task)
    finally:
        dialog.hide()
        dialog.deleteLater()


def show_firmware_dialog(
    parent,
    loop_in_thread,
    selected_device: dict[str, Any],
    *,
    run_in_worker: bool,
    proxy_info: ProxyInfo | None = None,
) -> bool:
    def tr(text: str) -> str:
        return QCoreApplication.translate("FirmwareDialog", text)

    title = tr("Hardware wallet firmware")
    vendor = selected_device.get("type")
    model = str(selected_device.get("model", "")).lower()
    path = selected_device.get("path")
    if (
        not isinstance(vendor, str)
        or vendor not in UPDATERS
        or selected_device.get("transport", "usb") != "usb"
        or model.endswith("_simulator")
        or path in (BITBOX02_SIMULATOR_PATH, JADE_SIMULATOR_PATH)
        or (isinstance(path, str) and path.startswith("udp:"))
        or (vendor == "trezor" and model == "trezor_1")
    ):
        QMessageBox.information(
            parent,
            tr("Not supported"),
            supported_devices_text()
            + "\n\n"
            + tr("Bluetooth, simulators, and Trezor Model One are not supported."),
        )
        return False

    try:
        if not isinstance(path, str) or not path:
            raise ValueError(tr("The selected device has no USB path."))
        prepare = partial(UPDATERS[vendor], path, proxy_info=proxy_info)
        if not run_in_worker:
            prepare = partial(prepare, downloader=_download_with_events)
        plan = _run(parent, loop_in_thread, prepare, run_in_worker)
        if plan is None:
            raise RuntimeError("Firmware preparation did not return an update plan.")
        if (
            QMessageBox.warning(
                parent,
                title,
                tr(
                    "Device: {model}\nCurrent firmware: {current}\nLatest firmware: {target}\n"
                    "Verification: {verification}\n\n"
                    "Experimental feature: use a test device first. Make sure your recovery backup is correct. "
                    "Close other wallet applications and "
                    "disconnect other {vendor} devices. Keep the selected device connected. "
                    "Do not unplug it during flashing.\n\nUpgrade now?"
                ).format(
                    model=plan.model,
                    current=plan.current,
                    target=plan.target,
                    verification=plan.verification,
                    vendor={"bitbox02": "BitBox", "jade": "Jade", "trezor": "Trezor"}[vendor],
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

        if _run(parent, loop_in_thread, install, run_in_worker) is not True:
            raise RuntimeError("Firmware installation was not confirmed.")
        QMessageBox.information(
            parent, title, tr("Installed firmware version verified: {version}").format(version=plan.target)
        )
        return True
    except FirmwareUpToDate as exc:
        QMessageBox.information(
            parent,
            title,
            tr(
                "Current firmware: {current}\nLatest firmware: {target}\n\nYour firmware is up to date."
            ).format(current=exc.current, target=exc.target),
        )
        return False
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
