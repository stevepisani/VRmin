#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Two Desks. The only client payload is a 32-byte random pairing token, inside TLS."""
import argparse
import base64
import contextlib
import hmac
import ipaddress
from pathlib import Path
import os
import re
import secrets
import select
import socket
import ssl
import struct
import subprocess as sp
import sys
import tempfile
from build import APP, OUT, build_mac, verify_quest

PORT = 47621
STATE = Path.home() / "Library/Application Support/TwoDesks"
PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
BIN = OUT / "capture"


def private(addr):
    return any(addr in block for block in PRIVATE)


def allowed(peer, interface):
    address = ipaddress.IPv4Address(peer)
    subnet = interface.network
    return (private(address) and address in subnet and subnet.prefixlen >= 8 and
            address not in (interface.ip, subnet.network_address, subnet.broadcast_address))


def interfaces(output):
    result = {}
    # Require an active physical en interface, not wildcard, public IP, loopback or a VPN.
    for part in re.split(r"(?m)^(?=\w+: flags=)", output):
        if not re.match(r"en\d+: flags=", part) or "status: active" not in part:
            continue
        for ip, mask in re.findall(r"\binet ([\d.]+) netmask (0x[0-9a-fA-F]+)", part):
            iface = ipaddress.IPv4Interface(ip + "/" + str(ipaddress.IPv4Address(int(mask, 16))))
            if private(iface.ip) and any(iface.network.subnet_of(net) for net in PRIVATE):
                result[ip] = iface
    return result


def addresses():
    return interfaces(sp.check_output(["/sbin/ifconfig", "-a"], text=True))


def pair(slot, address):
    found = addresses()
    if not address and len(found) == 1:
        address = next(iter(found))
    if address not in found:
        sys.exit("Specify --ip from these active private addresses: " + ", ".join(found))
    verify_quest()
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if STATE.is_symlink() or STATE.stat().st_uid != os.getuid():
        sys.exit("Unexpected state directory")
    STATE.chmod(0o700)
    with tempfile.TemporaryDirectory(dir=STATE) as temp:
        folder = Path(temp)
        key, cert = folder / "key", folder / "cert"
        sp.run(["/usr/bin/openssl", "req", "-x509", "-nodes", "-newkey", "rsa:3072", "-days", "30",
                "-sha256", "-subj", "/CN=TwoDesks", "-keyout", str(key), "-out", str(cert)], check=True)
        token = secrets.token_bytes(32)
        der = ssl.PEM_cert_to_DER_cert(cert.read_text())
        record = (address.encode() + b"\n" + base64.b64encode(der) + b"\n" +
                  base64.b64encode(token) + b"\n")
        # No secrets in command arguments, shared storage, broadcasts, logs or repository.
        path = "files/desk" + slot
        cmd = ("run-as " + APP + " sh -c 'umask 077; mkdir -p files && cat > " +
               path + ".tmp && mv " + path + ".tmp " + path + "'")
        sp.run(["adb", "-d", "shell", "-T", cmd], input=record, check=True)
        (folder / "token").write_bytes(token)
        (folder / "ip").write_text(address)
        for name in ("key", "cert", "token", "ip"):
            os.replace(folder / name, STATE / name)
        print("Paired slot", slot, "at", address, "by USB. Start the host with python3 host.py serve.")


def authenticate(stream, token):
    if len(token) != 32:
        return False
    received = bytearray()
    while len(received) < 32:
        piece = stream.recv(32 - len(received))
        if not piece:
            return False
        received.extend(piece)
    return hmac.compare_digest(received, token)


def read_exact(pipe, count):
    result = bytearray()
    while len(result) < count:
        chunk = pipe.read(count - len(result))
        if not chunk:
            raise EOFError
        result.extend(chunk)
    return bytes(result)


def read_frame(pipe):
    header = read_exact(pipe, 4)
    n, = struct.unpack(">I", header)
    if not 11 <= n <= 4194304:
        raise ValueError("Invalid local encoder packet size")
    payload = read_exact(pipe, n)
    if payload[0] != 7 or payload[1] not in (0, 1) or payload[6:10] != b"\0\0\0\1":
        raise ValueError("Expected desktop H.264")
    return header + payload


def send_video(stream):
    # Start a clean encoder on every authenticated session so each begins with an IDR.
    # The capture child receives no socket, input or client data.
    with sp.Popen([str(BIN)], stdin=sp.DEVNULL, stdout=sp.PIPE, close_fds=True, bufsize=0) as child:
        try:
            while True:
                readable, _, _ = select.select([stream, child.stdout], [], [], 1)
                if stream in readable or stream.pending():
                    # Any further client application data or EOF closes the session.
                    return
                if child.stdout in readable:
                    try:
                        stream.sendall(read_frame(child.stdout))
                    except EOFError:
                        raise SystemExit("Capture ended. Check screen recording permission and restart the host.")
                else:
                    # Signal that a perfectly still desktop is still connected.
                    stream.sendall(b"\x00" * 4)
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(2)
                except sp.TimeoutExpired:
                    child.kill()


def serve():
    ip = (STATE / "ip").read_text().strip()
    if ip not in addresses():
        sys.exit("Address changed or LAN unavailable. Pair again.")
    token = (STATE / "token").read_bytes()
    if len(token) != 32:
        sys.exit("Invalid credentials. Pair again.")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_3
    tls.load_cert_chain(STATE / "cert", STATE / "key")
    if not BIN.exists():
        build_mac()
    sp.run([str(BIN), "--permission"], check=True)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((ip, PORT))
        listener.listen(2)
        print("Waiting on", ip, PORT, "for one paired headset. Ctrl-C to stop.", flush=True)
        while True:
            raw, (peer, _) = listener.accept()
            with raw:
                iface = addresses().get(ip)
                if not iface or not allowed(peer, iface):
                    continue
                raw.settimeout(4)
                raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                try:
                    with tls.wrap_socket(raw, server_side=True) as conn:
                        if not authenticate(conn, token):
                            continue
                        print("Paired headset connected. Main display live.", flush=True)
                        send_video(conn)
                except OSError as err:
                    print("Connection ended:", type(err).__name__, file=sys.stderr)


def main():
    os.umask(0o077)
    print("Two Desks | Modified build | Based on VRmin by thevermin | https://github.com/thevermin/vrmin")
    if not ssl.HAS_TLSv1_3:
        sys.exit("Use a Python 3 build with TLS 1.3 support.")
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    pairing = sub.add_parser("pair")
    pairing.add_argument("slot", choices=("1", "2"))
    pairing.add_argument("--ip")
    sub.add_parser("serve")
    sub.add_parser("revoke")
    args = parser.parse_args()
    if args.mode == "pair":
        pair(args.slot, args.ip)
    elif args.mode == "revoke":
        for name in ("key", "cert", "token", "ip"):
            with contextlib.suppress(FileNotFoundError):
                (STATE / name).unlink()
        print("Local credentials removed. Stop any running host with Ctrl-C.")
    elif not (STATE / "ip").exists():
        sys.exit("Pair this Mac first.")
    else:
        serve()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")
