"""Command line entry point."""

from __future__ import annotations

import argparse
import ipaddress
import logging
import socket

from aiohttp import web

from .asr import DEFAULT_ASR_URL, AsrSettings
from .server import ServerSettings, create_app


def _at_least(minimum: int):
    def parse(value: str) -> int:
        number = int(value)
        if number < minimum:
            raise argparse.ArgumentTypeError(f"must be at least {minimum}")
        return number

    return parse


def add_asr_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--asr-url",
        default=DEFAULT_ASR_URL,
        help="SGLang-Omni realtime transcription URL (default: %(default)s)",
    )
    parser.add_argument(
        "--language",
        help="spoken language, for example English (default: detect)",
    )
    parser.add_argument(
        "--decode-interval-ms",
        type=_at_least(200),
        default=500,
        help="new audio between caption updates (default: %(default)s)",
    )
    parser.add_argument(
        "--silence-ms",
        type=_at_least(200),
        default=500,
        help="pause that ends a caption (default: %(default)s)",
    )


def asr_settings(args: argparse.Namespace) -> AsrSettings:
    return AsrSettings(
        url=args.asr_url,
        language=args.language,
        decode_interval_ms=args.decode_interval_ms,
        silence_ms=args.silence_ms,
    )


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _lan_address() -> str | None:
    """The address other devices would use. Connecting UDP sends no packets."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
        except OSError:
            return None
        return probe.getsockname()[0]


def _public_url(host: str, port: int) -> str | None:
    if _is_loopback(host):
        return None
    address = _lan_address() if host in ("0.0.0.0", "::") else host
    if address is None:
        return None
    if ":" in address:
        address = f"[{address}]"
    return f"http://{address}:{port}"


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="open-live-captions",
        description="Self-hosted live captions for classrooms and events.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="address to listen on; 0.0.0.0 lets other devices view captions "
        "(default: %(default)s)",
    )
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--public-url",
        help="address viewers should open, if it differs from this machine's",
    )
    add_asr_arguments(parser)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    public_url = args.public_url or _public_url(args.host, args.port)
    settings = ServerSettings(
        asr=asr_settings(args),
        public_url=public_url.rstrip("/") if public_url else None,
    )
    local_url = f"http://localhost:{args.port}"
    print(f"\n  Host page (keep private): {local_url}/?key={settings.host_key}")
    viewer_base = settings.public_url or local_url
    print(f"  Viewer link:              {viewer_base}/view?key={settings.view_key}")
    if settings.public_url is None:
        print("  Only this computer can open these. Use --host 0.0.0.0 to share.")
    print(flush=True)

    # The access log would record the keys in the URLs.
    web.run_app(
        create_app(settings),
        host=args.host,
        port=args.port,
        access_log=None,
        print=None,
    )


if __name__ == "__main__":
    main()
