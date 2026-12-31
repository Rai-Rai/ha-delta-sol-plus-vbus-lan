"""RESOL VBus frames: encoding, decoding and the 0x427B measurement packet."""

from __future__ import annotations

from dataclasses import dataclass
import struct

from .const import PARAM_MAX_STORE_1, PARAM_MAX_STORE_2, PARAM_PRIORITY

OWN_ADDRESS = 0x0020
DISPLAY_ADDRESS = 0x0010
CONTROLLER_ADDRESS = 0x427B  # DeltaSol BS Plus V2; RESOL lists it as "DeltaSol BS 2009"

CMD_MEASUREMENTS = 0x0100
CMD_REPLY = 0x0100
CMD_WRITE = 0x0200
CMD_READ = 0x0300
CMD_OFFER = 0x0500
CMD_RELEASE = 0x0600

# Every other command is refused before it is sent.
ALLOWED_COMMANDS = frozenset({CMD_READ, CMD_WRITE, CMD_RELEASE})

# The only values that can ever be written, in the controller's own units.
# The temperatures are safety limits: 60 C for hot water, 80 C for the heating buffer.
WRITABLE: dict[int, range] = {
    PARAM_MAX_STORE_1: range(40, 601, 10),
    PARAM_MAX_STORE_2: range(40, 801, 10),
    PARAM_PRIORITY: range(2, 5),  # Su1, Su2, 0
}

NO_SENSOR = 888.8  # shown for an open or short-circuited sensor input


@dataclass(frozen=True, slots=True)
class Packet:
    """A broadcast with measurements (protocol 1.x)."""

    destination: int
    source: int
    command: int
    data: bytes


@dataclass(frozen=True, slots=True)
class Datagram:
    """A single parameter message (protocol 2.x)."""

    destination: int
    source: int
    command: int
    parameter: int
    value: int


@dataclass(frozen=True, slots=True)
class Measurements:
    """Values the controller broadcasts every few seconds."""

    temperature_1: float | None
    temperature_2: float | None
    temperature_3: float | None
    temperature_4: float | None
    relay_1_speed: int
    relay_2_speed: int
    relay_1_hours: int
    relay_2_hours: int
    system: int
    error_mask: int
    heat_quantity: int


def checksum(data: bytes) -> int:
    """Return the VBus checksum."""
    crc = 0x7F
    for byte in data:
        crc = (crc - byte) & 0x7F
    return crc


def _join_high_bits(data: bytes, septet: int) -> bytes:
    return bytes(b | (((septet >> i) & 1) << 7) for i, b in enumerate(data))


def check_write(parameter: int, value: int) -> None:
    """Raise ValueError unless this exact value may be written."""
    if value not in WRITABLE.get(parameter, ()):
        raise ValueError(f"Writing {value} to parameter {parameter} is not allowed")


def encode_datagram(
    destination: int, command: int, parameter: int = 0, value: int = 0
) -> bytes:
    """Build a datagram, refusing unknown commands and values outside the limits."""
    if command not in ALLOWED_COMMANDS:
        raise ValueError(f"Command 0x{command:04X} is not allowed")
    if command == CMD_WRITE:
        check_write(parameter, value)
    payload = bytearray(struct.pack("<HI", parameter, value))
    septet = 0
    for i, byte in enumerate(payload):
        septet |= (byte >> 7) << i
        payload[i] = byte & 0x7F
    body = (
        struct.pack("<HHBH", destination, OWN_ADDRESS, 0x20, command)
        + bytes(payload)
        + bytes([septet])
    )
    return b"\xaa" + body + bytes([checksum(body)])


class FrameParser:
    """Turn a byte stream into packets and datagrams. Damaged frames are dropped."""

    def __init__(self) -> None:
        """Start with an empty buffer."""
        self._buffer = bytearray()

    @property
    def idle(self) -> bool:
        """Return True when no frame is partly received."""
        return not self._buffer

    def feed(self, chunk: bytes) -> list[Packet | Datagram]:
        """Add bytes and return all frames they complete."""
        frames: list[Packet | Datagram] = []
        for byte in chunk:
            if byte == 0xAA:
                self._buffer = bytearray([byte])
                continue
            if not self._buffer:
                continue
            if byte & 0x80:
                self._buffer.clear()
                continue
            self._buffer.append(byte)
            size = len(self._buffer)
            if size < 6:
                continue
            protocol = self._buffer[5] >> 4
            if protocol == 1:
                needed = 10 if size < 10 else 10 + self._buffer[8] * 6
            elif protocol == 2:
                needed = 16
            else:
                self._buffer.clear()
                continue
            if size < needed:
                continue
            raw, self._buffer = bytes(self._buffer), bytearray()
            frame = _decode_packet(raw) if protocol == 1 else _decode_datagram(raw)
            if frame is not None:
                frames.append(frame)
        return frames


def _decode_packet(raw: bytes) -> Packet | None:
    if checksum(raw[1:9]) != raw[9]:
        return None
    destination, source, _, command = struct.unpack("<HHBH", raw[1:8])
    data = b""
    for i in range(10, len(raw), 6):
        if checksum(raw[i : i + 5]) != raw[i + 5]:
            return None
        data += _join_high_bits(raw[i : i + 4], raw[i + 4])
    return Packet(destination, source, command, data)


def _decode_datagram(raw: bytes) -> Datagram | None:
    if checksum(raw[1:15]) != raw[15]:
        return None
    destination, source, _, command = struct.unpack("<HHBH", raw[1:8])
    parameter, value = struct.unpack("<Hi", _join_high_bits(raw[8:14], raw[14]))
    return Datagram(destination, source, command, parameter, value)


def decode_measurements(packet: Packet) -> Measurements | None:
    """Decode the controller's main packet, or return None for any other."""
    if (
        packet.destination != DISPLAY_ADDRESS
        or packet.source != CONTROLLER_ADDRESS
        or packet.command != CMD_MEASUREMENTS
        or len(packet.data) < 32
    ):
        return None
    data = packet.data
    temperatures = [
        None if abs(raw) == round(NO_SENSOR * 10) else raw / 10
        for raw in struct.unpack_from("<4h", data, 0)
    ]
    return Measurements(
        *temperatures,
        relay_1_speed=data[8],
        relay_2_speed=data[12],
        relay_1_hours=struct.unpack_from("<H", data, 10)[0],
        relay_2_hours=struct.unpack_from("<H", data, 14)[0],
        system=data[17],
        error_mask=struct.unpack_from("<H", data, 20)[0],
        heat_quantity=struct.unpack_from("<I", data, 28)[0],
    )
