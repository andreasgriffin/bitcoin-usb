import json
from unittest.mock import Mock, patch

import pytest

from bitcoin_usb.firmware import latest


def downloader(payload):
    return Mock(return_value=json.dumps(payload).encode())


def test_github_release_skips_prereleases_and_sorts_versions():
    fetch = downloader(
        [
            {"tag_name": "v1.9.0"},
            {"tag_name": "v1.10.0"},
            {"tag_name": "v9.0.0", "prerelease": True},
            {"tag_name": "v10.0.0", "draft": True},
            {"tag_name": "v20.0.0-rc1"},
        ]
    )
    result = latest.latest_version("seedsigner", downloader=fetch)
    assert result.version == "1.10.0"
    assert result.source_url == "https://github.com/SeedSigner/seedsigner/releases"
    assert fetch.call_args.kwargs["proxy_info"] is None


def test_trezor_edition_and_model_are_selected_independently():
    fetch = downloader(
        [
            {"version": [2, 9, 0], "url": "multi"},
            {"version": [2, 8, 0], "url": "multi", "url_bitcoinonly": "btc"},
        ]
    )
    assert (
        latest.latest_version(
            "trezor_safe_3", "bitcoin-only", downloader=fetch, revision="trezor-safe-3-rev-b"
        ).version
        == "2.8.0"
    )
    assert "/t3b1/" in fetch.call_args.args[0]
    assert (
        latest.latest_version("trezor_safe_3", downloader=fetch, revision="trezor-safe-3-rev-a").version
        == "2.9.0"
    )


def test_jade_uses_matching_board_and_configuration():
    fetch = downloader(
        {
            "stable": {
                "full": [
                    {"config": "noradio", "version": "1.0.10"},
                    {"config": "ble", "version": "1.0.12"},
                ]
            }
        }
    )
    assert latest.latest_version("jade_plus", "noradio", downloader=fetch).version == "1.0.10"
    assert "/jade2.0/" in fetch.call_args.args[0]
    with pytest.raises(ValueError, match="configuration"):
        latest.latest_version("jade_plus", downloader=fetch)


def test_bitbox_looks_for_model_and_edition_assets():
    fetch = downloader(
        [
            {
                "tag_name": "firmware/v9.9.0",
                "assets": [{"name": "firmware-bitbox02nova-btconly.v9.9.0.signed.bin"}],
            },
            {
                "tag_name": "firmware/v9.10.0",
                "assets": [{"name": "firmware-bitbox02-multi.v9.10.0.signed.bin"}],
            },
        ]
    )
    assert latest.latest_version("bitbox02_nova", "bitcoin-only", downloader=fetch).version == "9.9.0"
    with pytest.raises(RuntimeError, match="No official"):
        latest.latest_version("bitbox02_nova", "multi", downloader=fetch)


def test_keystone_filters_for_edition_checksum():
    fetch = downloader(
        [
            {"tag_name": "4.0.0", "body": "## Firmware SHA-256 Checksum\n**Web3**\n```text\n" + "a" * 64},
            {
                "tag_name": "3.0.0",
                "body": "## Firmware SHA-256 Checksum\n**BTC Only:**\n```text\n" + "b" * 64,
            },
        ]
    )
    assert (
        latest.latest_version("keystone", "bitcoin-only", downloader=fetch, revision="keystone-3").version
        == "3.0.0"
    )
    assert (
        latest.latest_version("keystone", "multi", downloader=fetch, revision="keystone-3").version == "4.0.0"
    )


def test_keycard_selects_edition_assets():
    fetch = downloader(
        [
            {"tag_name": "v1.3.0", "assets": [{"name": "shellos-20260101-1.3.0.bin"}]},
            {"tag_name": "v1.2.0", "assets": [{"name": "shellos-20250101-1.2.0-btc-only.bin"}]},
        ]
    )
    assert latest.latest_version("keycard_shell", "bitcoin-only", downloader=fetch).version == "1.2.0"
    assert latest.latest_version("keycard_shell", "multi", downloader=fetch).version == "1.3.0"


def test_coldcard_excludes_edge_releases():
    html = b"<h2>COLDCARD Mk5/Mk4</h2><h3>Current version: <strong>5.6.3</strong></h3><h2>COLDCARD Q</h2><h3>Current version: <strong>1.5.3Q</strong></h3><h2>COLDCARD Q (EDGE)</h2><h3>Current version: 9.0.0QX</h3>"
    assert latest.latest_version("q", downloader=Mock(return_value=html)).version == "1.5.3Q"
    assert latest.latest_version("coldcard", downloader=Mock(return_value=html)).version == "5.6.3"
    with pytest.raises(RuntimeError):
        latest.latest_version("q", downloader=Mock(return_value=b"<h2>COLDCARD Q</h2>"))


def test_unknown_model_and_invalid_edition_fail():
    with pytest.raises(ValueError, match="not supported"):
        latest.latest_version("unknown")
    with pytest.raises(ValueError, match="edition"):
        latest.latest_version("trezor_safe_5", "unknown")


def test_gui_displays_latest_result_and_errors_in_dialog():
    import os
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication
    from bitcoin_usb.tool_gui import FirmwareModelDialog

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    dialog = FirmwareModelDialog()
    dialog.vendor_combo.setCurrentText("Blockstream")
    dialog.model_combo.setCurrentIndex(dialog.model_combo.findData("jade"))
    dialog.revision_combo.setCurrentIndex(dialog.revision_combo.findData("jade-1.1"))
    dialog.edition_combo.setCurrentText("ble")
    with patch(
        "bitcoin_usb.tool_gui.latest_version",
        side_effect=[latest.LatestFirmware("1.2.3", "https://example.com"), RuntimeError("Network error")],
    ) as lookup:
        dialog.check_button.click()
        assert "1.2.3" in dialog.result_label.text()
        assert '<a href="https://example.com">https://example.com</a>' in dialog.result_label.text()
        assert dialog.result_label.openExternalLinks()
        assert lookup.call_args.args == ("jade", "ble")
        assert lookup.call_args.kwargs["revision"] == "jade-1.1"
        dialog.edition_combo.setCurrentText("noradio")
        assert not dialog.result_label.text()
        dialog.check_button.click()
        assert "Network error" in dialog.result_label.text()
        assert dialog.check_button.isEnabled()
    dialog.close()
    assert app is QApplication.instance()


def test_firmware_dialog_updates_choices():
    import os
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication
    from bitcoin_usb.tool_gui import FirmwareModelDialog

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    dialog = FirmwareModelDialog()
    dialog.vendor_combo.setCurrentText("Blockstream")
    dialog.model_combo.setCurrentIndex(dialog.model_combo.findData("jade"))
    assert not dialog.check_button.isEnabled()
    dialog.revision_combo.setCurrentIndex(dialog.revision_combo.findData("jade-1.1"))
    assert dialog.check_button.isEnabled()
    assert [dialog.edition_combo.itemText(i) for i in range(dialog.edition_combo.count())] == [
        "noradio",
        "ble",
    ]
    dialog.edition_combo.setCurrentText("ble")
    assert dialog.selected_edition() == "ble"
    dialog.vendor_combo.setCurrentText("Keystone")
    assert not dialog.model_combo.isEnabled()
    assert not dialog.revision_combo.isEnabled()
    assert dialog.revision_combo.currentData() == "keystone-3"
    assert dialog.check_button.isEnabled()
    assert [dialog.edition_combo.itemText(i) for i in range(dialog.edition_combo.count())] == [
        "multi",
        "bitcoin-only",
        "cypherpunk",
    ]
    dialog.vendor_combo.setCurrentText("SeedSigner")
    assert not dialog.edition_combo.isEnabled()
    assert dialog.selected_edition() == "multi"
    dialog.close()
    assert app is QApplication.instance()


def test_shared_ids_require_matching_revision():
    with pytest.raises(ValueError, match="revision"):
        latest.latest_version("trezor_safe_3")
    with pytest.raises(ValueError, match="revision"):
        latest.latest_version("keystone")
    with pytest.raises(ValueError, match="does not match"):
        latest.latest_version("trezor_safe_3", revision="jade")


def test_vendor_order_and_escaped_result_links():
    from bitcoin_usb.signer_models import SignerModels
    from bitcoin_usb.tool_gui import _linkify

    assert SignerModels.brands()[-1] == "Coinkite"
    assert _linkify("<error> https://example.com/?a=1&b=2") == (
        '&lt;error&gt; <a href="https://example.com/?a=1&amp;b=2">https://example.com/?a=1&amp;b=2</a>'
    )
