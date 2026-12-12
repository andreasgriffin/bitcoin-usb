"""Regression tests for sharing the existing Trezor Qt pairing flow."""

from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import pytest
from trezorlib import transport as transport_module

from bitcoin_usb import trezor_thp
from bitcoin_usb.firmware import trezor


def test_firmware_client_uses_qt_pairing_and_cached_credentials(monkeypatch):
    path = "webusb:001"
    transport = Mock()
    pairing = Mock()
    pairing.is_paired.side_effect = [False, True]
    raw_client = SimpleNamespace(transport=transport, pairing=pairing, refresh_features=Mock())
    get_transport = Mock(return_value=transport)
    get_client = Mock(return_value=raw_client)
    credential = Mock()
    request_code = Mock(return_value="123456")

    def pair(controller, *, code_entry_callback, request_credential):
        assert controller is pairing
        assert code_entry_callback is request_code
        assert request_credential is True
        assert code_entry_callback() == "123456"
        return credential

    monkeypatch.setattr(trezor_thp, "_PAIRING_CREDENTIALS", {})
    monkeypatch.setattr(trezor_thp, "trezorlib_get_transport", get_transport)
    monkeypatch.setattr(trezor_thp, "trezorlib_get_client", get_client)
    monkeypatch.setattr(trezor_thp, "_request_pairing_code", request_code)
    monkeypatch.setattr(trezor_thp, "default_pairing_flow", pair)

    with trezor._client(path) as client:
        assert client is raw_client
    assert trezor_thp._PAIRING_CREDENTIALS[path] is credential
    with trezor._client(path) as client:
        assert client is raw_client

    request_code.assert_called_once_with()
    assert tuple(get_client.call_args.args[0].credentials) == (credential,)
    assert transport.close.call_count == 2
    assert raw_client.refresh_features.call_count == 2
    assert get_transport.call_args_list == [call(path, prefix_search=False)] * 2


def test_firmware_client_rejects_prefix_only_transport_match() -> None:
    calls: list[tuple[str, bool]] = []

    class FakeTransport:
        PATH_PREFIX = "webusb"

        @classmethod
        def find_by_path(cls, path: str, prefix_search: bool) -> Mock:
            calls.append((path, prefix_search))
            if prefix_search:
                return Mock()
            raise transport_module.TransportException("No exact match")

    with (
        patch.object(transport_module, "all_transports", return_value=[FakeTransport]),
        patch.object(trezor_thp, "trezorlib_get_client") as get_client,
        pytest.raises(transport_module.TransportException, match="No exact match"),
    ):
        with trezor._client("webusb:001"):
            pytest.fail("Firmware must not connect to a prefix-only match")
    assert calls == [("webusb:001", False)]
    get_client.assert_not_called()


def test_regular_trezor_client_retains_prefix_lookup() -> None:
    transport = Mock()
    raw_client = SimpleNamespace(transport=transport, pairing=Mock())
    raw_client.pairing.is_paired.return_value = True
    with (
        patch.object(trezor_thp, "trezorlib_get_transport", return_value=transport) as get_transport,
        patch.object(trezor_thp, "trezorlib_get_client", return_value=raw_client),
    ):
        client = trezor_thp.TrezorThpClient("webusb:001")
        client.close()
    get_transport.assert_called_once_with("webusb:001", prefix_search=True)


def test_firmware_pairing_failure_closes_transport(monkeypatch):
    transport = Mock()
    pairing = Mock()
    pairing.is_paired.return_value = False
    raw_client = SimpleNamespace(transport=transport, pairing=pairing)
    monkeypatch.setattr(trezor_thp, "_PAIRING_CREDENTIALS", {})
    monkeypatch.setattr(trezor_thp, "trezorlib_get_transport", Mock(return_value=transport))
    monkeypatch.setattr(trezor_thp, "trezorlib_get_client", Mock(return_value=raw_client))
    monkeypatch.setattr(trezor_thp, "default_pairing_flow", Mock(side_effect=RuntimeError("cancelled")))

    with pytest.raises(RuntimeError, match="cancelled"), trezor._client("webusb:001"):
        pytest.fail("A cancelled pairing must not yield a client")
    transport.close.assert_called_once_with()
