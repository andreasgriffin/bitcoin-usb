"""Firmware selection and safety checks without physical hardware."""

import hashlib
import threading
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock, patch

import pytest
from PyQt6.QtCore import QCoreApplication, QTimer

from bitcoin_usb.firmware import core, dialog, jade, trezor


def test_single_device_required():
    assert core.one(["usb"], "wallet") == "usb"
    for devices in ([], ["usb1", "usb2"]):
        with pytest.raises(RuntimeError, match="exactly one"):
            core.one(devices, "wallet")


@pytest.mark.parametrize("current,target", [("1.2.3", "1.2.3"), ("1.2.3", "1.2.2"), ("1.2.3", "2.0.0-rc1")])
def test_non_upgrade_rejected(current, target):
    with pytest.raises(ValueError):
        core.require_upgrade(current, target)


def test_version_comparison_is_numeric():
    core.require_upgrade("1.9.0", "1.10.0")


def test_local_image_digest(tmp_path):
    file = tmp_path / "firmware.bin"
    file.write_bytes(b"official firmware")
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    assert core.read_image(file, digest.upper()) == b"official firmware"
    file.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="mismatch"):
        core.read_image(file, digest)


def test_exclusive_operation_releases_lock_on_failure():
    def fail():
        raise ValueError("failure")

    with pytest.raises(ValueError):
        core.exclusive(fail)
    assert core.exclusive(lambda: True)
    with pytest.raises(RuntimeError, match="Another"):
        core.exclusive(lambda: core.exclusive(lambda: True))


def test_poll_does_not_report_success_if_device_absent():
    with pytest.raises(RuntimeError, match="Could not confirm"):
        core.poll(lambda: None, "installed version", timeout=0)


def test_macos_poll_processes_qt_events_on_device_thread() -> None:
    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        app = QCoreApplication([])
    events: list[int] = []
    label = Mock()
    progress_dialog = cast(dialog.FirmwareProgress, SimpleNamespace(label=label, bar=Mock()))
    QTimer.singleShot(0, lambda: events.append(threading.get_ident()))

    def probe() -> str | None:
        return "ready" if events else None

    def progress(message: str, percent: int | None) -> None:
        dialog.FirmwareProgress._progress(progress_dialog, message, percent)

    with patch.object(dialog.platform, "system", return_value="Darwin"), patch.object(core.time, "sleep"):
        assert core.poll(probe, "device restart", timeout=2, progress=progress) == "ready"
    assert events == [threading.get_ident()]
    label.setText.assert_called_with("Waiting for device restart")
    assert app is QCoreApplication.instance()


def test_trezor_select_latest_matching_edition():
    releases = [
        {
            "version": [2, 8, 0],
            "url": "universal",
            "url_bitcoinonly": "btc",
            "min_bootloader_version": [2, 0, 0],
        },
        {"version": [2, 9, 0], "url": "universal"},
    ]
    assert trezor._select_release(releases, (2, 1, 0), "2.7.0", True)[1] == "2.8.0"
    assert trezor._select_release(releases, (2, 1, 0), "2.7.0", False)[1] == "2.9.0"
    with pytest.raises(RuntimeError, match="Intermediate"):
        trezor._select_release(releases, (1, 0, 0), "2.7.0", True)


def test_jade_preserves_configuration_and_ignores_beta_delta():
    btc = {"version": "1.0.1", "config": "NORADIO", "filename": "valid.bin"}
    index = {
        "stable": {
            "full": [btc, {"version": "1.1.0", "config": "BLE", "filename": "ble.bin"}],
            "delta": [{"version": "9.0.0", "config": "NORADIO"}],
        },
        "beta": {"full": [{"version": "9.0.0", "config": "NORADIO"}]},
    }
    assert jade._select_release(index, "noradio", "1.0.0") == btc
    with pytest.raises(ValueError, match="Only upgrades"):
        jade._select_release(index, "noradio", "1.0.1")
    btc["filename"] = "../wrong.bin"
    with pytest.raises(ValueError, match="filename"):
        jade._select_release(index, "noradio", "1.0.0")


def test_jade_development_and_unknown_board_rejected():
    with pytest.raises(ValueError, match="secure-boot"):
        jade._identity({"JADE_FEATURES": "DEV"})
    with pytest.raises(ValueError, match="Unsupported"):
        jade._identity({"JADE_FEATURES": "SB", "BOARD_TYPE": "unknown"})


def test_download_keeps_qt_events_running_and_propagates_errors() -> None:
    import threading

    import pytest
    from PyQt6.QtCore import QCoreApplication, QTimer

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        app = QCoreApplication([])
    main_thread = threading.get_ident()
    released = threading.Event()
    worker_threads: list[int] = []

    def slow_download(*args: object) -> bytes:
        worker_threads.append(threading.get_ident())
        if not released.wait(2):
            raise TimeoutError("Qt did not process the timer")
        return b"firmware"

    QTimer.singleShot(0, released.set)
    with patch.object(dialog, "download", side_effect=slow_download):
        assert dialog._download_with_events("https://example.com/image", "example.com") == b"firmware"
    assert worker_threads and worker_threads[0] != main_thread

    with patch.object(dialog, "download", side_effect=ValueError("download failed")):
        with pytest.raises(ValueError, match="download failed"):
            dialog._download_with_events("https://example.com/image", "example.com")
    assert app is QCoreApplication.instance()


@pytest.mark.parametrize("vendor", ["jade", "bitbox02", "trezor"])
def test_inline_preparation_receives_responsive_downloader(vendor: str) -> None:
    from PyQt6.QtWidgets import QMessageBox

    used: list[bytes] = []

    def prepare(
        path: str, report: core.Progress, proxy_info: object = None, downloader: core.Downloader | None = None
    ) -> core.UpdatePlan:
        assert downloader is not None
        used.append(downloader("https://example.com/image", "example.com"))
        return core.UpdatePlan(vendor, "1.0.0", "1.0.1", "verified", lambda progress: None)

    def run(parent: object, loop: object, operation: object, run_in_worker: bool) -> object:
        assert callable(operation)
        return operation(lambda message, percent: None)

    with (
        patch.dict(dialog.UPDATERS, {vendor: prepare}),
        patch.object(dialog, "download", return_value=b"firmware"),
        patch.object(dialog, "_run", side_effect=run),
        patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.No),
    ):
        assert not dialog.show_firmware_dialog(
            None, None, {"type": vendor, "path": "usb:path"}, run_in_worker=False
        )
    assert used == [b"firmware"]
