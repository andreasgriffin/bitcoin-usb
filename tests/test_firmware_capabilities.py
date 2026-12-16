"""Firmware action support can be queried without a device or network."""

from typing import cast

import pytest

from bitcoin_usb.firmware import dialog, version
from bitcoin_usb.firmware.capabilities import (
    INSTALLED_VERSION_TYPES,
    UPDATE_TYPES,
    FirmwareAction,
    supported_model_ids,
)
from bitcoin_usb.signer_models import SignerModels


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (
            FirmwareAction.UPDATE,
            {
                "bitbox02",
                "bitbox02_nova",
                "jade",
                "jade_core",
                "jade_plus",
                "trezor_model_t",
                "trezor_safe_3",
                "trezor_safe_5",
                "trezor_safe_7",
            },
        ),
        (
            FirmwareAction.INSTALLED_VERSION,
            {
                "bitbox02",
                "bitbox02_nova",
                "coldcard",
                "coldcard_mk5",
                "jade",
                "jade_core",
                "jade_plus",
                "q",
                "trezor_model_t",
                "trezor_one",
                "trezor_safe_3",
                "trezor_safe_5",
                "trezor_safe_7",
            },
        ),
        (
            FirmwareAction.LATEST_VERSION,
            {
                "bitbox02",
                "bitbox02_nova",
                "coldcard",
                "coldcard_mk5",
                "jade",
                "jade_core",
                "jade_plus",
                "keycard_shell",
                "keystone",
                "krux",
                "metrovault",
                "passport",
                "passport_prime",
                "q",
                "seedsigner",
                "specterdiy",
                "trezor_model_t",
                "trezor_one",
                "trezor_safe_3",
                "trezor_safe_5",
                "trezor_safe_7",
            },
        ),
    ],
)
def test_supported_models(action: FirmwareAction, expected: set[str]) -> None:
    assert supported_model_ids(action) == expected
    assert all(SignerModels.from_id(model_id) is not None for model_id in expected)


def test_usb_support_does_not_require_a_revision_or_edition() -> None:
    assert SignerModels.bitbox02.id in supported_model_ids(FirmwareAction.UPDATE)
    assert SignerModels.trezor3.id in supported_model_ids(FirmwareAction.UPDATE)
    assert SignerModels.trezor_one.id not in supported_model_ids(FirmwareAction.UPDATE)


def test_capability_registries_match_implementations() -> None:
    assert INSTALLED_VERSION_TYPES == version.READERS.keys()
    assert UPDATE_TYPES == dialog.UPDATERS.keys()


def test_invalid_action_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown firmware action"):
        supported_model_ids(cast(FirmwareAction, "invalid"))
