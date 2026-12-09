"""Bounded, in-memory capture; inherited writer handles never block cleanup."""

from __future__ import annotations

import os
import time

CHUNK_BYTES = 64 * 1024
STREAM_BYTES = 8 * 1024 * 1024

if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    import msvcrt

    _peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    _peek.argtypes = (
        wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD,
        wintypes.LPDWORD, wintypes.LPDWORD,
    )
    _peek.restype = wintypes.BOOL

    def _available_read(fd: int) -> bytes | None:
        available = wintypes.DWORD()
        if not _peek(msvcrt.get_osfhandle(fd), None, 0, None, ctypes.byref(available), None):
            code = ctypes.get_last_error()
            if code in (109, 233):  # broken pipe / pipe not connected
                return b""
            if code == 232:  # no data available
                return None
            raise ctypes.WinError(code)
        if not available.value:
            return None
        # There is no competing reader, so reading at most available bytes
        # cannot wait for another write, even for a synchronous Windows pipe.
        return os.read(fd, min(CHUNK_BYTES, available.value))

else:
    def _available_read(fd: int) -> bytes | None:
        try:
            return os.read(fd, CHUNK_BYTES)
        except BlockingIOError:
            return None


class OutputCapture:
    def __init__(self, process):
        self.process = process
        self.streams = (process.stdout, process.stderr)
        self.open_pipes = {i: stream.fileno() for i, stream in enumerate(self.streams)}
        if os.name != "nt":
            for fd in self.open_pipes.values():
                os.set_blocking(fd, False)
        self.output = [bytearray(), bytearray()]

    def collect(self, deadline: float) -> str | None:
        """Return None on completion, or a reason at the relevant hard limit."""
        while True:
            active = False
            for index, fd in list(self.open_pipes.items()):
                chunk = _available_read(fd)
                if chunk is None:
                    continue
                if not chunk:
                    self.open_pipes.pop(index)
                    continue
                active = True
                buffer = self.output[index]
                space = STREAM_BYTES - len(buffer)
                buffer.extend(chunk[:space])
                if len(chunk) > space:
                    return "overflow"
            if not self.open_pipes and self.process.poll() is not None:
                return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return "timeout"
            if not active:
                time.sleep(min(0.02, remaining))

    def text(self, *, interrupted: bool) -> tuple[str, str]:
        result = []
        for buffer in self.output:
            value = buffer.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
            if interrupted and value and not value.endswith("\n"):
                # Omit an incomplete trailing line. It may contain a partial
                # credential that cannot be removed by full-token redaction.
                value = value[:value.rfind("\n") + 1]
            result.append(value)
        return result[0], result[1]
