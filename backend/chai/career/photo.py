"""Only the owner can supply a square, metadata-free PNG for the local printer."""

import base64
import struct
import zlib

from ..actors import require_owner
from ..errors import DomainError


def checked_png(encoded: str) -> bytes:
    """Check a canvas PNG, including chunk boundaries, checksums and bounded scanlines."""
    invalid = DomainError(422, "photo", "Choose a JPEG or PNG and crop it again.")
    try:
        png = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise invalid from None
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or not png.endswith(b"\0\0\0\0IEND\xaeB`\x82"):
        raise invalid
    offset = 8
    compressed = bytearray()
    while offset < len(png) - 12:
        size = int.from_bytes(png[offset : offset + 4])
        end = offset + 8 + size
        if end + 4 > len(png) - 12 or zlib.crc32(png[offset + 4 : end]) != int.from_bytes(
            png[end : end + 4]
        ):
            raise invalid
        kind = png[offset + 4 : offset + 8]
        data = png[offset + 8 : end]
        if offset == 8:
            if kind != b"IHDR" or size != 13:
                raise invalid
            # Eight-bit RGB or RGBA, standard compression and filters, no interlacing.
            color = data[9]
            if color not in (2, 6) or data != struct.pack(">IIBBBBB", 512, 512, 8, color, 0, 0, 0):
                raise invalid
        elif kind == b"IDAT" and data:
            compressed.extend(data)
        elif not (offset == 33 and kind == b"sRGB" and data == b"\0"):
            raise invalid
        offset = end + 4
    if not compressed:
        raise invalid
    stride = 512 * (3 if color == 2 else 4) + 1
    stream = zlib.decompressobj()
    try:
        rows = stream.decompress(compressed, 512 * stride + 1)
    except zlib.error:
        raise invalid from None
    if not stream.eof or stream.unused_data or len(rows) != 512 * stride or max(rows[::stride]) > 4:
        raise invalid
    return png


def photo_bytes(conn, version):
    """Read the exact portrait chosen for a CV, even after Profile changes."""
    require_owner("read a CV photo")
    if version is None:
        return None
    row = conn.execute("SELECT png FROM cv_photos WHERE version=?", (version,)).fetchone()
    if not row:
        raise DomainError(409, "changed", "The photo is missing. Choose a photo in Profile.")
    return row[0]
