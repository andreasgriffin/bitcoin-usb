"""Offline firmware capability checks for shared signer identities.

A supported operation may still fail because of device state, connectivity, or
vendor metadata. These checks never connect to a device or the internet.
"""

from enum import StrEnum
from typing import Any

from hwilib.devices.bitbox02 import SIMULATOR_PATH as BITBOX02_SIMULATOR_PATH
from hwilib.devices.jade import SIMULATOR_PATH as JADE_SIMULATOR_PATH

from bitcoin_usb.signer_models import SignerModels

from .catalog import SUPPORTED_MODELS


class FirmwareAction(StrEnum):
    INSTALLED_VERSION = "installed_version"
    LATEST_VERSION = "latest_version"
    UPDATE = "update"


# Signer IDs and HWI device types are different namespaces. A type can cover
# several signer models, including revisions detected only after connecting.
HWI_SIGNER_DEVICE_TYPES = {
    **dict.fromkeys(("bitbox02", "bitbox02_nova"), "bitbox02"),
    **dict.fromkeys(("jade", "jade_plus", "jade_core"), "jade"),
    **dict.fromkeys(
        ("trezor_one", "trezor_model_t", "trezor_safe_3", "trezor_safe_5", "trezor_safe_7"),
        "trezor",
    ),
    **dict.fromkeys(("coldcard", "coldcard_mk5", "q"), "coldcard"),
}
INSTALLED_VERSION_TYPES = frozenset(("bitbox02", "coldcard", "digitalbitbox", "jade", "keepkey", "trezor"))
UPDATE_TYPES = frozenset(("bitbox02", "jade", "trezor"))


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
    if action == FirmwareAction.INSTALLED_VERSION:
        return {
            model
            for model, device_type in HWI_SIGNER_DEVICE_TYPES.items()
            if device_type in INSTALLED_VERSION_TYPES
        }
    if action == FirmwareAction.UPDATE:
        return {
            model
            for model, device_type in HWI_SIGNER_DEVICE_TYPES.items()
            if device_type in UPDATE_TYPES and model != "trezor_one"
        }
    raise ValueError(f"Unknown firmware action: {action}")


def usb_update_device_supported(selected_device: dict[str, Any]) -> bool:
    """Check HWI enumeration restrictions shared by the update dialog."""
    vendor = selected_device.get("type")
    model = str(selected_device.get("model", "")).lower()
    path = selected_device.get("path")
    return (
        isinstance(vendor, str)
        and vendor in UPDATE_TYPES
        and selected_device.get("transport", "usb") == "usb"
        and not model.endswith("_simulator")
        and path not in (BITBOX02_SIMULATOR_PATH, JADE_SIMULATOR_PATH)
        and not (isinstance(path, str) and path.startswith("udp:"))
        and not (vendor == "trezor" and model == "trezor_1")
    )
