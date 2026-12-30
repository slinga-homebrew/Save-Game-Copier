#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""sgc_server.py - PC server for Save Game Copier 4.0.

Serves a folder of .BUP saves to Save Game Copier on the Saturn, over the
serial link or over the NetLink modem (which reaches the PC as a TCP
connection). Implements the SGC Server Protocol, draft 0.1
(sgc4-protocol.md): the Saturn asks, the server answers.

Usage:
    python3 sgc_server.py --tcp HOST:PORT [--dir FOLDER]
    python3 sgc_server.py --serial DEVICE --baud N [--dir FOLDER]

Serial needs pyserial (pip install pyserial); TCP needs only the standard
library.
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import socket
import struct
import sys
import tempfile
import time
import zlib
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger("sgc_server")

# --- Protocol constants (keep in step with sgc4-protocol.md and the C side) ---

PROTOCOL_VERSION_MAJOR = 0
PROTOCOL_VERSION_MINOR = 1
SERVER_NAME = b"SGC Server (sgc_server.py)"

MAGIC = b"SG"
HEADER_SIZE = 6  # magic, type, seq, length
CRC_SIZE = 4
RESPONSE_FLAG = 0x80

DEFAULT_MAX_PAYLOAD = 1024  # until HELLO has been answered
MIN_MAX_PAYLOAD = 256
SERVER_MAX_PAYLOAD = 4096

CMD_HELLO = 0x01
CMD_STAT = 0x02
CMD_LIST = 0x03
CMD_QUERY = 0x04
CMD_READ = 0x05
CMD_WRITE_BEGIN = 0x06
CMD_WRITE_DATA = 0x07
CMD_WRITE_END = 0x08
CMD_DELETE = 0x09
CMD_BYE = 0x0A

COMMAND_NAMES = {
    CMD_HELLO: "HELLO",
    CMD_STAT: "STAT",
    CMD_LIST: "LIST",
    CMD_QUERY: "QUERY",
    CMD_READ: "READ",
    CMD_WRITE_BEGIN: "WRITE_BEGIN",
    CMD_WRITE_DATA: "WRITE_DATA",
    CMD_WRITE_END: "WRITE_END",
    CMD_DELETE: "DELETE",
    CMD_BYE: "BYE",
}

STATUS_OK = 0
STATUS_UNKNOWN_COMMAND = 1
STATUS_BAD_REQUEST = 2
STATUS_VERSION_MISMATCH = 3
STATUS_NOT_FOUND = 4
STATUS_EXISTS = 5
STATUS_NO_SPACE = 6
STATUS_BAD_NAME = 7
STATUS_NO_WRITE_OPEN = 8
STATUS_CHECKSUM_MISMATCH = 9
STATUS_IO_ERROR = 10

STATUS_NAMES = {
    STATUS_OK: "OK",
    STATUS_UNKNOWN_COMMAND: "UNKNOWN_COMMAND",
    STATUS_BAD_REQUEST: "BAD_REQUEST",
    STATUS_VERSION_MISMATCH: "VERSION_MISMATCH",
    STATUS_NOT_FOUND: "NOT_FOUND",
    STATUS_EXISTS: "EXISTS",
    STATUS_NO_SPACE: "NO_SPACE",
    STATUS_BAD_NAME: "BAD_NAME",
    STATUS_NO_WRITE_OPEN: "NO_WRITE_OPEN",
    STATUS_CHECKSUM_MISMATCH: "CHECKSUM_MISMATCH",
    STATUS_IO_ERROR: "IO_ERROR",
}

WRITE_FLAG_OVERWRITE = 0x01

MAX_FILE_NAME = 31
MAX_SAVE_NAME = 12  # BUP header field size; the spec says 11, see README
MAX_COMMENT = 10
MAX_LIST_COUNT = 0xFFFF
U32_MAX = 0xFFFFFFFF

# Pause between bytes the server sends over serial, in microseconds, in case
# the Saturn's one-byte receiver can't keep up (spec section 8). Fixed, not a
# command-line option; 0 = no pacing. Tune on hardware.
SERIAL_GAP_US = 0

# Timeouts in seconds (spec section 7, proposed)
SERIAL_INTER_BYTE_TIMEOUT = 0.1
TCP_INTER_BYTE_TIMEOUT = 2.0
TCP_IDLE_TIMEOUT = 600.0

# --- .BUP file format (SGC's bup_header.h; 64-byte header, big-endian) ---

BUP_EXTENSION = ".BUP"
BUP_HEADER_SIZE = 64
BUP_MAGIC = b"Vmem"
BUP_OFFSET_SAVE_NAME = 16
BUP_OFFSET_COMMENT = 28
BUP_OFFSET_LANGUAGE = 39
BUP_OFFSET_DATE = 40
BUP_OFFSET_DATA_SIZE = 44
BUP_OFFSET_BLOCK_SIZE = 48
BUP_OFFSET_DATE2 = 52
BUP_SAVE_NAME_FIELD = 12
BUP_COMMENT_FIELD = 11

TEMP_PREFIX = ".sgc_server-"
TEMP_SUFFIX = ".tmp"


def crc32(data: bytes, value: int = 0) -> int:
    """CRC-32 (IEEE 802.3 / zlib), as in spec section 2."""
    return zlib.crc32(data, value) & U32_MAX


# --- Payload encoding ---


class BadRequest(Exception):
    """A request payload that doesn't parse."""


class PayloadReader:
    """Reads big-endian fields from a request payload."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def take(self, size: int) -> bytes:
        if self.pos + size > len(self.data):
            raise BadRequest("payload too short")
        chunk = self.data[self.pos : self.pos + size]
        self.pos += size
        return chunk

    def u8(self) -> int:
        return self.take(1)[0]

    def u16(self) -> int:
        return struct.unpack(">H", self.take(2))[0]

    def u32(self) -> int:
        return struct.unpack(">I", self.take(4))[0]

    def str8(self) -> bytes:
        return self.take(self.u8())

    def rest(self) -> bytes:
        return self.take(len(self.data) - self.pos)

    def end(self) -> None:
        if self.pos != len(self.data):
            raise BadRequest("unexpected bytes at end of payload")


def pack_str8(value: bytes) -> bytes:
    return bytes([len(value)]) + value


@dataclass
class SaveMeta:
    """The protocol's META record."""

    file_name: bytes
    save_name: bytes
    comment: bytes
    language: int
    timestamp: int
    data_size: int
    block_size: int
    data_crc: int

    def pack(self) -> bytes:
        return (
            pack_str8(self.file_name)
            + pack_str8(self.save_name)
            + pack_str8(self.comment)
            + struct.pack(
                ">BIIHI",
                self.language,
                self.timestamp,
                self.data_size,
                self.block_size,
                self.data_crc,
            )
        )

    @staticmethod
    def unpack(reader: PayloadReader) -> "SaveMeta":
        return SaveMeta(
            file_name=reader.str8(),
            save_name=reader.str8(),
            comment=reader.str8(),
            language=reader.u8(),
            timestamp=reader.u32(),
            data_size=reader.u32(),
            block_size=reader.u16(),
            data_crc=reader.u32(),
        )


def is_valid_file_name(name: bytes) -> bool:
    """Spec section 10: no paths, no '..', no NUL or control characters."""
    if not name or len(name) > MAX_FILE_NAME:
        return False
    if b"/" in name or b"\\" in name or b".." in name:
        return False
    for byte in name:
        if byte < 0x20 or byte == 0x7F:
            return False
    return True


def show_name(name: bytes) -> str:
    """A file name for the log (names may be Shift-JIS or junk)."""
    return name.decode("ascii", errors="backslashreplace")


def cut_at_nul(field: bytes) -> bytes:
    end = field.find(b"\0")
    if end < 0:
        return field
    return field[:end]


def build_bup_header(meta: SaveMeta) -> bytes:
    header = bytearray(BUP_HEADER_SIZE)
    header[0:4] = BUP_MAGIC
    name_end = BUP_OFFSET_SAVE_NAME + len(meta.save_name)
    header[BUP_OFFSET_SAVE_NAME:name_end] = meta.save_name
    comment_end = BUP_OFFSET_COMMENT + len(meta.comment)
    header[BUP_OFFSET_COMMENT:comment_end] = meta.comment
    header[BUP_OFFSET_LANGUAGE] = meta.language
    struct.pack_into(">I", header, BUP_OFFSET_DATE, meta.timestamp)
    struct.pack_into(">I", header, BUP_OFFSET_DATA_SIZE, meta.data_size)
    struct.pack_into(">H", header, BUP_OFFSET_BLOCK_SIZE, meta.block_size)
    struct.pack_into(">I", header, BUP_OFFSET_DATE2, meta.timestamp)
    return bytes(header)


# --- The save folder ---


class SaveFolder:
    """The --dir folder: <fileName>.BUP files, read from their headers."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._crc_cache: dict[str, tuple[int, int, int]] = {}
        self._warned: set[str] = set()

    def _scan(self) -> dict[bytes, str]:
        """fileName -> path of every .BUP file, any case of the extension."""
        found: dict[bytes, str] = {}
        for entry in sorted(os.scandir(self.path), key=lambda e: e.name):
            if not entry.is_file():
                continue
            if not entry.name.upper().endswith(BUP_EXTENSION):
                continue
            file_name = os.fsencode(entry.name[: -len(BUP_EXTENSION)])
            if not is_valid_file_name(file_name):
                self._warn_once(entry.path, "name can't be served")
                continue
            if file_name not in found:
                found[file_name] = entry.path
        return found

    def _warn_once(self, path: str, reason: str) -> None:
        if path not in self._warned:
            self._warned.add(path)
            log.warning("Skipping %s: %s", path, reason)

    def find(self, file_name: bytes) -> Optional[str]:
        return self._scan().get(file_name)

    def _data_crc(self, path: str) -> int:
        info = os.stat(path)
        cached = self._crc_cache.get(path)
        if cached and cached[0] == info.st_mtime_ns and cached[1] == info.st_size:
            return cached[2]
        value = 0
        with open(path, "rb") as file:
            file.seek(BUP_HEADER_SIZE)
            while True:
                chunk = file.read(65536)
                if not chunk:
                    break
                value = crc32(chunk, value)
        self._crc_cache[path] = (info.st_mtime_ns, info.st_size, value)
        return value

    def read_meta(self, file_name: bytes, path: str) -> Optional[SaveMeta]:
        """META for one .BUP file, or None if its header is bad."""
        with open(path, "rb") as file:
            header = file.read(BUP_HEADER_SIZE)
            file.seek(0, os.SEEK_END)
            file_size = file.tell()
        if len(header) < BUP_HEADER_SIZE or header[0:4] != BUP_MAGIC:
            self._warn_once(path, "not a .BUP file (no Vmem header)")
            return None
        name_end = BUP_OFFSET_SAVE_NAME + BUP_SAVE_NAME_FIELD
        comment_end = BUP_OFFSET_COMMENT + BUP_COMMENT_FIELD
        header_data_size = struct.unpack_from(">I", header, BUP_OFFSET_DATA_SIZE)[0]
        data_size = file_size - BUP_HEADER_SIZE
        if header_data_size != data_size:
            self._warn_once(
                path,
                f"header says {header_data_size} data bytes, file has "
                f"{data_size}; serving the file's (not skipped)",
            )
        return SaveMeta(
            file_name=file_name,
            save_name=cut_at_nul(header[BUP_OFFSET_SAVE_NAME:name_end]),
            comment=cut_at_nul(header[BUP_OFFSET_COMMENT:comment_end])[:MAX_COMMENT],
            language=header[BUP_OFFSET_LANGUAGE],
            timestamp=struct.unpack_from(">I", header, BUP_OFFSET_DATE)[0],
            data_size=data_size,
            block_size=struct.unpack_from(">H", header, BUP_OFFSET_BLOCK_SIZE)[0],
            data_crc=self._data_crc(path),
        )

    def list(self) -> list[SaveMeta]:
        saves = []
        for file_name, path in self._scan().items():
            meta = self.read_meta(file_name, path)
            if meta:
                saves.append(meta)
        saves.sort(key=lambda meta: meta.file_name)
        if len(saves) > MAX_LIST_COUNT:
            log.warning("%d saves, only the first %d are listed", len(saves), MAX_LIST_COUNT)
            saves = saves[:MAX_LIST_COUNT]
        return saves

    def path_for_new(self, file_name: bytes) -> str:
        return os.path.join(self.path, os.fsdecode(file_name) + BUP_EXTENSION)


# --- An open write (WRITE_BEGIN .. WRITE_END) ---


class OpenWrite:
    def __init__(self, folder: SaveFolder, meta: SaveMeta, overwrite: bool) -> None:
        self.meta = meta
        self.overwrite = overwrite
        self.received = 0
        self.crc = 0
        self.next_report = 25
        handle, self.temp_path = tempfile.mkstemp(
            prefix=TEMP_PREFIX, suffix=TEMP_SUFFIX, dir=folder.path
        )
        self.file = os.fdopen(handle, "wb")
        self.file.write(build_bup_header(meta))

    def add(self, data: bytes) -> None:
        self.file.write(data)
        self.received += len(data)
        self.crc = crc32(data, self.crc)
        if self.meta.data_size == 0:
            return
        percent = self.received * 100 // self.meta.data_size
        if percent >= self.next_report:
            log.info("  %s: %d%% (%d/%d bytes)", show_name(self.meta.file_name),
                     percent, self.received, self.meta.data_size)
            self.next_report = (percent // 25 + 1) * 25

    def finish(self, destination: str) -> None:
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.close()
        os.replace(self.temp_path, destination)

    def cancel(self) -> None:
        if not self.file.closed:
            self.file.close()
        try:
            os.remove(self.temp_path)
        except FileNotFoundError:
            pass


# --- Protocol session ---


def build_frame(frame_type: int, seq: int, payload: bytes) -> bytes:
    body = MAGIC + struct.pack(">BBH", frame_type, seq, len(payload)) + payload
    return body + struct.pack(">I", crc32(body))


class Session:
    """One Saturn's session: runs requests and keeps the state the spec asks for."""

    def __init__(self, folder: SaveFolder) -> None:
        self.folder = folder
        self.max_payload = DEFAULT_MAX_PAYLOAD
        self.last_seq: Optional[int] = None
        self.last_type: Optional[int] = None
        self.last_response: Optional[bytes] = None
        self.write: Optional[OpenWrite] = None
        self.close_requested = False

    def cancel_write(self, reason: str) -> None:
        if self.write:
            log.info("Cancelling unfinished write of %s (%s)",
                     show_name(self.write.meta.file_name), reason)
            self.write.cancel()
            self.write = None

    def handle(self, frame_type: int, seq: int, payload: bytes) -> bytes:
        """Runs one request frame and returns the response frame."""
        name = COMMAND_NAMES.get(frame_type, f"0x{frame_type:02X}")

        if frame_type != CMD_HELLO and seq == self.last_seq and frame_type == self.last_type:
            log.info("Retry of %s (seq %d): sending the stored response again", name, seq)
            return self.last_response

        try:
            response = self._run(frame_type, payload)
        except BadRequest as error:
            log.warning("%s: bad request: %s", name, error)
            response = bytes([STATUS_BAD_REQUEST])
        except OSError as error:
            log.error("%s: I/O error: %s", name, error)
            response = bytes([STATUS_IO_ERROR])

        status = response[0]
        if status != STATUS_OK:
            log.info("%s -> %s", name, STATUS_NAMES.get(status, status))

        frame = build_frame(frame_type | RESPONSE_FLAG, seq, response)
        if frame_type == CMD_HELLO:
            self.last_seq = self.last_type = self.last_response = None
        else:
            self.last_seq, self.last_type, self.last_response = seq, frame_type, frame
        return frame

    def _run(self, frame_type: int, payload: bytes) -> bytes:
        reader = PayloadReader(payload)
        handlers = {
            CMD_HELLO: self._hello,
            CMD_STAT: self._stat,
            CMD_LIST: self._list,
            CMD_QUERY: self._query,
            CMD_READ: self._read,
            CMD_WRITE_BEGIN: self._write_begin,
            CMD_WRITE_DATA: self._write_data,
            CMD_WRITE_END: self._write_end,
            CMD_DELETE: self._delete,
            CMD_BYE: self._bye,
        }
        handler = handlers.get(frame_type)
        if not handler:
            log.warning("Unknown command 0x%02X", frame_type)
            return bytes([STATUS_UNKNOWN_COMMAND])
        return handler(reader)

    def _hello(self, reader: PayloadReader) -> bytes:
        major = reader.u8()
        minor = reader.u8()
        offered = reader.u16()
        client = reader.str8()
        reader.end()
        log.info("HELLO from %r, protocol %d.%d, max payload %d",
                 client.decode("ascii", errors="replace"), major, minor, offered)
        self.cancel_write("HELLO")
        if major != PROTOCOL_VERSION_MAJOR:
            log.warning("Protocol version mismatch: Saturn %d.%d, server %d.%d",
                        major, minor, PROTOCOL_VERSION_MAJOR, PROTOCOL_VERSION_MINOR)
            return bytes([STATUS_VERSION_MISMATCH, PROTOCOL_VERSION_MAJOR,
                          PROTOCOL_VERSION_MINOR])
        if offered < MIN_MAX_PAYLOAD:
            raise BadRequest(f"max payload {offered} is below {MIN_MAX_PAYLOAD}")
        self.max_payload = min(offered, SERVER_MAX_PAYLOAD)
        return (
            struct.pack(">BBBH", STATUS_OK, PROTOCOL_VERSION_MAJOR,
                        PROTOCOL_VERSION_MINOR, self.max_payload)
            + pack_str8(SERVER_NAME)
        )

    def _stat(self, reader: PayloadReader) -> bytes:
        reader.end()
        usage = shutil.disk_usage(self.folder.path)
        return struct.pack(">BIIII", STATUS_OK, min(usage.total, U32_MAX),
                           min(usage.free, U32_MAX), 1, U32_MAX)

    def _list(self, reader: PayloadReader) -> bytes:
        start = reader.u16()
        max_entries = reader.u8()
        reader.end()
        saves = self.folder.list()
        entries = b""
        count = 0
        room = self.max_payload - 4  # status, totalCount, entryCount
        for meta in saves[start:]:
            if count >= max_entries:
                break
            packed = meta.pack()
            if len(entries) + len(packed) > room:
                break
            entries += packed
            count += 1
        log.info("LIST from %d: %d of %d saves", start, count, len(saves))
        return struct.pack(">BHB", STATUS_OK, len(saves), count) + entries

    def _named_save(self, file_name: bytes) -> tuple[Optional[int], Optional[str]]:
        """(error status or None, path)."""
        if not is_valid_file_name(file_name):
            return STATUS_BAD_NAME, None
        path = self.folder.find(file_name)
        if not path:
            return STATUS_NOT_FOUND, None
        return None, path

    def _query(self, reader: PayloadReader) -> bytes:
        file_name = reader.str8()
        reader.end()
        log.info("QUERY %s", show_name(file_name))
        error, path = self._named_save(file_name)
        if error is not None:
            return bytes([error])
        meta = self.folder.read_meta(file_name, path)
        if not meta:
            return bytes([STATUS_NOT_FOUND])
        return bytes([STATUS_OK]) + meta.pack()

    def _read(self, reader: PayloadReader) -> bytes:
        file_name = reader.str8()
        offset = reader.u32()
        length = reader.u16()
        reader.end()
        error, path = self._named_save(file_name)
        if error is not None:
            return bytes([error])
        if length > self.max_payload - 1:
            raise BadRequest(f"length {length} doesn't fit in the payload")
        data_size = os.path.getsize(path) - BUP_HEADER_SIZE
        if offset > data_size:
            raise BadRequest(f"offset {offset} past the end ({data_size} bytes)")
        with open(path, "rb") as file:
            file.seek(BUP_HEADER_SIZE + offset)
            data = file.read(length)
        end = offset + len(data)
        if offset == 0 or end == data_size:
            log.info("READ %s: %d-%d of %d bytes", show_name(file_name), offset, end, data_size)
        return bytes([STATUS_OK]) + data

    def _write_begin(self, reader: PayloadReader) -> bytes:
        flags = reader.u8()
        meta = SaveMeta.unpack(reader)
        reader.end()
        overwrite = bool(flags & WRITE_FLAG_OVERWRITE)
        log.info("WRITE_BEGIN %s, %d bytes%s", show_name(meta.file_name), meta.data_size,
                 ", overwrite" if overwrite else "")
        self.cancel_write("new WRITE_BEGIN")
        if not is_valid_file_name(meta.file_name):
            return bytes([STATUS_BAD_NAME])
        if len(meta.save_name) > MAX_SAVE_NAME or len(meta.comment) > MAX_COMMENT:
            raise BadRequest("save name or comment too long")
        if not overwrite and self.folder.find(meta.file_name):
            return bytes([STATUS_EXISTS])
        if BUP_HEADER_SIZE + meta.data_size > shutil.disk_usage(self.folder.path).free:
            return bytes([STATUS_NO_SPACE])
        self.write = OpenWrite(self.folder, meta, overwrite)
        return bytes([STATUS_OK])

    def _write_data(self, reader: PayloadReader) -> bytes:
        offset = reader.u32()
        data = reader.rest()
        if not self.write:
            return bytes([STATUS_NO_WRITE_OPEN])
        if offset != self.write.received:
            raise BadRequest(f"offset {offset}, expected {self.write.received}")
        if self.write.received + len(data) > self.write.meta.data_size:
            raise BadRequest("more data than the save's size")
        self.write.add(data)
        return bytes([STATUS_OK])

    def _write_end(self, reader: PayloadReader) -> bytes:
        total_size = reader.u32()
        data_crc = reader.u32()
        reader.end()
        write = self.write
        if not write:
            return bytes([STATUS_NO_WRITE_OPEN])
        self.write = None
        name = show_name(write.meta.file_name)
        if (total_size != write.received or total_size != write.meta.data_size
                or data_crc != write.crc):
            log.warning("WRITE_END %s: save is %d bytes, got %d bytes CRC %08X, "
                        "Saturn says %d bytes CRC %08X", name, write.meta.data_size,
                        write.received, write.crc, total_size, data_crc)
            write.cancel()
            return bytes([STATUS_CHECKSUM_MISMATCH])
        existing = self.folder.find(write.meta.file_name)
        if existing and not write.overwrite:
            write.cancel()
            return bytes([STATUS_EXISTS])
        destination = existing or self.folder.path_for_new(write.meta.file_name)
        try:
            write.finish(destination)
        except OSError:
            write.cancel()
            raise
        log.info("WRITE_END %s: saved %s (%d bytes)", name, destination, total_size)
        return bytes([STATUS_OK])

    def _delete(self, reader: PayloadReader) -> bytes:
        file_name = reader.str8()
        reader.end()
        log.info("DELETE %s", show_name(file_name))
        error, path = self._named_save(file_name)
        if error is not None:
            return bytes([error])
        os.remove(path)
        return bytes([STATUS_OK])

    def _bye(self, reader: PayloadReader) -> bytes:
        reader.end()
        log.info("BYE")
        self.cancel_write("BYE")
        self.close_requested = True
        return bytes([STATUS_OK])


# --- Transports ---


class ConnectionClosed(Exception):
    """The other end went away (TCP) or the port failed (serial)."""


class IdleTimeout(Exception):
    """No request for too long."""


class TcpTransport:
    def __init__(self, connection: socket.socket) -> None:
        self.connection = connection
        self.inter_byte_timeout = TCP_INTER_BYTE_TIMEOUT
        self.idle_timeout: Optional[float] = TCP_IDLE_TIMEOUT

    def read(self, size: int, timeout: Optional[float]) -> bytes:
        """Up to size bytes; b'' on timeout."""
        self.connection.settimeout(timeout)
        try:
            data = self.connection.recv(size)
        except socket.timeout:
            return b""
        except OSError as error:
            raise ConnectionClosed(str(error)) from error
        if not data:
            raise ConnectionClosed("connection closed")
        return data

    def write(self, data: bytes) -> None:
        try:
            self.connection.sendall(data)
        except OSError as error:
            raise ConnectionClosed(str(error)) from error


class SerialTransport:
    def __init__(self, port) -> None:
        self.port = port  # a pyserial Serial
        self.inter_byte_timeout = SERIAL_INTER_BYTE_TIMEOUT
        self.idle_timeout: Optional[float] = None  # wait for requests forever

    def read(self, size: int, timeout: Optional[float]) -> bytes:
        try:
            self.port.timeout = timeout
            data = self.port.read(1)
            if not data:
                return b""
            waiting = self.port.in_waiting
            if waiting and size > 1:
                data += self.port.read(min(waiting, size - 1))
            return data
        except Exception as error:  # pyserial raises SerialException and OSError
            raise ConnectionClosed(str(error)) from error

    def write(self, data: bytes) -> None:
        try:
            if SERIAL_GAP_US <= 0:
                self.port.write(data)
                self.port.flush()
                return
            # Busy-wait: time.sleep() can't time microseconds.
            gap_ns = SERIAL_GAP_US * 1000
            for index in range(len(data)):
                self.port.write(data[index : index + 1])
                self.port.flush()
                deadline = time.perf_counter_ns() + gap_ns
                while time.perf_counter_ns() < deadline:
                    pass
        except Exception as error:
            raise ConnectionClosed(str(error)) from error


class FrameReader:
    """Finds and checks request frames in the byte stream (spec section 3)."""

    def __init__(self, transport) -> None:
        self.transport = transport
        self.buffer = bytearray()

    def _fill(self, timeout: Optional[float]) -> bool:
        data = self.transport.read(4096, timeout)
        self.buffer += data
        return bool(data)

    def _take(self, size: int) -> Optional[bytes]:
        """size bytes, each within the inter-byte timeout, or None."""
        while len(self.buffer) < size:
            if not self._fill(self.transport.inter_byte_timeout):
                return None
        chunk = bytes(self.buffer[:size])
        del self.buffer[:size]
        return chunk

    def _sync(self) -> None:
        """Drops bytes until the buffer starts with the magic."""
        skipped = 0
        while True:
            start = self.buffer.find(MAGIC)
            if start >= 0:
                break
            keep = 1 if self.buffer.endswith(MAGIC[:1]) else 0
            skipped += len(self.buffer) - keep
            del self.buffer[: len(self.buffer) - keep]
            if not self._fill(self.transport.idle_timeout):
                raise IdleTimeout()
        skipped += start
        del self.buffer[:start]
        if skipped:
            log.info("Skipped %d bytes before a frame (noise)", skipped)

    def read_frame(self, max_payload: int) -> Optional[tuple[int, int, bytes]]:
        """(type, seq, payload) of the next good frame, or None if one was dropped."""
        self._sync()
        header = self._take(HEADER_SIZE)
        if header is None:
            log.warning("Dropped frame: timeout inside the header")
            self.buffer.clear()
            return None
        frame_type, seq, length = struct.unpack(">BBH", header[2:])
        if length > max_payload:
            log.warning("Dropped frame: payload length %d over the maximum %d", length, max_payload)
            self.buffer[:0] = header[1:]  # look for the next magic after this one
            return None
        rest = self._take(length + CRC_SIZE)
        if rest is None:
            log.warning("Dropped frame (type 0x%02X, seq %d): timeout inside the frame",
                        frame_type, seq)
            self.buffer.clear()
            return None
        payload = rest[:length]
        received_crc = struct.unpack(">I", rest[length:])[0]
        if crc32(header + payload) != received_crc:
            log.warning("Dropped frame (type 0x%02X, seq %d): bad CRC", frame_type, seq)
            return None
        return frame_type, seq, payload


def run_session(transport, folder: SaveFolder, until_bye: bool) -> None:
    """Answers requests until the connection ends (or BYE, if until_bye)."""
    session = Session(folder)
    reader = FrameReader(transport)
    try:
        while True:
            frame = reader.read_frame(session.max_payload)
            if frame is None:
                continue
            frame_type, seq, payload = frame
            transport.write(session.handle(frame_type, seq, payload))
            if session.close_requested:
                session.close_requested = False
                if until_bye:
                    return
    finally:
        session.cancel_write("session ended")


def serve_tcp(address: str, folder: SaveFolder) -> None:
    host, separator, port_text = address.rpartition(":")
    if not separator or not port_text.isdigit():
        raise SystemExit(f"--tcp: expected HOST:PORT, got {address!r}")
    host = host.strip("[]")
    listener = socket.create_server((host, int(port_text)), backlog=1)
    log.info("Listening on %s:%s, serving %s", host, port_text, folder.path)
    with listener:
        while True:
            connection, peer = listener.accept()
            log.info("Connection from %s:%d", peer[0], peer[1])
            with connection:
                try:
                    run_session(TcpTransport(connection), folder, until_bye=True)
                    log.info("Session ended (BYE), closing the connection")
                except ConnectionClosed as error:
                    log.info("Connection closed: %s", error)
                except IdleTimeout:
                    log.info("No request for %d minutes, closing the connection",
                             TCP_IDLE_TIMEOUT // 60)


def serve_serial(device: str, baud: int, folder: SaveFolder) -> None:
    try:
        import serial  # pyserial
    except ImportError:
        raise SystemExit("--serial needs pyserial: pip install pyserial")
    port = serial.Serial(device, baudrate=baud, bytesize=8, parity="N", stopbits=1)
    log.info("Serial %s at %d baud (8N1), serving %s", device, baud, folder.path)
    with port:
        try:
            # After BYE the port stays open and waits for the next HELLO.
            run_session(SerialTransport(port), folder, until_bye=False)
        except ConnectionClosed as error:
            raise SystemExit(f"Serial port error: {error}")


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description="Serve a folder of .BUP saves to Save Game Copier on the Saturn.")
    transport = parser.add_mutually_exclusive_group(required=True)
    transport.add_argument("--tcp", metavar="HOST:PORT",
                           help="listen for the NetLink (or Yabause) on HOST:PORT; SGC uses 21319")
    transport.add_argument("--serial", metavar="DEVICE", help="serial port, e.g. /dev/ttyUSB0")
    parser.add_argument("--baud", type=int,
                        help="serial rate (required with --serial; the Saturn's rate "
                             "is not confirmed yet)")
    parser.add_argument("--dir", default=".",
                        help="folder of .BUP saves to serve (default: current directory)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        datefmt="%H:%M:%S")
    if not os.path.isdir(args.dir):
        parser.error(f"--dir: {args.dir} is not a folder")
    if args.serial and not args.baud:
        parser.error("--serial needs --baud")
    if args.tcp and args.baud:
        parser.error("--baud is only for --serial")
    folder = SaveFolder(os.path.abspath(args.dir))

    try:
        if args.tcp:
            serve_tcp(args.tcp, folder)
        else:
            serve_serial(args.serial, args.baud, folder)
    except KeyboardInterrupt:
        log.info("Stopped")


if __name__ == "__main__":
    main()
