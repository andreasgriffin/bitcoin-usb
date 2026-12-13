import logging
from types import SimpleNamespace
from unittest.mock import Mock

import bdkpython as bdk
from cbor2 import CBORDecodeEOF
import pytest

from bitcoin_usb.device import USBDevice
from bitcoin_usb.usb_gui import USBGui


def test_usbdevice_enter_is_synchronous(monkeypatch) -> None:
    init_calls: list[str] = []

    def fake_init_client(self: USBDevice) -> None:
        init_calls.append("called")

    monkeypatch.setattr(USBDevice, "_init_client", fake_init_client)

    device = USBDevice(
        selected_device={"type": "jade", "path": "/dev/mock"},
        network=bdk.Network.REGTEST,
        loop_in_thread=object(),
        initalization_label="",
    )
    with device as entered_device:
        assert entered_device is device

    assert init_calls == ["called"]


def test_usbdevice_exit_does_not_print_operation_exception(capsys) -> None:
    device = USBDevice(
        selected_device={"type": "jade", "path": "/dev/mock"},
        network=bdk.Network.REGTEST,
    )
    device.lock.acquire()

    device.__exit__(RuntimeError, RuntimeError("connection failed"), None)

    assert capsys.readouterr().out == ""


def test_usbdevice_run_wrapper_removed() -> None:
    assert not hasattr(USBDevice, "run")


def test_usbdevice_execute_with_client_removed() -> None:
    assert not hasattr(USBDevice, "execute_with_client")


def test_usbgui_with_device_exists() -> None:
    assert hasattr(USBGui, "_with_device")


def test_usbgui_run_with_device_wrapper_removed() -> None:
    assert not hasattr(USBGui, "_run_with_device")


def test_jade_display_timeout_is_logged_without_error_dialog(monkeypatch, caplog) -> None:
    shown_errors: list[str] = []
    gui = USBGui(network=bdk.Network.REGTEST, loop_in_thread=object())
    monkeypatch.setattr(gui, "show_error_message", shown_errors.append)
    exception = CBORDecodeEOF("premature end of stream (expected to read 1 bytes, got 0 instead)")

    with caplog.at_level(logging.WARNING):
        assert gui.handle_exception_display_address(exception)

    assert shown_errors == []
    assert "Jade address display response timed out" in caplog.text


def test_other_display_errors_still_show_error_dialog(monkeypatch) -> None:
    shown_errors: list[str] = []
    gui = USBGui(network=bdk.Network.REGTEST, loop_in_thread=object())
    monkeypatch.setattr(gui, "show_error_message", shown_errors.append)

    assert gui.handle_exception_display_address(RuntimeError("connection failed"))

    assert shown_errors == ["connection failed"]


def test_trezor_firmware_update_stops_initialization_after_reboot(monkeypatch) -> None:
    firmware_calls: list[tuple[object, list[str]]] = []

    class FakeTrezorClient:
        def __init__(self) -> None:
            self.client = SimpleNamespace(
                refresh_features=Mock(),
                features=SimpleNamespace(bootloader_mode=True, initialized=False),
                transport=SimpleNamespace(end_session=Mock()),
            )

        def close(self) -> None:
            self.client.transport.end_session()

    fake_client = FakeTrezorClient()

    def fake_run_script(filepath: object, args: list[str], proxy_info: object) -> tuple[str, str]:
        firmware_calls.append((filepath, args))
        return "", ""

    monkeypatch.setattr("bitcoin_usb.device.TrezorClient", FakeTrezorClient)
    monkeypatch.setattr(
        "bitcoin_usb.device.hwi_commands.get_client",
        Mock(return_value=fake_client),
    )
    monkeypatch.setattr("bitcoin_usb.device.run_script", fake_run_script)
    monkeypatch.setattr(
        "bitcoin_usb.device.question_dialog",
        Mock(side_effect=AssertionError("Initialization dialog must not open after a reboot")),
    )

    device = USBDevice(
        selected_device={"type": "trezor", "path": "webusb:001"},
        network=bdk.Network.BITCOIN,
    )

    with pytest.raises(RuntimeError, match="firmware installation attempt finished.*reconnect"):
        device._init_client()

    assert len(firmware_calls) == 1
    assert firmware_calls[0][1] == ["--path", "webusb:001"]
    fake_client.client.transport.end_session.assert_called_once()
    assert device.client is None
