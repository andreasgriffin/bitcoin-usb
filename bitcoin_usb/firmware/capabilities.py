"""Offline firmware capability checks for shared signer identities.

A supported operation may still fail because of device state, connectivity, or
vendor metadata. These checks never connect to a device or the internet.
"""

from enum import StrEnum

from bitcoin_usb.signer_models import SignerModels

from .catalog import SUPPORTED_MODELS


class FirmwareAction(StrEnum):
    INSTALLED_VERSION = "installed_version"
    LATEST_VERSION = "latest_version"
    UPDATE = "update"


def supported_model_ids(action: FirmwareAction) -> set[str]:
    """Return signer IDs for which an operation is implemented.

    A model is included if at least one of its revisions is supported. A
    particular revision, edition, or connected device can still be incompatible.
    """
    if action == FirmwareAction.LATEST_VERSION:
        return {
            model.id
            for model in SignerModels.as_list()
            if any(revision.id in SUPPORTED_MODELS for revision in model.revisions)
        }

    update_models = {
        SignerModels.bitbox02.id,
        SignerModels.bitbox02_nova.id,
        SignerModels.jade.id,
        SignerModels.jade_plus.id,
        SignerModels.jade_core.id,
        SignerModels.trezor_t.id,
        SignerModels.trezor3.id,
        SignerModels.trezor5.id,
        SignerModels.trezor7.id,
    }
    if action == FirmwareAction.UPDATE:
        return update_models
    if action == FirmwareAction.INSTALLED_VERSION:
        return update_models | {
            SignerModels.trezor_one.id,
            SignerModels.coldcard.id,
            SignerModels.coldcard_mk5.id,
            SignerModels.q.id,
        }
    raise ValueError(f"Unknown firmware action: {action}")
