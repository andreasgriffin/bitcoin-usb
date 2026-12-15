"""Regression tests for firmware-update device identity and attestation."""

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest
from PyQt6.QtWidgets import QMessageBox

from bitcoin_usb import device
from bitcoin_usb.firmware import bitbox02, core, dialog, jade, trezor


def jade_info(mac: Any = "246F288F6364", version: str = "1.0.0") -> dict[str, Any]:
    return {
        "JADE_FEATURES": "SB",
        "BOARD_TYPE": "JADE",
        "JADE_CONFIG": "BLE",
        "JADE_VERSION": version,
        "EFUSEMAC": mac,
        "JADE_OTA_MAX_CHUNK": 4096,
        "JADE_STATE": "READY",
    }


def progress(message: str, percent: int | None) -> None:
    pass


@pytest.mark.parametrize("mac", [None, "", "bad", "00000000000z", 123])
def test_jade_rejects_missing_or_invalid_hardware_identity(mac: Any) -> None:
    with pytest.raises(ValueError, match="EFUSEMAC"):
        jade._identity(jade_info(mac))


@pytest.mark.parametrize(
    "install_mac,verify_mac,expected_error,uploads",
    [
        ("AAAAAAAAAAAA", "246F288F6364", "changed after firmware preparation", 0),
        ("246F288F6364", "BBBBBBBBBBBB", "different Jade", 1),
        ("246F288F6364", None, "EFUSEMAC", 1),
        ("246f288f6364", "246F288F6364", None, 1),
    ],
)
def test_jade_update_requires_same_hardware(
    install_mac: str, verify_mac: str | None, expected_error: str | None, uploads: int
) -> None:
    connection = MagicMock()
    connection.get_version_info.side_effect = [
        jade_info(),
        jade_info(install_mac),
        jade_info(verify_mac, "1.0.1"),
    ]
    connection.ota_update.return_value = True
    context = MagicMock()
    context.__enter__.return_value = connection
    release = {
        "version": "1.0.1",
        "filename": "fw.bin",
        "cmphash": "a" * 64,
        "fwhash": "b" * 64,
        "fwsize": 10,
    }
    report = Mock(wraps=progress)
    with (
        patch.object(bitbox02, "_connected_devices", side_effect=AssertionError("unexpected BitBox scan")),
        patch.object(trezor, "_paths", side_effect=AssertionError("unexpected Trezor scan")),
        patch.object(jade, "_ports", return_value=["/dev/jade"]) as ports,
        patch.object(jade.JadeAPI, "create_serial", return_value=context),
        patch.object(jade, "download", side_effect=[b"{}", b"image"]),
        patch.object(jade, "_select_release", return_value=release),
        patch.object(jade, "verify_sha256"),
        patch.object(jade, "poll", wraps=core.poll) as poll,
    ):
        plan = jade.prepare("/dev/jade", progress)
        if expected_error:
            with pytest.raises((RuntimeError, ValueError), match=expected_error):
                plan.install(report)
        else:
            plan.install(report)
    assert connection.ota_update.call_count == uploads
    if uploads:
        assert poll.call_args.kwargs["progress"] is report
    assert ports.call_count == (4 if uploads else 2)


def test_bitbox_attestation_failure_aborts_and_is_reported_on_main_thread() -> None:
    info = {"path": b"/dev/bitbox", "serial_number": "serial", "product_string": bitbox02.devices.BITBOX02BTC}
    client = MagicMock()
    client.init.side_effect = lambda **kwargs: client.set_noise_config.call_args.args[0].attestation_check(
        False
    )
    main_thread = threading.get_ident()
    worker_threads: list[int] = []
    shown_errors: list[tuple[int, str]] = []

    def run_in_worker(parent: Any, loop: Any, operation: Any, run_in_worker: bool) -> Any:
        def run() -> Any:
            worker_threads.append(threading.get_ident())
            return operation(progress)

        with ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(run).result()

    def show_error(parent: Any, title: str, text: str) -> None:
        shown_errors.append((threading.get_ident(), text))

    with (
        patch.object(bitbox02, "_normal_device", return_value=info),
        patch.object(bitbox02, "_version", return_value="1.0.0"),
        patch.object(bitbox02, "download", side_effect=[b"[]", b"image"]),
        patch.object(bitbox02, "_select_release", return_value=("1.0.1", "url", "a" * 64)),
        patch.object(bitbox02, "verify_sha256"),
        patch.object(
            bitbox02.bl,
            "parse_signed_firmware",
            return_value=(bitbox02.bl.SIGDATA_MAGIC_BITBOX02_BTCONLY, b"\x01", b"payload"),
        ),
        patch.object(bitbox02, "Bitbox02Client", return_value=client),
        patch.object(bitbox02.hid, "device") as hid_device,
        patch.object(device, "create_custom_message_box") as unsafe_warning,
    ):
        plan = bitbox02.prepare("/dev/bitbox", progress)
        with (
            patch.dict(dialog.UPDATERS, {"bitbox02": lambda path, report, proxy_info=None: plan}),
            patch.object(dialog, "_run", side_effect=run_in_worker),
            patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Yes),
            patch.object(QMessageBox, "critical", side_effect=show_error),
        ):
            assert not dialog.show_firmware_dialog(
                None, None, {"type": "bitbox02", "path": "/dev/bitbox"}, run_in_worker=True
            )

    assert worker_threads and all(thread_id != main_thread for thread_id in worker_threads)
    assert len(shown_errors) == 1
    assert shown_errors[0][0] == main_thread
    assert "attestation failed" in shown_errors[0][1]
    client.close.assert_called_once()
    client.init.return_value.reboot.assert_not_called()
    hid_device.assert_not_called()
    unsafe_warning.assert_not_called()


def test_bitbox_successful_attestation_is_accepted() -> None:
    bitbox02.FirmwareNoiseConfig().attestation_check(True)
