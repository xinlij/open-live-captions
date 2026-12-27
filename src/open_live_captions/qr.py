"""QR codes for links: byte mode, error correction level M, versions 1 to 9."""

from __future__ import annotations

from itertools import chain

Matrix = list[list[bool]]

# Per version: total codewords, blocks, error correction codewords per block,
# and alignment pattern positions.
_VERSIONS = {
    1: (26, 1, 10, []),
    2: (44, 1, 16, [6, 18]),
    3: (70, 1, 26, [6, 22]),
    4: (100, 2, 18, [6, 26]),
    5: (134, 2, 24, [6, 30]),
    6: (172, 4, 16, [6, 34]),
    7: (196, 4, 18, [6, 22, 38]),
    8: (242, 4, 22, [6, 24, 42]),
    9: (292, 5, 22, [6, 26, 46]),
}
_MASKS = [
    lambda x, y: (x + y) % 2,
    lambda x, y: y % 2,
    lambda x, y: x % 3,
    lambda x, y: (x + y) % 3,
    lambda x, y: (x // 3 + y // 2) % 2,
    lambda x, y: x * y % 2 + x * y % 3,
    lambda x, y: (x * y % 2 + x * y % 3) % 2,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2,
]
_QUIET_ZONE = 4


def svg(text: str) -> str:
    matrix = encode(text)
    size = len(matrix) + 2 * _QUIET_ZONE
    path = "".join(
        f"M{x + _QUIET_ZONE} {y + _QUIET_ZONE}h1v1h-1z"
        for y, row in enumerate(matrix)
        for x, dark in enumerate(row)
        if dark
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'shape-rendering="crispEdges"><path fill="#fff" d="M0 0h{size}v{size}H0z"/>'
        f'<path d="{path}"/></svg>'
    )


def encode(text: str) -> Matrix:
    """Return the modules of the smallest code that fits, True for dark."""
    data = text.encode()
    version = next((v for v in _VERSIONS if len(data) + 2 <= _capacity(v)), None)
    if version is None:
        raise ValueError("the text is too long for a QR code")
    _, blocks, ec_length, _ = _VERSIONS[version]
    codewords = _interleave(_pad(data, _capacity(version)), blocks, ec_length)
    candidates = (_draw(version, codewords, mask) for mask in range(len(_MASKS)))
    return min(candidates, key=_penalty)


def _capacity(version: int) -> int:
    """Data codewords. Mode and length use up two of them in byte mode."""
    total, blocks, ec_length, _ = _VERSIONS[version]
    return total - blocks * ec_length


def _pad(data: bytes, capacity: int) -> bytes:
    # Four bits of mode (0100, bytes), eight of length, the data, and a zero
    # terminator that completes the last byte.
    header_and_data = int.from_bytes(bytes([0b0100, len(data)]) + data)
    padded = (header_and_data << 4).to_bytes(len(data) + 2)
    filler = bytes([0xEC, 0x11]) * capacity
    return padded + filler[: capacity - len(padded)]


def _interleave(data: bytes, blocks: int, ec_length: int) -> bytes:
    short, longer = divmod(len(data), blocks)
    parts, start = [], 0
    for index in range(blocks):
        end = start + short + (index >= blocks - longer)
        parts.append(data[start:end])
        start = end
    corrections = [_error_correction(part, ec_length) for part in parts]
    body = (p[i] for i in range(short + 1) for p in parts if i < len(p))
    return bytes(chain(body, *zip(*corrections, strict=True)))


def _multiply(a: int, b: int) -> int:
    """Multiply in GF(256) with the QR polynomial."""
    product = 0
    for bit in range(7, -1, -1):
        product = (product << 1) ^ ((product >> 7) * 0x11D)
        product ^= ((b >> bit) & 1) * a
    return product


def _error_correction(data: bytes, length: int) -> bytes:
    generator, root = [0] * (length - 1) + [1], 1
    for _ in range(length):
        generator = [
            _multiply(c, root) ^ following
            for c, following in zip(generator, [*generator[1:], 0], strict=True)
        ]
        root = _multiply(root, 2)
    remainder = [0] * length
    for byte in data:
        factor = byte ^ remainder[0]
        remainder = [
            r ^ _multiply(g, factor)
            for r, g in zip([*remainder[1:], 0], generator, strict=True)
        ]
    return bytes(remainder)


def _with_checksum(value: int, polynomial: int, length: int) -> int:
    remainder = value << length
    while remainder.bit_length() > length:
        remainder ^= polynomial << (remainder.bit_length() - length - 1)
    return value << length | remainder


def _draw(version: int, codewords: bytes, mask: int) -> Matrix:
    size = 17 + 4 * version
    cells: list[list[bool | None]] = [[None] * size for _ in range(size)]

    def put(x: int, y: int, dark: bool) -> None:
        if 0 <= x < size and 0 <= y < size:
            cells[y][x] = dark

    for i in range(size):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)

    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                put(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))

    positions = _VERSIONS[version][3]
    corners = {(6, 6), (6, size - 7), (size - 7, 6)}
    for cx in positions:
        for cy in positions:
            if (cx, cy) not in corners:
                for dx in range(-2, 3):
                    for dy in range(-2, 3):
                        put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)

    # Level M is 00, so the format value is just the mask.
    format_bits = _with_checksum(mask, 0b10100110111, 10) ^ 0b101010000010010
    for i in range(15):
        dark = bool(format_bits >> i & 1)
        put(8, i + (i > 5) if i < 8 else size - 15 + i, dark)
        put(size - 1 - i if i < 8 else 14 - i + (i == 8), 8, dark)
    put(8, size - 8, True)

    if version >= 7:
        version_bits = _with_checksum(version, 0b1111100100101, 12)
        for i in range(18):
            dark = bool(version_bits >> i & 1)
            put(size - 11 + i % 3, i // 3, dark)
            put(i // 3, size - 11 + i % 3, dark)

    bits = (bool(byte >> bit & 1) for byte in codewords for bit in range(7, -1, -1))
    masked = _MASKS[mask]
    upward = True
    for right in chain(range(size - 1, 6, -2), range(5, 0, -2)):
        for y in range(size - 1, -1, -1) if upward else range(size):
            for x in (right, right - 1):
                if cells[y][x] is None:
                    # Some versions have a few modules more than codewords fill.
                    cells[y][x] = next(bits, False) ^ (masked(x, y) == 0)
        upward = not upward
    return [[bool(cell) for cell in row] for row in cells]


def _penalty(matrix: Matrix) -> int:
    """Score patterns that make a code hard to scan. Lower is better."""
    score = 0
    rows = ["".join("01"[cell] for cell in row) for row in matrix]
    columns = ["".join(column) for column in zip(*rows, strict=True)]
    for line in rows + columns:
        for run in line.replace("01", "0 1").replace("10", "1 0").split():
            if len(run) >= 5:
                score += len(run) - 2
        for i in range(len(line) - 10):
            if line[i : i + 11] in ("10111010000", "00001011101"):
                score += 40
    for above, below in zip(rows, rows[1:], strict=False):
        for i in range(len(above) - 1):
            if above[i : i + 2] == below[i : i + 2] in ("00", "11"):
                score += 3
    dark = sum(row.count("1") for row in rows) / len(rows) ** 2
    return score + int(abs(dark - 0.5) * 20) * 10
