"""Serial console line handling: echo, line editing, prompt, EOL translation."""

from __future__ import annotations

from .device import CRLF, ERR_SYNTAX, Device, Out

CR = 0x0D
LF = 0x0A
BACKSPACE = (0x08, 0x7F)
MAX_LINE = 255


class Session:
    """One console attached to a `Device` (a TCP client or a pty).

    `feed()` takes received bytes and returns the bytes to transmit as a list of
    `(delay_seconds, data)` chunks.  Delays only appear while the unit is
    (re)calibrating; the transport plays the chunks back and sets `busy` so
    that input typed in the meantime is discarded (the unit has no command
    buffering).
    """

    def __init__(
        self,
        device: Device,
        *,
        lf_terminates: bool = False,
        normalize_eol: bool = True,
        max_line: int = MAX_LINE,
    ):
        self.device = device
        self.lf_terminates = lf_terminates
        self.normalize_eol = normalize_eol
        self.max_line = max_line
        self.busy = False
        self._buf: list = []
        self._overflow = False
        self._last_cr = False

    def greeting(self, mode: str) -> list:
        if mode == "banner":
            chunks = self._encode(self.device.power_on_banner())
            chunks.append((0.0, self._prompt()))
            return _coalesce(chunks)
        if mode == "prompt":
            return [(0.0, self._prompt())]
        return []

    def feed(self, data: bytes) -> list:
        if self.busy:
            self._last_cr = False
            return []
        chunks: list = []
        echo = bytearray()
        for byte in data:
            if byte == CR or (byte == LF and self.lf_terminates and not self._last_cr):
                self._last_cr = byte == CR
                echo += b"\r\n"
                chunks.append((0.0, bytes(echo)))
                echo.clear()
                chunks.extend(self._run_line())
                continue
            self._last_cr = False
            if byte == LF:
                continue
            if byte in BACKSPACE:
                if self._buf:
                    self._buf.pop()
                    echo += b"\b \b"
            elif 0x20 <= byte < 0x7F:
                if len(self._buf) >= self.max_line:
                    self._overflow = True
                else:
                    self._buf.append(chr(byte))
                    echo.append(byte)
        if echo:
            chunks.append((0.0, bytes(echo)))
        return _coalesce(chunks)

    def _run_line(self) -> list:
        line = "".join(self._buf)
        overflow = self._overflow
        self._buf.clear()
        self._overflow = False
        if overflow:
            outs = [Out(ERR_SYNTAX, CRLF, error=True)]
            self.device.error_flag = True
        else:
            outs = self.device.execute(line)
        chunks = self._encode(outs)
        chunks.append((0.0, self._prompt()))
        return chunks

    def _prompt(self) -> bytes:
        return self.device.prompt.encode("ascii", "replace")

    def _encode(self, outs: list) -> list:
        chunks = []
        for out in outs:
            eol = CRLF if self.normalize_eol else out.eol
            chunks.append((out.delay, (out.text + eol).encode("ascii", "replace")))
        return chunks


def _coalesce(chunks: list) -> list:
    merged: list = []
    for delay, data in chunks:
        if not data and not delay:
            continue
        if merged and delay == 0.0:
            prev_delay, prev_data = merged[-1]
            merged[-1] = (prev_delay, prev_data + data)
        else:
            merged.append((delay, data))
    return merged


def join(chunks: list) -> bytes:
    """Concatenate the data of `feed()` chunks (ignores delays); handy in tests."""
    return b"".join(data for _, data in chunks)


def total_delay(chunks: list) -> float:
    return sum(delay for delay, _ in chunks)

