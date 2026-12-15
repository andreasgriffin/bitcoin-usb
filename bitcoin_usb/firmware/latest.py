"""Look up vendor-published firmware releases without connecting a device.

The result is informational, not a recommendation to install an image. Release
availability can depend on the exact model, edition and installed version.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from bitcoin_safe_lib.proxy_info import ProxyInfo

from bitcoin_usb.signer_models import SignerModels

from .core import Downloader, download, version


@dataclass(frozen=True)
class LatestFirmware:
    version: str
    source_url: str


# Keys are explicit so that callers cannot accidentally mix hardware or editions.
GITHUB_MODELS = {
    "passport-core": "Foundation-Devices/passport2",
    "passport-prime": "Foundation-Devices/KeyOS-Releases",
    "keystone-3": "KeystoneHQ/keystone3-firmware",
    "specter-diy": "cryptoadvance/specter-diy",
    "seedsigner": "SeedSigner/seedsigner",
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


def trezor_release(releases: list[dict[str, Any]], bitcoin_only: bool) -> tuple[dict[str, Any], str]:
    key = "url_bitcoinonly" if bitcoin_only else "url"
    candidates = [r for r in releases if key in r and len(r.get("version", [])) == 3]
    if not candidates:
        raise RuntimeError("No compatible official firmware release found.")
    release = max(candidates, key=lambda entry: version(".".join(map(str, entry["version"]))))
    target = ".".join(map(str, release["version"]))
    return release, target


def jade_release(index: dict[str, Any], config: str) -> dict[str, Any]:
    entries = [r for r in index["stable"]["full"] if r["config"].lower() == config.lower()]
    if not entries:
        raise ValueError("No stable firmware matching the current Jade configuration.")
    return max(entries, key=lambda entry: version(entry["version"]))


def bitbox_release(releases: list[dict[str, Any]], edition: str, product: str) -> tuple[str, str, Any]:
    repository = "BitBoxSwiss/bitbox02-firmware"
    candidates = []
    for release in releases:
        if release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name", "")
        match = re.fullmatch(r"firmware/v([0-9]+\.[0-9]+\.[0-9]+)", tag)
        if not match:
            continue
        target = match.group(1)
        name = f"firmware-{product}-{edition}.v{target}.signed.bin"
        url = f"https://github.com/{repository}/releases/download/{tag}/{name}"
        for asset in release.get("assets", []):
            if asset.get("name") == name:
                candidates.append((version(target), target, url, asset.get("digest")))
    if not candidates:
        raise RuntimeError("No official stable BitBox02 firmware release found for this edition.")
    _, target, url, digest = max(candidates, key=lambda candidate: candidate[0])
    return target, url, digest


class _Headings(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.level = 0
        self.parts: list[str] = []
        self.headings: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"h2", "h3"}:
            self.level = 1
            self.parts = []
        elif self.level:
            self.level += 1

    def handle_endtag(self, tag: str) -> None:
        if self.level:
            self.level -= 1
            if not self.level:
                self.headings.append(" ".join("".join(self.parts).split()))

    def handle_data(self, data: str) -> None:
        if self.level:
            self.parts.append(data)


def _coldcard_version(data: bytes, model: str) -> str:
    parser = _Headings()
    parser.feed(data.decode("utf-8"))
    expected = {"coldcard-mk4-mk5": "COLDCARD Mk5/Mk4", "coldcard-q": "COLDCARD Q"}[model]
    for heading, following in zip(parser.headings, parser.headings[1:], strict=False):
        if heading == expected:
            match = re.match(r"Current version:\s*([0-9]+\.[0-9]+\.[0-9]+Q?)(?:\s|$)", following)
            if match and (match.group(1).endswith("Q") == (model == "coldcard-q")):
                return match.group(1)
    raise RuntimeError("Could not find the current firmware on the COLDCARD downloads page.")


def _github_release(releases: list[dict[str, Any]], predicate: Callable[[dict[str, Any]], bool]) -> str:
    candidates = []
    for release in releases:
        if release.get("draft") or release.get("prerelease") or not predicate(release):
            continue
        tag = release.get("tag_name", "")
        match = re.fullmatch(r"v?([0-9]+\.[0-9]+\.[0-9]+)", tag)
        if match:
            candidates.append(match.group(1))
    if not candidates:
        raise RuntimeError("No matching stable firmware release found.")
    return max(candidates, key=version)


def _latest_for_revision(
    model: str,
    edition: str = "multi",
    proxy_info: ProxyInfo | None = None,
    downloader: Downloader | None = None,
) -> LatestFirmware:
    """Return the latest advertised version for an explicit model and edition.

    Editions: BitBox/Trezor: 'multi' or 'bitcoin-only'; Jade: its exact
    configuration (e.g. 'noradio' or 'ble'); Keycard Shell: 'multi' or
    'bitcoin-only'. Other devices use the default edition.
    """
    if model in MANUAL_MODELS:
        raise ValueError(
            "Ledger firmware versions must be checked in Ledger Wallet or its release notes: "
            "https://support.ledger.com/article/4404389344913-zd"
        )
    fetch = downloader or download
    if model in GITHUB_MODELS:
        repo = GITHUB_MODELS[model]
        url = f"https://api.github.com/repos/{repo}/releases?per_page=100"
        releases = json.loads(fetch(url, "api.github.com", proxy_info=proxy_info))
        if model == "keycard-shell":
            if edition not in {"multi", "bitcoin-only"}:
                raise ValueError("Unsupported Keycard Shell edition.")
            suffix = "-btc-only.bin" if edition == "bitcoin-only" else ".bin"

            def matches(release: dict[str, Any]) -> bool:
                return any(
                    re.fullmatch(r"shellos-\d+-\d+\.\d+\.\d+" + re.escape(suffix), asset.get("name", ""))
                    for asset in release.get("assets", [])
                )
        elif model == "keystone-3":
            if edition not in {"multi", "bitcoin-only", "cypherpunk"}:
                raise ValueError("Unsupported Keystone firmware edition.")
            labels = {"multi": "Web3", "bitcoin-only": "BTC Only", "cypherpunk": "Cypherpunk"}

            def matches(release: dict[str, Any]) -> bool:
                # Only trust releases that publish a checksum for the requested edition.
                body = release.get("body") or ""
                section = body.split("Firmware SHA-256 Checksum", 1)
                return len(section) == 2 and bool(
                    re.search(
                        r"\*\*\s*"
                        + re.escape(labels[edition])
                        + r"\s*:?\s*\*\*\s*:?\s*`{1,3}(?:text\s*)?[0-9a-fA-F]{64}",
                        section[1],
                        re.IGNORECASE,
                    )
                )
        else:

            def matches(release: dict[str, Any]) -> bool:
                return True

        return LatestFirmware(_github_release(releases, matches), f"https://github.com/{repo}/releases")
    if model in TREZOR_MODELS:
        if edition not in {"multi", "bitcoin-only"}:
            raise ValueError("Unsupported Trezor firmware edition.")
        url = f"https://data.trezor.io/firmware/{TREZOR_MODELS[model]}/releases.json"
        releases = json.loads(fetch(url, "data.trezor.io", proxy_info=proxy_info))
        return LatestFirmware(trezor_release(releases, edition == "bitcoin-only")[1], url)
    if model in JADE_BOARDS:
        if edition == "multi":
            raise ValueError("Jade requires its exact firmware configuration, such as 'noradio' or 'ble'.")
        url = f"https://jadefw.blockstream.com/bin/{JADE_BOARDS[model]}/index.json"
        index = json.loads(fetch(url, "jadefw.blockstream.com", proxy_info=proxy_info))
        return LatestFirmware(jade_release(index, edition)["version"], url)
    if model in BITBOX_MODELS:
        if edition not in {"multi", "bitcoin-only"}:
            raise ValueError("Unsupported BitBox firmware edition.")
        url = "https://api.github.com/repos/BitBoxSwiss/bitbox02-firmware/releases?per_page=100"
        releases = json.loads(fetch(url, "api.github.com", proxy_info=proxy_info))
        target, _, _ = bitbox_release(
            releases, "btconly" if edition == "bitcoin-only" else "multi", BITBOX_MODELS[model]
        )
        return LatestFirmware(target, "https://github.com/BitBoxSwiss/bitbox02-firmware/releases")
    if model in {"coldcard-mk4-mk5", "coldcard-q"}:
        url = "https://coldcard.com/downloads"
        return LatestFirmware(
            _coldcard_version(fetch(url, "coldcard.com", proxy_info=proxy_info), model), url
        )
    raise ValueError(f"Firmware lookup is not supported for model: {model}")


def latest_version(
    model_id: str,
    edition: str = "multi",
    proxy_info: ProxyInfo | None = None,
    downloader: Downloader | None = None,
    revision: str | None = None,
) -> LatestFirmware:
    """Look up firmware using a shared signer ID and, when needed, a revision ID."""
    model = SignerModels.from_id(model_id)
    if model is None or not model.revisions:
        raise ValueError(f"Firmware lookup is not supported for model: {model_id}")
    if revision is None:
        if model.require_revision or len(model.revisions) != 1:
            raise ValueError("Select the exact firmware hardware revision.")
        revision = model.revisions[0].id
    if revision not in {item.id for item in model.revisions}:
        raise ValueError(f"Firmware revision {revision} does not match {model_id}.")
    return _latest_for_revision(revision, edition, proxy_info, downloader)
