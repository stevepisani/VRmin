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
import threading
import signal
from picker import MAX_WINDOWS, choose
from build import APP, OUT, build_mac, verify_quest

PORT = 47621
STATE = Path.home() / "Library/Application Support/TwoDesksWindows"
WINDOWS = STATE / "panels"
DESKTOP = STATE / "desktop"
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


def select_address(address):
    found = addresses()
    if not address and len(found) == 1:
        address = next(iter(found))
    if address not in found:
        sys.exit("Specify --ip from these active private addresses: " + ", ".join(found))
    return address


def pairing_record(ip, der, tokens, single):
    if len(set(tokens)) != len(tokens) or any(len(t) != 32 for t in tokens):
        raise ValueError("Invalid pairing data")
    if not (1 <= len(tokens) <= (MAX_WINDOWS if single else 1)):
        raise ValueError("Invalid panel count")
    fields = [b"1", ip.encode(), str(len(tokens)).encode()] if single else [ip.encode()]
    fields.extend(base64.b64encode(item) for item in (der, *tokens))
    return b"\n".join(fields) + b"\n"


def write_viewer(slot, record):
    # run-as is limited to the separate debug viewer. No pairing material in arguments.
    if slot not in ("single", "1", "2"):
        raise ValueError("Invalid slot")
    path = "files/single" if slot == "single" else "files/desk" + slot
    clear = "files/desk1 files/desk2" if slot == "single" else "files/single"
    sh = ("run-as " + APP + " sh -c 'umask 077; mkdir -p files && cat > " +
          path + ".tmp && mv " + path + ".tmp " + path + " && rm -f " + clear + "'")
    sp.run(["adb", "-d", "shell", "am", "force-stop", APP], check=True)
    sp.run(["adb", "-d", "shell", "-T", sh], input=record, check=True)


def pair(slot, address, count=1):
    verify_quest()
    address = select_address(address)
    single = slot == "single"
    folder = WINDOWS if single else DESKTOP
    for d in (STATE, folder):
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        if d.is_symlink() or d.stat().st_uid != os.getuid():
            sys.exit("Unexpected pairing directory")
        d.chmod(0o700)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        staging = Path(temp)
        key, cert = staging / "key", staging / "cert"
        sp.run(["/usr/bin/openssl", "req", "-x509", "-nodes", "-newkey", "rsa:3072", "-days", "30",
                "-sha256", "-subj", "/CN=TwoDesks", "-keyout", str(key), "-out", str(cert)], check=True)
        der = ssl.PEM_cert_to_DER_cert(cert.read_text())
        tokens = [secrets.token_bytes(32) for _ in range(count)]
        record = pairing_record(address, der, tokens, single)
        (staging / "tokens").write_bytes(b"".join(tokens))
        (staging / "ip").write_text(address)
        write_viewer(slot, record)
        for name in ("key", "cert", "tokens", "ip"):
            os.replace(staging / name, folder / name)
        print("USB pairing complete. Unplug USB and open Two Desks Windows on the headset.")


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


class CaptureEnded(Exception):
    """A window disappeared or capture failed. Do not auto-select a replacement."""


def send_video(stream, command, stop):
    # Each authenticated connection starts its own encoder with an IDR. No shell,
    # client file descriptor, input messages or titles reach the capture program.
    with sp.Popen(command, stdin=sp.DEVNULL, stdout=sp.PIPE, close_fds=True, bufsize=0) as child:
        try:
            while not stop.is_set():
                readable, _, _ = select.select([stream, child.stdout], [], [], 1)
                if stream in readable or stream.pending() or stop.is_set():
                    return
                if child.stdout in readable:
                    try:
                        packet = read_frame(child.stdout)
                    except (EOFError, ValueError) as exc:
                        raise CaptureEnded from exc
                    if not stop.is_set():
                        stream.sendall(packet)
                else:
                    stream.sendall(b"\x00" * 4)  # keepalive for an unchanged window
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(2)
                except sp.TimeoutExpired:
                    child.kill()


def load_keys(folder):
    if not (folder / "ip").exists():
        sys.exit("Pair the headset for this mode first.")
    ip = select_address((folder / "ip").read_text().strip())
    raw = (folder / "tokens").read_bytes()
    tokens = [raw[i:i+32] for i in range(0, len(raw), 32)]
    if not raw or len(raw) % 32 or len(set(tokens)) != len(tokens) or len(tokens) > MAX_WINDOWS:
        sys.exit("Invalid credentials. Pair again.")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_3
    tls.load_cert_chain(folder / "cert", folder / "key")
    return ip, tls, tokens


class Channel(threading.Thread):
    """Only one receiving headset on each independently authenticated port."""
    def __init__(self, ip, tls, token, index, command):
        super().__init__(name=f"panel-{index+1}")
        self.ip, self.tls, self.token = ip, tls, token
        self.port = PORT + index
        self.command = command
        self.stop = threading.Event()
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.bind((ip, self.port))
            self.listener.settimeout(0.4)
            self.listener.listen(2)
        except BaseException:
            self.listener.close()
            raise

    def handle(self, raw, peer):
        iface = addresses().get(self.ip)
        if not iface or not allowed(peer, iface):
            return
        raw.settimeout(4)
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with self.tls.wrap_socket(raw, server_side=True) as conn:
            if authenticate(conn, self.token) and not self.stop.is_set():
                print(f"{self.name} connected", flush=True)
                send_video(conn, self.command, self.stop)

    def run(self):
        with self.listener:
            while not self.stop.is_set():
                try:
                    raw, (peer, _) = self.listener.accept()
                except socket.timeout:
                    continue
                try:
                    with raw:
                        self.handle(raw, peer)
                except CaptureEnded:
                    print(f"{self.name} stopped. Check window or capture permission and reselect.", flush=True)
                    return
                except OSError as err:
                    if not self.stop.is_set():
                        print(f"{self.name} disconnected ({type(err).__name__})", file=sys.stderr)


@contextlib.contextmanager
def active_channels(ip, tls, tokens, commands):
    if not 1 <= len(commands) <= len(tokens) <= MAX_WINDOWS:
        raise ValueError("Panel count does not match pairing")
    channels = []
    try:
        # Bind every requested port before starting any session.
        for i, cmd in enumerate(commands):
            channels.append(Channel(ip, tls, tokens[i], i, cmd))
        for channel in channels:
            channel.start()
        yield channels
    finally:
        for channel in channels:
            channel.stop.set()
        for channel in channels:
            if channel.ident is None:
                channel.listener.close()
            else:
                channel.join()


def window_commands(targets):
    if not 1 <= len(targets) <= MAX_WINDOWS or len(set(targets)) != len(targets):
        raise ValueError("Choose distinct windows")
    return [[str(BIN), *target.arguments()] for target in targets]


def serve_windows(pair_now, address):
    if not pair_now:
        ip, tls, tokens = load_keys(WINDOWS)
    while True:
        limit = MAX_WINDOWS if pair_now else len(tokens)
        targets = choose(BIN, limit)
        if not targets:
            return
        if pair_now:
            pair("single", address, len(targets))
            ip, tls, tokens = load_keys(WINDOWS)
            pair_now = False
        with active_channels(ip, tls, tokens, window_commands(targets)):
            print(f"Sharing {len(targets)} selected window(s) from this Mac. No remote input.", flush=True)
            print("Keep each selected window on this Space. New tabs in it will also be visible.")
            print("R + Return stops all panels and opens a fresh local picker. Q + Return stops sharing.")
            while True:
                answer = input().lower().strip()
                if answer == "q":
                    return
                if answer == "r":
                    break
        # Stop every stream before revealing the local list, even if Terminal was selected.


def main():
    os.umask(0o077)
    print("Two Desks Windows | Modified build | Based on VRmin by thevermin | https://github.com/thevermin/vrmin")
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    pairing = sub.add_parser("pair", help="Legacy whole-display pairing on your own Macs")
    pairing.add_argument("slot", choices=("1", "2"))
    pairing.add_argument("--ip")
    sub.add_parser("serve", help="Legacy whole-display streaming")
    sub.add_parser("revoke", help="Remove local keys for this build")
    single = sub.add_parser("single", help="Select individual windows on this Mac")
    single.add_argument("--pair", action="store_true", help="Pair over USB before streaming")
    single.add_argument("--ip", help="Private address on an active en interface when pairing")
    args = parser.parse_args()
    if args.mode == "revoke":
        for folder in (WINDOWS, DESKTOP):
            for name in ("key", "cert", "tokens", "ip"):
                with contextlib.suppress(FileNotFoundError):
                    (folder / name).unlink()
        print("Local keys removed. Stop any running instance with Ctrl-C.")
        return
    if not ssl.HAS_TLSv1_3:
        sys.exit("Use Python 3.10+ with TLS 1.3 support.")
    if args.mode == "pair":
        pair(args.slot, args.ip)
        return
    if not BIN.exists():
        build_mac()
    sp.run([str(BIN), "--permission"], check=True)
    if args.mode == "single":
        if args.ip and not args.pair:
            parser.error("--ip requires --pair")
        serve_windows(args.pair, args.ip)
    else:
        ip, tls, tokens = load_keys(DESKTOP)
        print("Whole-display mode. Ctrl-C to stop.")
        with active_channels(ip, tls, tokens, [[str(BIN)]]) as channels:
            while channels[0].is_alive():
                channels[0].join(0.4)


def interrupt(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("Stopped.")
    except (sp.CalledProcessError, sp.TimeoutExpired, OSError) as failure:
        sys.exit(f"Stopped ({type(failure).__name__}). Check permissions, LAN address, USB pairing and whether another instance is running.")
