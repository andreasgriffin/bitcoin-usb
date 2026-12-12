from unittest.mock import Mock, patch

import pytest
from bitcoin_safe_lib.proxy_info import ProxyInfo

from bitcoin_usb.firmware import core
from bitcoin_usb.jade_network import jade_http_request


def test_firmware_redirect_keeps_proxy() -> None:
    proxy = ProxyInfo("127.0.0.1", 9050)
    redirect = Mock(status_code=302, headers={"Location": "https://assets.example/image"})
    image = Mock(status_code=200)
    image.iter_content.return_value = [b"firmware"]
    responses = [redirect, image]
    managers = []
    for response in responses:
        manager = Mock()
        manager.__enter__ = Mock(return_value=response)
        manager.__exit__ = Mock(return_value=False)
        managers.append(manager)
    with patch.object(core.requests, "get", side_effect=managers) as request:
        assert (
            core.download(
                "https://example.com/image",
                "example.com",
                redirect_hosts=("assets.example",),
                proxy_info=proxy,
            )
            == b"firmware"
        )
    assert [call.kwargs["proxies"] for call in request.call_args_list] == [
        proxy.get_requests_proxy_dict()
    ] * 2


def test_jade_auth_prefers_onion_with_remote_dns() -> None:
    proxy = ProxyInfo("127.0.0.1", 9050)
    response = Mock()
    response.json.return_value = {"ok": True}
    params = {
        "urls": ["https://example.com", "http://server.onion/pin"],
        "method": "POST",
        "accept": "json",
        "data": {"pin": "test"},
    }
    with patch("bitcoin_usb.jade_network.requests.request", return_value=response) as request:
        assert jade_http_request(params, proxy) == {"body": {"ok": True}}
    assert request.call_args.args == ("POST", "http://server.onion/pin")
    assert request.call_args.kwargs["proxies"] == proxy.get_requests_proxy_dict()


@pytest.mark.parametrize("scheme", ["http", "https", "socks4", "socks5"])
def test_jade_uses_clearnet_with_non_socks5h_proxy(scheme: str) -> None:
    proxy = ProxyInfo("127.0.0.1", 9050, scheme)
    response = Mock()
    response.json.return_value = {"ok": True}
    params = {
        "urls": ["http://server.onion/pin", "https://example.com/pin"],
        "method": "GET",
        "accept": "json",
    }
    with patch("bitcoin_usb.jade_network.requests.request", return_value=response) as request:
        assert jade_http_request(params, proxy) == {"body": {"ok": True}}
    assert request.call_args.args == ("GET", "https://example.com/pin")
    assert request.call_args.kwargs["proxies"] == proxy.get_requests_proxy_dict()


@pytest.mark.parametrize("scheme", ["http", "https", "socks4", "socks5"])
def test_jade_never_uses_onion_without_remote_dns(scheme: str) -> None:
    with pytest.raises(ValueError, match="compatible"):
        jade_http_request(
            {"urls": ["http://server.onion/pin"], "method": "GET"}, ProxyInfo("localhost", 9050, scheme)
        )


def test_jade_usb_authentication_uses_proxy() -> None:
    from hwilib.common import Chain

    from bitcoin_usb.jade_ble_client import JadeUsbProxyClient

    proxy = ProxyInfo("127.0.0.1", 9050)
    jade = Mock()
    jade.get_version_info.return_value = {"JADE_VERSION": "1.0.0", "JADE_STATE": "READY"}
    jade.auth_user.return_value = True
    with patch("bitcoin_usb.jade_ble_client.JadeAPI.create_serial", return_value=jade):
        client = JadeUsbProxyClient("/dev/jade", Chain.MAIN, proxy)
    callback = jade.auth_user.call_args.kwargs["http_request_fn"]
    response = Mock()
    response.json.return_value = {"ok": True}
    with patch("bitcoin_usb.jade_network.requests.request", return_value=response) as request:
        assert callback({"urls": ["https://example.com"], "method": "GET", "accept": "json"}) == {
            "body": {"ok": True}
        }
    assert request.call_args.kwargs["proxies"] == proxy.get_requests_proxy_dict()
    client.close()
    jade.disconnect.assert_called_once()


def test_proxy_discovery_does_not_use_hwi_jade_enumerator() -> None:
    from types import SimpleNamespace

    from hwilib.common import Chain

    from bitcoin_usb import usb_gui

    port = SimpleNamespace(device="/dev/jade", vid=0x10C4, pid=0xEA60)
    with (
        patch.object(usb_gui.list_ports, "comports", return_value=[port]),
        patch.object(usb_gui.hwi_devices, "__all__", ["jade"]),
        patch.object(usb_gui, "enumerate_trezor_thp_devices", return_value=[]),
        patch.object(usb_gui.hwi_commands, "enumerate") as enumerate_hwi,
    ):
        devices = usb_gui.enumerate_available_devices(False, Chain.MAIN, ProxyInfo("localhost", 9050))
    assert devices[0]["path"] == "/dev/jade"
    enumerate_hwi.assert_not_called()
