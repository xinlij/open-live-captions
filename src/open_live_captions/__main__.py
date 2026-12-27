"""Command line entry point."""

from __future__ import annotations

import argparse
import ipaddress
import logging
import socket
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web

from .asr import DEFAULT_ASR_URL, AsrSettings
from .server import ServerSettings, create_app
from .tls import TlsError, load_certificate, self_signed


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


def _public_url(scheme: str, host: str, port: int) -> str | None:
    if _is_loopback(host):
        return None
    address = _lan_address() if host in ("0.0.0.0", "::") else host
    if address is None:
        return None
    if ":" in address:
        address = f"[{address}]"
    return f"{scheme}://{address}:{port}"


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
    tls = parser.add_mutually_exclusive_group()
    tls.add_argument(
        "--https",
        action="store_true",
        help="encrypt with a temporary self-signed certificate; "
        "browsers show a warning",
    )
    tls.add_argument(
        "--tls-cert", type=Path, help="encrypt with this certificate (PEM)"
    )
    parser.add_argument(
        "--tls-key", type=Path, help="private key, if --tls-cert does not contain it"
    )
    add_asr_arguments(parser)
    args = parser.parse_args()
    if args.tls_key and not args.tls_cert:
        parser.error("--tls-key needs --tls-cert")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    scheme = "https" if args.https or args.tls_cert else "http"
    public_url = args.public_url or _public_url(scheme, args.host, args.port)
    tls_context = fingerprint = None
    try:
        if args.https:
            names = {"localhost", "127.0.0.1", urlsplit(public_url or "").hostname}
            tls_context, fingerprint = self_signed(sorted(names - {None}))
        elif args.tls_cert:
            tls_context = load_certificate(args.tls_cert, args.tls_key)
    except TlsError as exc:
        parser.exit(1, f"error: {exc}\n")
    settings = ServerSettings(
        asr=asr_settings(args),
        public_url=public_url.rstrip("/") if public_url else None,
    )
    local_url = f"{scheme}://localhost:{args.port}"
    host_link = f"{local_url}/?key={settings.host_key}"
    if args.tls_cert:  # a real certificate does not cover localhost
        host_link = settings.link("host") or host_link
    view_link = settings.link("view") or f"{local_url}/view?key={settings.view_key}"
    print(f"\n  Host page (keep private): {host_link}")
    print(f"  Viewer link:              {view_link}")
    if settings.public_url is None:
        print("  Only this computer can open these. Use --host 0.0.0.0 to share.")
    if fingerprint:
        print("  Browsers will warn about the self-signed certificate. Its SHA-256 is")
        print(f"  {fingerprint}")
    print(flush=True)

    # The access log would record the keys in the URLs.
    web.run_app(
        create_app(settings),
        host=args.host,
        port=args.port,
        ssl_context=tls_context,
        access_log=None,
        print=None,
    )


if __name__ == "__main__":
    main()
