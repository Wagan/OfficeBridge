# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026
"""Bounded RFC 8010 subset for the OfficeBridge PDF gateway."""
import asyncio
import re
import struct
import time
from fastapi import Response

MAX_HEADER = 65536
OPERATIONS = (2, 4, 5, 6, 8, 9, 10, 11)
CHARSET = ("attributes-charset", 71, b"utf-8")
LANGUAGE = ("attributes-natural-language", 72, b"en")


class Fault(Exception):
    def __init__(self, status):
        self.status = status


def require(condition, status=0x0400):
    if not condition:
        raise Fault(status)


def integer(n):
    return struct.pack(">i", n)


def group(section, *attributes):
    result = bytearray([section])
    for key, tag, *values in attributes:
        name = key.encode("ascii")
        for value in values:
            if isinstance(value, int):
                value = integer(value)
            result += struct.pack(">BH", tag, len(name)) + name
            result += struct.pack(">H", len(value)) + value
            name = b""
    return bytes(result)


def reply(header, status=0, groups=b""):
    version, _, rid = header
    if status == 0x0503:
        version = b"\x02\x00"
    data = struct.pack(">2sHi", version, status, rid)
    return Response(data + group(1, CHARSET, LANGUAGE) + groups + b"\x03",
                    media_type="application/ipp")


class Reader:
    """Consume only the attribute prefix. Retain the first document slice."""
    def __init__(self, request, idle, total):
        self.stream = aiter(request.stream())
        self.deadline = time.monotonic() + total
        self.idle = idle
        self.chunk = memoryview(b"")
        self.used = 0

    async def next_chunk(self):
        async with asyncio.timeout(self.idle):
            data = await anext(self.stream, b"")
            if time.monotonic() >= self.deadline:
                raise TimeoutError
            return data

    async def take(self, n):
        self.used += n
        require(self.used <= MAX_HEADER, 0x0408)
        out = bytearray()
        while len(out) < n:
            if not self.chunk:
                self.chunk = memoryview(await self.next_chunk())
                require(self.chunk)
            size = n - len(out)
            out.extend(self.chunk[:size])
            self.chunk = self.chunk[size:]
        return bytes(out)

    async def field(self, maximum):
        size = int.from_bytes(await self.take(2))
        require(size <= maximum, 0x0409)
        return await self.take(size)

    async def attributes(self):
        require(await self.take(1) == b"\x01")
        section = 1
        attrs = {}
        previous = None
        for _ in range(512):
            tag = (await self.take(1))[0]
            if tag == 3:
                require(previous and list(attrs)[:2] == [CHARSET[0], LANGUAGE[0]])
                require(attrs[CHARSET[0]] == (71, b"utf-8"), 0x040d)
                require(attrs[LANGUAGE[0]][0] == 72 and attrs[LANGUAGE[0]][1])
                return attrs
            if tag == 2:
                require(section == 1 and len(attrs) >= 2)
                section, previous = 2, None
                continue
            require(tag in (16, 18, 19, 33, 34, 35, 48, 49, 50, 51, 53, 54,
                            65, 66, 68, 69, 70, 71, 72, 73), 0x040b)
            name = await self.field(255)
            value = await self.field(32767)
            if not name:
                require(previous == ("requested-attributes", 68) and tag == 68)
                continue
            require(re.fullmatch(rb"[a-z0-9._-]+", name))
            key = name.decode("ascii")
            require(key not in attrs)
            if key in ("printer-uri", "job-uri", "job-id", "last-document", "document-format",
                       "attributes-charset", "attributes-natural-language", "requesting-user-name"):
                require(section == 1)
            if tag in (16, 18, 19):
                require(not value)
            if tag in (33, 35):
                require(len(value) == 4)
            if tag == 34:
                require(value in (b"\x00", b"\x01"))
            if tag == 50:
                require(len(value) == 9)
            previous = key, tag
            attrs[key] = tag, value
        raise Fault(0x0408)

    async def document(self):
        if self.chunk:
            yield self.chunk
        while chunk := await self.next_chunk():
            yield chunk


def get(attrs, key, tag, default=None):
    if key not in attrs:
        return default
    actual, value = attrs[key]
    require(actual == tag, 0x040b)
    return int.from_bytes(value, signed=True) if tag in (33, 35) else value
