"""Connection to a RESOL VBus/LAN adapter."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable, Iterable
import contextlib
from dataclasses import dataclass
import logging

from .protocol import (
    CMD_OFFER,
    CMD_READ,
    CMD_RELEASE,
    CMD_REPLY,
    CMD_WRITE,
    CONTROLLER_ADDRESS,
    OWN_ADDRESS,
    Datagram,
    FrameParser,
    Measurements,
    Packet,
    check_write,
    decode_measurements,
    encode_datagram,
)

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT = 10
SILENCE_TIMEOUT = 30  # the controller normally talks every two seconds
REPLY_TIMEOUTS = (0.5, 1, 1.5)  # a late or lost reply is asked for again
READS_PER_OFFER = 8  # short turns, then the controller continues
WRITE_REPLY_TIMEOUT = 2
WRITE_TIMEOUT = 30  # the controller offers the bus about every two seconds
MAX_WRITES_PER_HOUR = 10  # protects the controller's memory from runaway automations
PARAM_OTHER = 1  # any answered parameter that is never written


class VBusError(Exception):
    """The adapter or controller cannot be used."""


class VBusConnectionError(VBusError):
    """The adapter cannot be reached or stopped sending."""


class VBusAuthError(VBusError):
    """The adapter refused the password."""


class VBusWriteError(VBusError):
    """The controller did not take over a new value."""


class VBusWriteDisabledError(VBusError):
    """The user has not allowed writing."""


class VBusWriteLimitError(VBusError):
    """Too many writes in a short time."""


@dataclass(slots=True)
class _PendingWrite:
    """A write that waits for the next bus offer."""

    parameter: int
    value: int
    done: asyncio.Future[None]


class VBusClient:
    """Listens to the bus and uses it only when the controller offers it."""

    def __init__(
        self,
        host: str,
        port: int,
        password: str,
        on_measurements: Callable[[Measurements], None],
        on_settings: Callable[[dict[int, int]], None] | None = None,
        *,
        allow_write: bool = False,
    ) -> None:
        """Store the connection data and callbacks."""
        self._host = host
        self._port = port
        self._password = password
        self._on_measurements = on_measurements
        self._on_settings = on_settings
        self._allow_write = allow_write
        self._parser = FrameParser()
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._to_read: list[int] = []
        self._pending_write: _PendingWrite | None = None
        self._write_lock = asyncio.Lock()
        self._write_times: deque[float] = deque(maxlen=MAX_WRITES_PER_HOUR)

    def request_settings(self, parameters: Iterable[int]) -> None:
        """Queue parameters to be read at the next bus offers."""
        self._to_read.extend(p for p in parameters if p not in self._to_read)

    async def write_setting(self, parameter: int, value: int) -> None:
        """Write one value and return once the controller confirmed it.

        A write is sent at most once. It is dropped, not kept for later, if the
        connection fails or the bus is not offered in time.
        """
        if not self._allow_write:
            raise VBusWriteDisabledError("writing is switched off")
        check_write(parameter, value)
        async with self._write_lock:
            if not self._writer:
                raise VBusConnectionError("not connected")
            write = _PendingWrite(
                parameter, value, asyncio.get_running_loop().create_future()
            )
            self._pending_write = write
            try:
                async with asyncio.timeout(WRITE_TIMEOUT):
                    await write.done
            except TimeoutError as err:
                raise VBusWriteError("not confirmed in time") from err
            finally:
                self._pending_write = None

    async def connect(self) -> None:
        """Open the connection and switch the adapter to data mode."""
        self._parser = FrameParser()
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                self._reader, self._writer = await asyncio.open_connection(
                    self._host, self._port
                )
                await self._expect_ok()
                await self._command(f"PASS {self._password}", auth=True)
                await self._command("DATA")
        except (OSError, TimeoutError, asyncio.LimitOverrunError, ValueError) as err:
            await self.close()
            raise VBusConnectionError(str(err) or "connection timed out") from err
        except VBusError:
            await self.close()
            raise

    async def _command(self, command: str, *, auth: bool = False) -> None:
        assert self._writer
        self._writer.write(command.encode() + b"\r\n")
        await self._writer.drain()
        await self._expect_ok(auth=auth)

    async def _expect_ok(self, *, auth: bool = False) -> None:
        assert self._reader
        while True:
            line = await self._reader.readline()
            if not line.endswith(b"\n"):
                raise VBusConnectionError("adapter closed the connection")
            if line.startswith(b"+"):
                return
            if line.startswith(b"-"):
                if auth:
                    raise VBusAuthError("adapter refused the password")
                raise VBusConnectionError(line.decode("ascii", "replace").strip())

    async def close(self) -> None:
        """Close the connection and give up a waiting write."""
        if self._pending_write and not self._pending_write.done.done():
            self._pending_write.done.set_exception(
                VBusConnectionError("connection closed")
            )
        writer, self._writer, self._reader = self._writer, None, None
        if writer:
            writer.close()
            with contextlib.suppress(OSError, TimeoutError):
                async with asyncio.timeout(2):
                    await writer.wait_closed()

    async def run(self) -> None:
        """Process bus traffic until the connection fails."""
        while True:
            frames = await self._receive(SILENCE_TIMEOUT)
            if not frames:
                continue
            last = frames[-1]
            # Only take the bus when the offer is the newest thing on it.
            if (
                (self._pending_write or self._to_read)
                and isinstance(last, Datagram)
                and last.source == CONTROLLER_ADDRESS
                and last.command == CMD_OFFER
                and self._parser.idle
            ):
                if self._pending_write:
                    await self._take_turn_to_write(self._pending_write)
                else:
                    await self._take_turn_to_read()

    async def _receive(self, timeout: float) -> list[Packet | Datagram]:
        """Wait for data and return the frames it completes."""
        assert self._reader
        try:
            async with asyncio.timeout(timeout):
                chunk = await self._reader.read(4096)
        except TimeoutError as err:
            raise VBusConnectionError(f"no data for {timeout:.0f} seconds") from err
        except OSError as err:
            raise VBusConnectionError(str(err)) from err
        if not chunk:
            raise VBusConnectionError("adapter closed the connection")
        frames = self._parser.feed(chunk)
        for frame in frames:
            if isinstance(frame, Packet) and (values := decode_measurements(frame)):
                self._on_measurements(values)
        return frames

    async def _send(self, command: int, parameter: int = 0, value: int = 0) -> None:
        assert self._writer
        try:
            self._writer.write(
                encode_datagram(CONTROLLER_ADDRESS, command, parameter, value)
            )
            await self._writer.drain()
        except OSError as err:
            raise VBusConnectionError(str(err)) from err

    async def _read(self, parameter: int) -> int | None:
        """Ask for one value, up to three times."""
        for timeout in REPLY_TIMEOUTS:
            await self._send(CMD_READ, parameter)
            if (value := await self._wait_reply(parameter, timeout)) is not None:
                return value
        return None

    async def _read_or_fail(self, parameter: int) -> int:
        if (value := await self._read(parameter)) is None:
            raise VBusWriteError(f"no answer for parameter {parameter}")
        return value

    async def _take_turn_to_write(self, write: _PendingWrite) -> None:
        """Write, hand the bus back and tell the caller how it went."""
        try:
            try:
                await self._write_and_verify(write)
            finally:
                await self._send(CMD_RELEASE)
        except VBusError as err:
            if not write.done.done():
                write.done.set_exception(err)
            if isinstance(err, VBusConnectionError):
                raise
        else:
            if not write.done.done():
                write.done.set_result(None)
        finally:
            if self._pending_write is write:
                self._pending_write = None

    async def _write_and_verify(self, write: _PendingWrite) -> None:
        """Send the value once, unless it is already set, and read it back."""
        current = await self._read_or_fail(write.parameter)
        if current != write.value:
            if write.done.done():
                return  # the caller gave up while the value was read
            self._count_write()
            await self._send(CMD_WRITE, write.parameter, write.value)
            await self._wait_reply(write.parameter, WRITE_REPLY_TIMEOUT)
            # Asking for something else first keeps a late reply to the write
            # from being mistaken for the value read back.
            await self._read_or_fail(PARAM_OTHER)
            current = await self._read_or_fail(write.parameter)
        if self._on_settings:
            self._on_settings({write.parameter: current})
        if current != write.value:
            raise VBusWriteError(f"the controller kept {current}")

    def _count_write(self) -> None:
        """Raise an error if there were too many writes within the last hour."""
        now = asyncio.get_running_loop().time()
        times = self._write_times  # keeps only the last MAX_WRITES_PER_HOUR
        if len(times) == MAX_WRITES_PER_HOUR and now - times[0] < 3600:
            raise VBusWriteLimitError("too many writes")
        times.append(now)

    async def _take_turn_to_read(self) -> None:
        """Read the next queued settings and hand the bus back."""
        batch = self._to_read[:READS_PER_OFFER]
        values: dict[int, int] = {}
        try:
            for parameter in batch:
                value = await self._read(parameter)
                if value is None:
                    # Do not hold the bus any longer; the rest follows at the next offer.
                    _LOGGER.debug("No answer for parameter %s", parameter)
                    break
                values[parameter] = value
        finally:
            await self._send(CMD_RELEASE)
        # This includes an unanswered one, which is asked again at the next refresh.
        asked = batch[: len(values) + 1]
        self._to_read = [p for p in self._to_read if p not in asked]
        if values and self._on_settings:
            self._on_settings(values)

    async def _wait_reply(self, parameter: int, timeout: float) -> int | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while (left := deadline - loop.time()) > 0:
            assert self._reader
            try:
                async with asyncio.timeout(left):
                    frames = await self._receive(SILENCE_TIMEOUT)
            except TimeoutError:
                return None
            for frame in frames:
                if (
                    isinstance(frame, Datagram)
                    and frame.destination == OWN_ADDRESS
                    and frame.source == CONTROLLER_ADDRESS
                    and frame.command == CMD_REPLY
                    and frame.parameter == parameter
                ):
                    return frame.value
        return None


async def async_test_connection(
    host: str, port: int, password: str, timeout: float = 20
) -> Measurements | None:
    """Return the first measurements, or None if no known controller is heard."""
    received: list[Measurements] = []
    client = VBusClient(host, port, password, received.append)
    await client.connect()
    try:
        async with asyncio.timeout(timeout):
            while not received:
                await client._receive(SILENCE_TIMEOUT)
    except TimeoutError:
        return None
    finally:
        await client.close()
    return received[0]
