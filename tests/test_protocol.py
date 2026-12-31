"""Frames, checked against RESOL's published examples and recorded data."""

import pytest

from custom_components.deltasol_vbus.protocol import (
    Datagram,
    FrameParser,
    Packet,
    decode_measurements,
    encode_datagram,
)

from .conftest import RECORDED, datagram, packet


def test_published_examples() -> None:
    """Bytes from RESOL's parameterization document."""
    assert encode_datagram(0x7E11, 0x0300, 0x07B9) == bytes.fromhex(
        "aa117e2000200003390700000000016c"
    )
    assert encode_datagram(0x7E11, 0x0600) == bytes.fromhex(
        "aa117e2000200006000000000000002a"
    )
    reply = bytes.fromhex("aa2000117e20000100003c5a34270c32")
    assert FrameParser().feed(reply) == [Datagram(0x20, 0x7E11, 0x0100, 0, 0x2734DABC)]


@pytest.mark.parametrize("command", [0x0400, 0x0100, 0x0500])
def test_other_commands_are_refused(command: int) -> None:
    """Only read, write and bus release may be sent."""
    with pytest.raises(ValueError):
        encode_datagram(0x427B, command, 444, 600)


@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        (444, 610),  # hot water above 60 C
        (444, 601),
        (444, 30),
        (444, 555),  # not a whole degree
        (444, -600),
        (438, 810),  # heating buffer above 80 C
        (21, 1),
        (21, 5),
        (385, 60),  # not a writable setting
        (552, 2),
    ],
)
def test_forbidden_values_are_refused(parameter: int, value: int) -> None:
    """The limits hold no matter who asks."""
    with pytest.raises(ValueError):
        encode_datagram(0x427B, 0x0200, parameter, value)


def test_write_frame() -> None:
    """The same bytes set S1MAX to 59 C on the real controller."""
    body = "7b422000200002" + "3c014e020000" + "01"
    frame = encode_datagram(0x427B, 0x0200, 444, 590)
    assert frame[1:15].hex() == body
    encode_datagram(0x427B, 0x0200, 444, 600)
    encode_datagram(0x427B, 0x0200, 438, 800)


def test_recorded_measurements() -> None:
    """The values were compared with the controller's display."""
    (frame,) = FrameParser().feed(packet())
    values = decode_measurements(frame)
    assert (values.temperature_1, values.temperature_2) == (6.3, 12.2)
    assert (values.temperature_3, values.temperature_4) == (25.7, None)
    assert (values.relay_1_hours, values.relay_2_hours) == (6931, 9847)
    assert (values.system, values.error_mask) == (5, 0)


def test_negative_temperature() -> None:
    """Collectors get cold."""
    values = decode_measurements(
        Packet(0x10, 0x427B, 0x0100, b"\xce\xff" + RECORDED[2:])
    )
    assert values.temperature_1 == -5.0


def test_damage_and_splits() -> None:
    """Damaged frames are dropped, split frames are joined."""
    good = datagram(0, 0x0500)
    bad = good[:-1] + bytes([good[-1] ^ 1])
    parser = FrameParser()
    frames = []
    for byte in b"\x12\x99" + bad + good[:7] + good:
        frames += parser.feed(bytes([byte]))
    assert frames == [Datagram(0, 0x427B, 0x0500, 0, 0)]
    assert parser.idle


def test_other_controllers_are_ignored() -> None:
    """A different address must not be decoded with this layout."""
    assert decode_measurements(Packet(0x10, 0x4221, 0x0100, RECORDED)) is None
    assert decode_measurements(Packet(0x15, 0x427B, 0x0100, RECORDED)) is None
