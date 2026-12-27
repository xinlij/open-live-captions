import asyncio
import hashlib
import ssl

import aiohttp
import pytest
from aiohttp.test_utils import TestServer

from open_live_captions.server import ServerSettings, create_app
from open_live_captions.tls import TlsError, load_certificate, self_signed


async def test_self_signed_certificate_serves_https_and_wss():
    context, fingerprint = self_signed(["127.0.0.1", "localhost"])
    server = TestServer(create_app(ServerSettings(view_key="view")), scheme="https")
    await server.start_server(ssl=context)
    # Pinning the printed fingerprint proves it belongs to this certificate.
    pin = aiohttp.Fingerprint(bytes.fromhex(fingerprint.replace(":", "")))
    try:
        async with aiohttp.ClientSession() as http:
            async with http.get(server.make_url("/view"), ssl=pin) as response:
                assert response.status == 200
            async with http.ws_connect(
                server.make_url("/ws/view?key=view"), ssl=pin
            ) as ws:
                assert (await ws.receive_json())["type"] == "snapshot"
            with pytest.raises(aiohttp.ClientConnectorCertificateError):
                await http.get(server.make_url("/view"))
    finally:
        await server.close()


async def test_certificate_covers_the_requested_names():
    context, fingerprint = self_signed(["127.0.0.1", "localhost"])
    server = TestServer(create_app(ServerSettings()), scheme="https")
    await server.start_server(ssl=context)
    try:
        # Blocking, so it cannot share a thread with the server.
        address = (server.host, server.port)
        pem = await asyncio.to_thread(ssl.get_server_certificate, address)
        der = ssl.PEM_cert_to_DER_cert(pem)
        assert hashlib.sha256(der).digest().hex(":").upper() == fingerprint
        trusting = ssl.create_default_context(cadata=pem)
        async with aiohttp.ClientSession() as http:
            async with http.get(server.make_url("/view"), ssl=trusting) as response:
                assert response.status == 200
    finally:
        await server.close()


def test_missing_certificate_is_reported(tmp_path):
    with pytest.raises(TlsError):
        load_certificate(tmp_path / "missing.pem")
