# SPDX-License-Identifier: GPL-3.0-only
"""Connect two real JVM clients to two local TLS servers using synthetic video packets."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Barrier, Event
import secrets
import socket
import ssl
import struct
import subprocess
import tempfile
from host import authenticate, read_frame
from build import OUT

both = Barrier(2, timeout=8)
left_offline = Event()


def fixture(folder, slot):
    cert, key = folder / f"{slot}.crt", folder / f"{slot}.key"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-nodes",
                    "-subj", f"/CN=Desk{slot}", "-days", "1", "-keyout", str(key), "-out", str(cert)],
                   check=True, stderr=subprocess.PIPE)
    (folder / f"{slot}.der").write_bytes(ssl.PEM_cert_to_DER_cert(cert.read_text()))
    token = secrets.token_bytes(32)
    (folder / f"{slot}.token").write_bytes(token)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(cert, key)
    listener = socket.socket()
    listener.settimeout(15)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    return listener, ctx, token, slot


def send(listener, ctx, token, slot):
    def session():
        raw, _ = listener.accept()
        raw.settimeout(8)
        return ctx.wrap_socket(raw, server_side=True)

    def packet(key):
        payload = struct.pack(">BBHH", 7, key, 1280, 720) + b"\0\0\0\1" + bytes([0x65, slot])
        return read_frame(BytesIO(struct.pack(">I", len(payload)) + payload))

    with listener:
        if slot == 1:
            try:
                with session() as stream:
                    assert not stream.recv(1), "Client sent data before pin verification"
            except ssl.SSLError:
                pass
            with session() as stream:
                assert not authenticate(stream, token), "Wrong token accepted"
        with session() as stream:
            assert authenticate(stream, token)
            both.wait()
            stream.sendall(b"\0"*4 + packet(1))
            if slot == 2:
                assert left_offline.wait(5)
                stream.sendall(packet(0))
        if slot == 1:
            left_offline.set()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=2) as pool:
        pair = [fixture(Path(tmp), slot) for slot in (1,2)]
        ports = [str(x[0].getsockname()[1]) for x in pair]
        workers = [pool.submit(send, *x) for x in pair]
        subprocess.run(["java", "-cp", str(OUT / "test"), "org.questvrbridge.client.SessionTest", *ports],
                       cwd=tmp, check=True, timeout=28)
        for task in workers:
            task.result()
