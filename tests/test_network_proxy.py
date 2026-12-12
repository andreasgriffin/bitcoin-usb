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


def test_jade_never_uses_onion_without_remote_dns() -> None:
    with pytest.raises(ValueError, match="compatible"):
        jade_http_request(
            {"urls": ["http://server.onion/pin"], "method": "GET"}, ProxyInfo("localhost", 9050, "socks5")
        )
