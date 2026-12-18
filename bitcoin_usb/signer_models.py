"""Shared, stable signer identities used by bitcoin-usb and Bitcoin Safe.

Firmware revision IDs identify vendor release streams and are not signer IDs.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FirmwareRevision:
    name: str
    id: str


@dataclass(frozen=True)
class SignerModel:
    id: str
    brand_name: str
    display_name: str
    revisions: tuple[FirmwareRevision, ...] = ()
    # A broad model such as Keystone requires choosing a supported generation.
    require_revision: bool = False


def _model(id: str, brand: str, name: str, revision: str) -> SignerModel:
    return SignerModel(id, brand, name, (FirmwareRevision(name, revision),))


class SignerModels:
    bitbox02 = _model("bitbox02", "Shift Crypto", "BitBox02", "bitbox02")
    bitbox02_nova = _model("bitbox02_nova", "Shift Crypto", "BitBox02 Nova", "bitbox02-nova")
    jade = SignerModel(
        "jade",
        "Blockstream",
        "Jade",
        (
            FirmwareRevision("Jade 1.0", "jade"),
            FirmwareRevision("Jade 1.1", "jade-1.1"),
        ),
    )
    jade_plus = _model("jade_plus", "Blockstream", "Jade Plus", "jade-plus")
    jade_core = _model("jade_core", "Blockstream", "Jade Core", "jade-2.0c")
    metrovault = _model("metrovault", "MetroVault", "MetroVault", "metrovault")
    passport = _model("passport", "Foundation", "Passport Core", "passport-core")
    passport_prime = _model("passport_prime", "Foundation", "Passport Prime", "passport-prime")
    keystone = SignerModel(
        "keystone", "Keystone", "Keystone", (FirmwareRevision("Keystone 3", "keystone-3"),), True
    )
    trezor5 = _model("trezor_safe_5", "Trezor", "Safe 5", "trezor-safe-5")
    trezor3 = SignerModel(
        "trezor_safe_3",
        "Trezor",
        "Safe 3",
        (
            FirmwareRevision("Revision A (T2B1)", "trezor-safe-3-rev-a"),
            FirmwareRevision("Revision B (T3B1)", "trezor-safe-3-rev-b"),
        ),
    )
    trezor7 = _model("trezor_safe_7", "Trezor", "Safe 7", "trezor-safe-7")
    trezor_one = _model("trezor_one", "Trezor", "Model One", "trezor-one")
    trezor_t = _model("trezor_model_t", "Trezor", "Model T", "trezor-model-t")
    ledger = _model("ledger", "Ledger", "Nano S", "ledger-nano-s")
    ledger_nano_s_plus = _model("ledger_nano_s_plus", "Ledger", "Nano S Plus", "ledger-nano-s-plus")
    ledger_flex = _model("ledger_flex", "Ledger", "Flex", "ledger-flex")
    ledger_x = _model("ledger_x", "Ledger", "X", "ledger-nano-x")
    specterdiy = _model("specterdiy", "Specter", "Specter-DIY", "specter-diy")
    seedsigner = _model("seedsigner", "SeedSigner", "SeedSigner", "seedsigner")
    goldfish = _model("goldfish", "Goldfish", "Goldfish", "goldfish")
    krux_diy = _model("krux", "Krux", "Krux DIY", "krux")
    keycard_shell = _model("keycard_shell", "Keycard", "Shell", "keycard-shell")
    coldcard = _model("coldcard", "Coinkite", "Coldcard-Mk4", "coldcard-mk4-mk5")
    coldcard_mk5 = _model("coldcard_mk5", "Coinkite", "Coldcard-Mk5", "coldcard-mk4-mk5")
    q = _model("q", "Coinkite", "Q", "coldcard-q")

    @classmethod
    def as_list(cls) -> list[SignerModel]:
        return [item for item in vars(cls).values() if isinstance(item, SignerModel)]

    @classmethod
    def from_id(cls, model_id: str) -> SignerModel | None:
        return next((model for model in cls.as_list() if model.id == model_id), None)

    @classmethod
    def brands(cls) -> list[str]:
        return list(dict.fromkeys(model.brand_name for model in cls.as_list() if model.revisions))
