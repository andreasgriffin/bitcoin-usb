"""Blockstream Jade: full stable OTA images only, over USB serial."""

import json
import re
import time
from functools import partial
from typing import Any

from bitcoin_safe_lib.proxy_info import ProxyInfo
from jadepy import JadeAPI
from jadepy.jade_serial import JadeSerialImpl
from serial.tools import list_ports

from bitcoin_usb.jade_network import jade_http_request

from .core import (
    Downloader,
    Progress,
    UpdatePlan,
    download,
    ensure_single_firmware_device,
    one,
    poll,
    require_upgrade,
    verify_sha256,
    version,
)

HOST = "jadefw.blockstream.com"
BOARDS = {"JADE": "jade", "JADE_V1.1": "jade1.1", "JADE_V2": "jade2.0", "JADE_V2C": "jade2.0c"}


def _ports():
    return [p.device for p in list_ports.comports() if (p.vid, p.pid) in JadeSerialImpl.JADE_DEVICE_IDS]


def _firmware_version(info: dict[str, Any]) -> str:
    return str(info["JADE_VERSION"])


def _identity(info: dict[str, Any]) -> tuple[str, str, str, str]:
    if info.get("JADE_FEATURES") != "SB":
        raise ValueError("Only secure-boot production Jade devices are supported.")
    board = info.get("BOARD_TYPE") or "JADE"
    if board not in BOARDS:
        raise ValueError(f"Unsupported Jade board: {board}")
    mac = info.get("EFUSEMAC")
    if not isinstance(mac, str) or not re.fullmatch(r"[0-9a-fA-F]{12}", mac):
        raise ValueError("Jade did not report a valid hardware identity (EFUSEMAC).")
    return board, info["JADE_CONFIG"].lower(), _firmware_version(info), mac.upper()


def _select_release(index, config, current):
    entries = [r for r in index["stable"]["full"] if r["config"].lower() == config]
    if not entries:
        raise ValueError("No stable firmware matching the current Jade configuration.")

    def release_version(entry):
        return version(entry["version"])

    release = max(entries, key=release_version)
    require_upgrade(current, release["version"])
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", release["filename"]) or release["filename"] in {".", ".."}:
        raise ValueError("Unexpected firmware filename.")
    return release


def prepare(
    path: str, progress: Progress, proxy_info: ProxyInfo | None = None, downloader: Downloader | None = None
) -> UpdatePlan:
    fetch = downloader or download
    paths = ensure_single_firmware_device(_ports(), "potential Jade")
    if one(paths, "potential Jade USB serial device") != path:
        raise RuntimeError("Selected Jade USB port is no longer available.")
    with JadeAPI.create_serial(device=path, timeout=15) as jade:
        info = jade.get_version_info()
    board, config, current, mac = identity = _identity(info)
    root = f"https://{HOST}/bin/{BOARDS[board]}"
    progress("Downloading official Jade release metadata", None)
    release = _select_release(
        json.loads(fetch(root + "/index.json", HOST, proxy_info=proxy_info)), config, current
    )
    target = release["version"]
    progress("Downloading signed Jade firmware", None)
    data = fetch(root + "/" + release["filename"], HOST, proxy_info=proxy_info)
    verify_sha256(data, release["cmphash"])
    if not re.fullmatch(r"[0-9a-fA-F]{64}", release["fwhash"]):
        raise ValueError("Missing final Jade firmware hash.")
    size = int(release["fwsize"])
    if size <= 0:
        raise ValueError("Invalid Jade firmware size.")

    def install(report: Progress) -> None:
        paths = ensure_single_firmware_device(_ports(), "potential Jade")
        if one(paths, "potential Jade USB serial device") != path:
            raise RuntimeError("Jade USB port changed after preparation.")
        with JadeAPI.create_serial(device=path, timeout=180) as jade:
            fresh = jade.get_version_info()
            if _identity(fresh) != identity:
                raise RuntimeError("Jade changed after firmware preparation.")
            chunk = int(fresh["JADE_OTA_MAX_CHUNK"])
            if chunk <= 0:
                raise ValueError("Invalid Jade OTA chunk size.")
            if fresh.get("JADE_STATE") not in {"READY", "UNINIT"}:
                report("Unlock Jade and approve authentication on the device", None)
                network = "testnet" if fresh.get("JADE_NETWORKS") == "TEST" else "mainnet"
                if not jade.auth_user(
                    network,
                    epoch=int(time.time()),
                    http_request_fn=partial(jade_http_request, proxy_info=proxy_info) if proxy_info else None,
                ):
                    raise RuntimeError("Jade authentication was not approved.")

            def uploaded(written, total, _reply):
                report("Uploading Jade firmware", min(99, written * 100 // total) if total else None)

            report("Approve the firmware update on Jade", None)
            if ensure_single_firmware_device(_ports(), "potential Jade") != [path]:
                raise RuntimeError("Jade USB port changed before firmware installation.")
            if (
                jade.ota_update(
                    data,
                    size,
                    chunk,
                    bytes.fromhex(release["fwhash"]),
                    patchlen=None,
                    cb=uploaded,
                    extended_replies=False,
                )
                is not True
            ):
                raise RuntimeError("Jade did not acknowledge firmware installation.")
        report("Waiting for Jade reboot and version verification", None)

        def probe():
            paths = ensure_single_firmware_device(_ports(), "potential Jade")
            if not paths:
                return None
            try:
                with JadeAPI.create_serial(device=paths[0], timeout=3) as jade:
                    info = jade.get_version_info()
            except Exception:
                return None
            result = _identity(info)
            if (result[0], result[1], result[3]) != (board, config, mac):
                raise RuntimeError("A different Jade was detected during firmware verification.")
            return result if result[2] != current else None

        if poll(probe, "Jade installed firmware", progress=report) != (board, config, target, mac):
            raise RuntimeError("Jade reported an unexpected board, configuration or version.")

    return UpdatePlan(
        f"Jade {board} ({config})",
        current,
        target,
        "Official compressed SHA-256; final hash and device secure boot",
        install,
    )
