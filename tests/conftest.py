"""A simulated VBus/LAN adapter with a DeltaSol BS Plus V2."""

import asyncio
from collections.abc import AsyncGenerator
import struct

import pytest

from custom_components.deltasol_vbus.protocol import checksum

CONTROLLER = 0x427B
# Recorded from the real controller on 2026-12-30.
RECORDED = bytes.fromhex(
    "3f007a000101b82200ff131b00ff77260b05ffff00002a04000000000000000000000000"
)
SETTINGS = {
    1: 5,
    21: 3,
    48: 30,
    385: 60,
    388: 60,
    401: 40,
    404: 40,
    411: 100,
    414: 110,  # differs from store 1 here to notice a mix-up
    438: 600,
    444: 600,
}


def _septet(data: bytes) -> bytes:
    high = sum((b >> 7) << i for i, b in enumerate(data))
    return bytes(b & 0x7F for b in data) + bytes([high])


def packet(data: bytes = RECORDED) -> bytes:
    """Encode a measurement packet."""
    head = struct.pack("<HHBHB", 0x0010, CONTROLLER, 0x10, 0x0100, len(data) // 4)
    raw = b"\xaa" + head + bytes([checksum(head)])
    for i in range(0, len(data), 4):
        part = _septet(data[i : i + 4])
        raw += part + bytes([checksum(part)])
    return raw


def datagram(
    destination: int, command: int, parameter: int = 0, value: int = 0
) -> bytes:
    """Encode a datagram sent by the controller."""
    body = struct.pack("<HHBH", destination, CONTROLLER, 0x20, command)
    body += _septet(struct.pack("<Hi", parameter, value))
    return b"\xaa" + body + bytes([checksum(body)])


class FakeAdapter:
    """Accepts one password and answers parameter reads."""

    def __init__(self) -> None:
        self.password = "vbus"
        self.data = RECORDED
        self.settings = dict(SETTINGS)
        self.talking = True
        self.on_write = "accept"  # or "ignore", "no_reply", "drop"
        self.writes: list[tuple[int, int]] = []
        self.lost_replies = 0  # so many reads are not answered
        self.received: list[tuple[int, int]] = []
        self.connections = 0
        self.port = 0
        self._writers: list[asyncio.StreamWriter] = []
        self._server: asyncio.Server | None = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server:
            self._server.close()
        self.drop()
        self._server = None

    def drop(self) -> None:
        for writer in self._writers:
            writer.close()
        self._writers.clear()

    async def _serve(self, reader, writer) -> None:
        self.connections += 1
        self._writers.append(writer)
        broadcast = None
        try:
            writer.write(b"+HELLO\r\n")
            line = (await reader.readline()).strip().decode()
            if line != f"PASS {self.password}":
                writer.write(b"-ERROR: Password rejected\r\n")
                await writer.drain()
                return
            writer.write(b"+OK\r\n")
            assert (await reader.readline()).strip() == b"DATA"
            writer.write(b"+OK\r\n")
            broadcast = asyncio.create_task(self._broadcast(writer))
            while True:
                raw = await reader.readexactly(16)
                body = bytes(
                    b | (((raw[14] >> i) & 1) << 7) for i, b in enumerate(raw[8:14])
                )
                command = struct.unpack("<H", raw[6:8])[0]
                parameter, value = struct.unpack("<Hi", body)
                self.received.append((command, parameter))
                if command == 0x0200:
                    self.writes.append((parameter, value))
                    if self.on_write == "drop":
                        self.drop()
                        return
                    if self.on_write != "ignore":
                        self.settings[parameter] = value
                    if self.on_write != "no_reply":
                        value = self.settings[parameter]
                        writer.write(datagram(0x0020, 0x0100, parameter, value))
                elif command == 0x0300 and self.lost_replies:
                    self.lost_replies -= 1
                elif command == 0x0300 and parameter in self.settings:
                    value = self.settings[parameter]
                    writer.write(datagram(0x0020, 0x0100, parameter, value))
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            if broadcast:
                broadcast.cancel()
            writer.close()

    async def _broadcast(self, writer) -> None:
        while not writer.is_closing():
            if self.talking:
                raw = packet(self.data)
                writer.write(raw[:20])
                await asyncio.sleep(0.01)
                writer.write(raw[20:])
                await asyncio.sleep(0.02)
                writer.write(datagram(0, 0x0500))
            await asyncio.sleep(0.05)


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations, socket_enabled) -> None:
    """Load this integration and allow local connections."""


@pytest.fixture
async def adapter() -> AsyncGenerator[FakeAdapter]:
    """Run the simulated adapter."""
    fake = FakeAdapter()
    await fake.start()
    yield fake
    await fake.stop()
