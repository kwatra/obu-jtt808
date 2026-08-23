"""Bounded incremental JT/T 808 stream framing."""

from __future__ import annotations

from dataclasses import dataclass

from .protocol import DELIMITER


class StreamLimitError(ValueError):
    pass


@dataclass(frozen=True)
class StreamIssue:
    kind: str
    detail: str
    raw_prefix: bytes = b""


class FrameStreamDecoder:
    """Turn arbitrarily fragmented/coalesced TCP bytes into delimited frames.

    Storage is bounded by ``max_frame_bytes``.  Bytes before a delimiter are
    discarded and counted; a connection is rejected after ``max_junk_bytes``.
    After an oversized candidate, input is ignored only until the next 0x7E so
    a following valid frame can resynchronize the stream.
    """

    def __init__(self, *, max_frame_bytes: int = 4096, max_junk_bytes: int = 8192):
        if max_frame_bytes < 15:
            raise ValueError("max_frame_bytes is too small for JT/T 808")
        if max_junk_bytes < 0:
            raise ValueError("max_junk_bytes cannot be negative")
        self.max_frame_bytes = max_frame_bytes
        self.max_junk_bytes = max_junk_bytes
        self._current = bytearray()
        self._inside_frame = False
        self._dropping_oversized = False
        self.junk_bytes = 0

    @property
    def buffered_bytes(self) -> int:
        return len(self._current)

    def feed(self, data: bytes) -> tuple[list[bytes], list[StreamIssue]]:
        frames: list[bytes] = []
        issues: list[StreamIssue] = []
        for byte in data:
            if self._dropping_oversized:
                if byte == DELIMITER:
                    self._dropping_oversized = False
                    self._inside_frame = True
                    self._current = bytearray((DELIMITER,))
                continue

            if not self._inside_frame:
                if byte == DELIMITER:
                    self._inside_frame = True
                    self._current = bytearray((DELIMITER,))
                else:
                    self.junk_bytes += 1
                    if self.junk_bytes > self.max_junk_bytes:
                        raise StreamLimitError(
                            f"connection sent more than {self.max_junk_bytes} non-protocol bytes"
                        )
                continue

            if byte == DELIMITER:
                if len(self._current) > 1:
                    self._current.append(byte)
                    frames.append(bytes(self._current))
                # The delimiter is also a valid start marker.  A second 0x7E
                # simply resets this empty candidate.
                self._current = bytearray((DELIMITER,))
                continue

            self._current.append(byte)
            if len(self._current) > self.max_frame_bytes:
                issues.append(
                    StreamIssue(
                        "oversized_frame",
                        f"candidate exceeded {self.max_frame_bytes} wire bytes",
                        bytes(self._current[: self.max_frame_bytes]),
                    )
                )
                self._current.clear()
                self._inside_frame = False
                self._dropping_oversized = True
        return frames, issues

    def finish(self) -> StreamIssue | None:
        if self._inside_frame and len(self._current) > 1:
            issue = StreamIssue(
                "truncated_frame",
                f"connection closed with {len(self._current)} buffered frame bytes",
                bytes(self._current),
            )
        else:
            issue = None
        self._current.clear()
        self._inside_frame = False
        self._dropping_oversized = False
        return issue
