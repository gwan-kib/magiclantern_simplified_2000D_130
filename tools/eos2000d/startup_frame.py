"""Bounded scratch lifetime at the exact 2000D.110 cstart stop, QEMU only.

All offsets below refer to docs/2000D-110/startup-frame.md. Code, the saved
register packet and the mailbox stay on the test device. This is never an
allocator or a reservation for a resident module.
"""
import hashlib
import struct

START, TOP = 0x688, 0x1000
TABLE, TABLE_END, STACK = 0x700, 0xb00, 0xc00
PAINT = b"\xee" * (TOP - START)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def crc_table():
    """Independent reference for the complete 256-word ML CRC table."""
    words = []
    for i in range(256):
        for _ in range(8):
            i = (i >> 1) ^ (0xedb88320 if i & 1 else 0)
        words.append(i)
    return struct.pack("<256I", *words)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def observe(data, sp, *, filled):
    """Check both untouched bands, transient BSS and real stack activity."""
    require(len(data) == len(PAINT) and data[:TABLE-START] == PAINT[:TABLE-START]
            and data[TABLE_END-START:STACK-START] == PAINT[TABLE_END-START:STACK-START],
            "startup frame guard damaged")
    table = data[TABLE-START:TABLE_END-START]
    require(table == (crc_table() if filled else bytes(1024)), "unexpected CRC workspace")
    stack = data[STACK-START:]
    offset = next((i for i, value in enumerate(stack) if value != 0xee), None)
    require(type(sp) is int and STACK < sp < TOP and sp % 8 == 0 and
            offset is not None and offset >= 4 and ((STACK + offset) & ~3) <= sp,
            "invalid execution stack")
    return dict(sp=sp, lowest_word=(STACK+offset) & ~3, table=digest(table))


def reuse(data, sp, arg0, arg1, lr):
    """Canon's first cstart store replaces the top word with its saved LR."""
    require((sp, arg0, arg1, lr) == (0xf80, 0xf84, 0x78, 0x100100) and
            data == PAINT[:-4] + struct.pack("<I", lr), "missing Canon frame reuse")
    return digest(data)


def check(record):
    require(isinstance(record, dict) and record.get("before") == record.get("after") == digest(PAINT)
            and record.get("reuse") == digest(PAINT[:-4]+struct.pack("<I", 0x100100)),
            "incomplete stack lifetime")
    for key, expected in (("cleared", bytes(1024)), ("populated", crc_table())):
        event = record.get(key)
        require(isinstance(event, dict) and event.get("table") == digest(expected)
                and type(event.get("sp")) is int and type(event.get("lowest_word")) is int
                and STACK < event["lowest_word"] <= event["sp"] < TOP
                and event["lowest_word"] % 4 == 0 and event["sp"] % 8 == 0,
                "invalid transient frame observations")
