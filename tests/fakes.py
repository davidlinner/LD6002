"""Test doubles: a fake clock and a fake serial port that replays bytes."""

from typing import List, Optional


class FakeClock:
    """A clock that only moves when told to. Can stand in for monotonic() and time()."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakePort:
    """Replays *data* in chunks of *chunk_size*. Each read advances *clock*.

    This mimics a serial port with a read timeout: once the data is used up,
    read() returns b"" (as after a timeout), and time still moves on.
    """

    def __init__(
        self,
        data: bytes,
        clock: Optional[FakeClock] = None,
        chunk_size: int = 21,
        seconds_per_read: float = 0.02,
    ) -> None:
        self.data = data
        self.pos = 0
        self.clock = clock or FakeClock()
        self.chunk_size = chunk_size
        self.seconds_per_read = seconds_per_read
        self.closed = False
        self.written: List[bytes] = []

    def read(self, size: int = 1) -> bytes:
        self.clock.advance(self.seconds_per_read)
        n = min(size, self.chunk_size)
        chunk = self.data[self.pos : self.pos + n]
        self.pos += len(chunk)
        return chunk

    def write(self, data: bytes) -> int:  # the recorder must never call this
        self.written.append(data)
        return len(data)

    def reset_input_buffer(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True
