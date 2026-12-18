"""Firmware release streams and supported editions."""

# Keys are explicit so that callers cannot accidentally mix hardware or editions.
GITHUB_MODELS = {
    "passport-core": "Foundation-Devices/passport2",
    "passport-prime": "Foundation-Devices/KeyOS-Releases",
    "keystone-3": "KeystoneHQ/keystone3-firmware",
    "specter-diy": "cryptoadvance/specter-diy",
    "seedsigner": "SeedSigner/seedsigner",
    "goldfish": "getAlby/goldfish",
    "krux": "selfcustody/krux",
    "metrovault": "gorunjinian/MetroVault",
    "keycard-shell": "keycard-tech/keycard-shell",
}
TREZOR_MODELS = {
    "trezor-one": "t1b1",
    "trezor-model-t": "t2t1",
    "trezor-safe-3-rev-a": "t2b1",
    "trezor-safe-3-rev-b": "t3b1",
    "trezor-safe-5": "t3t1",
    "trezor-safe-7": "t3w1",
}
JADE_BOARDS = {"jade": "jade", "jade-1.1": "jade1.1", "jade-plus": "jade2.0", "jade-2.0c": "jade2.0c"}
BITBOX_MODELS = {"bitbox02": "bitbox02", "bitbox02-nova": "bitbox02nova"}
EDITION_OPTIONS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(TREZOR_MODELS, ("multi", "bitcoin-only")),
    **dict.fromkeys(BITBOX_MODELS, ("multi", "bitcoin-only")),
    **dict.fromkeys(JADE_BOARDS, ("noradio", "ble")),
    "keycard-shell": ("multi", "bitcoin-only"),
    "keystone-3": ("multi", "bitcoin-only", "cypherpunk"),
}
MANUAL_MODELS = ("ledger-nano-s", "ledger-nano-s-plus", "ledger-nano-x", "ledger-flex")
SUPPORTED_MODELS = (
    tuple(GITHUB_MODELS)
    + tuple(TREZOR_MODELS)
    + tuple(JADE_BOARDS)
    + tuple(BITBOX_MODELS)
    + (
        "coldcard-mk4-mk5",
        "coldcard-q",
    )
)
