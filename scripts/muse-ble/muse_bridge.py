"""A-09 only: carry the official Muse setup packets over a private WSL stdio pipe."""

import base64
import json
import logging
import os
from pathlib import Path
import select
import sys
import threading


SDK = Path(__file__).resolve().parents[2] / "output/test_a09/sdk-dfff3ea5/linux/src"
sys.path.insert(0, str(SDK))

from musegadget import __version__, ble_server, config, identity, pair
from musegadget.ble_framing import CHUNK_STAGGER_S, MAX_PACKET_BYTES, ChunkAssembler
from musegadget.ble_setup import SetupController
from musegadget.pairing import PairingSession

MAX_WRITE_BYTES = 512
MAX_RX_LINE = len(b"RX 517 \n") + 4 * ((MAX_WRITE_BYTES + 2) // 3)


class PipeServer:
    """Replace only the BlueZ transport. The SDK still owns all pairing state."""

    def __init__(self, local_name, on_write, on_disconnect, *, sink=None):
        self.name = local_name
        self.on_write = on_write
        self.on_disconnect = on_disconnect
        self.sink = sink if sink is not None else sys.stdout.buffer
        self.stopped = threading.Event()
        self._mtu = 23

    def open(self):
        pass  # Windows owns the adapter and starts advertising after READY.

    def mtu(self):
        return self._mtu

    def stop(self):
        self.stopped.set()

    def disconnect(self, delay):
        timer = threading.Timer(delay, self.stop)
        timer.daemon = True
        timer.start()

    def send_packets(self, packets):
        for i, packet in enumerate(packets):
            if self.stopped.wait(CHUNK_STAGGER_S if i else 0):
                raise ConnectionError("closed")
            if not 0 < len(packet) <= min(MAX_PACKET_BYTES, self._mtu - 3):
                raise ValueError("packet")
            self.sink.write(b"TX " + base64.b64encode(packet) + b"\n")
            self.sink.flush()

    def receive(self, line):
        if self.stopped.is_set():
            raise ConnectionError("closed")
        if len(line) > MAX_RX_LINE or not line.endswith(b"\n"):
            raise ValueError("frame")
        direction, mtu, encoded = line[:-1].split(b" ")
        if direction != b"RX" or not mtu.isdigit() or not 23 <= int(mtu) <= 517:
            raise ValueError("frame")
        packet = base64.b64decode(encoded, validate=True)
        if not 0 < len(packet) <= min(MAX_WRITE_BYTES, int(mtu) - 3):
            raise ValueError("packet")
        self._mtu = int(mtu)
        self.on_write(packet)

    def serve(self, source):
        try:
            while not self.stopped.is_set():
                line = source.readline(MAX_RX_LINE + 1)
                if not line:
                    raise ConnectionError("closed")
                if line == b"END\n":
                    break
                self.receive(line)
        finally:
            self.stop()
            self.on_disconnect()

    def run(self):
        print("READY", self.name, flush=True)
        # No buffered read-ahead: a timer must also close an idle pairing window.
        with os.fdopen(os.dup(sys.stdin.fileno()), "rb", buffering=0) as source:
            self.serve(_TimedReader(source, self.stopped))


class _TimedReader:
    def __init__(self, source, stopped):
        self.source = source
        self.stopped = stopped

    def readline(self, limit):
        line = bytearray()
        while not self.stopped.is_set():
            if not select.select([self.source], [], [], 0.2)[0]:
                continue
            part = self.source.read(1)
            if not part:
                return b""
            line.extend(part)
            if part == b"\n" or len(line) >= limit:
                return bytes(line)
        return b"END\n"


def info_request(data):
    try:
        return json.loads(data) == {"action": "get_device_info"}
    except (ValueError, RecursionError):
        return False


def discover():
    ident = identity.Identity(identity.generate_mac())
    assembler = ChunkAssembler()
    observed = False

    def handle(packet):
        nonlocal observed
        data = assembler.feed(packet)
        if data is not None:
            if not info_request(data):
                transport.stop()
                return
            # Never dispatch arbitrary actions in discovery mode.
            controller.send_json(controller.device_info())
            observed = True
            transport.stop()

    class Offline:
        @staticmethod
        def cached_online():
            return False

    transport = PipeServer(ident.ble_name, handle, assembler.reset)
    pairing = PairingSession(node_id=ident.setup_node_id, device_id=ident.device_id,
                             mac=ident.mac, firmware_version=__version__)
    controller = SetupController(pairing=pairing, identity=ident, version=__version__,
                                 transport=transport, network=Offline(), provision=None)
    transport.run()
    return "INFO" if observed else "NO_INFO"


def pair_once(state):
    if state.is_symlink() or (state.exists() and
                              (state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077)):
        return "PRIVATE_STATE_REQUIRED"
    if (state / config.PAIRING_FILE).exists():
        return "ALREADY_PAIRED"
    token_file = state / config.SDK_TOKEN_FILE
    if not token_file.is_file() or token_file.is_symlink():
        return "TOKEN_REQUIRED"
    if token_file.stat().st_uid != os.getuid() or token_file.stat().st_mode & 0o077:
        return "PRIVATE_STATE_REQUIRED"
    os.environ.pop(config.SDK_TOKEN_ENV, None)
    os.environ[config.STATE_DIR_ENV] = str(state)
    if not config.sdk_token():
        return "TOKEN_REQUIRED"
    # Upstream pair() imports BleServer inside the function. Scope substitution
    # to this dedicated one-shot process; never replace the SDK on disk.
    original = ble_server.BleServer
    try:
        ble_server.BleServer = PipeServer
        result = pair.pair(on_open=lambda _: None, timeout_s=120)
        return result.outcome.name
    finally:
        ble_server.BleServer = original


def main():
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    if sys.argv[1:] == ["discover"]:
        return discover()
    if sys.argv[1:] == ["pair"]:
        return pair_once(Path.home() / ".local/state/tankei/muse-a09")
    return "INVALID_MODE"


if __name__ == "__main__":
    try:
        status = main()
    except Exception:
        status = "SDK_ERROR"
    print("DONE", status, flush=True)
