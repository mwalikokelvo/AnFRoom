"""Original QR encoder (byte mode, error-correction level M, versions 1-10)
rendered as SVG. Written from the QR specification structure: Galois-field
Reed-Solomon, block interleaving, masking with penalty scoring, format and
version information. No third-party code; no network. Used by the app shelf
so a phone can scan a download without any external QR service (which would
leak the URL to a tracker)."""
from __future__ import annotations

# GF(256) with primitive polynomial x^8+x^4+x^3+x^2+1 (0x11d), generator 2.
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for i in range(len(result)):
            result[i] = _mul(result[i], root)
            if i + 1 < len(result):
                result[i] ^= result[i + 1]
        root = _mul(root, 0x02)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _mul(coef, factor)
    return result


# version -> (total codewords, ec codewords per block, [(blocks, data cw each), ...])
# Level M block table, versions 1-10.
_BLOCKS_M = {
    1: (26, 10, [(1, 16)]),
    2: (44, 16, [(1, 28)]),
    3: (70, 26, [(1, 44)]),
    4: (100, 18, [(2, 32)]),
    5: (134, 24, [(2, 43)]),
    6: (172, 16, [(4, 27)]),
    7: (196, 18, [(4, 31)]),
    8: (242, 22, [(2, 38), (2, 39)]),
    9: (292, 22, [(3, 36), (2, 37)]),
    10: (346, 26, [(4, 43), (1, 44)]),
}
_ALIGNMENT = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
    6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46],
    10: [6, 28, 50],
}
_REMAINDER_BITS = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0}


def _data_capacity(version):
    return sum(n * cw for n, cw in _BLOCKS_M[version][2])


def _encode_data(data: bytes, version):
    cap_bits = _data_capacity(version) * 8
    bits = []

    def put(value, length):
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    put(0b0100, 4)  # byte mode
    put(len(data), 8 if version <= 9 else 16)
    for b in data:
        put(b, 8)
    if len(bits) > cap_bits:
        raise ValueError("data too long for QR version")
    put(0, min(4, cap_bits - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    out = []
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits[i:i + 8]:
            byte = (byte << 1) | bit
        out.append(byte)
    pad = 0xEC
    while len(out) < _data_capacity(version):
        out.append(pad)
        pad ^= 0xEC ^ 0x11
    return out


def _interleave(data_cw, version):
    _, ec_len, groups = _BLOCKS_M[version]
    blocks, pos = [], 0
    for count, cw in groups:
        for _ in range(count):
            blocks.append(data_cw[pos:pos + cw])
            pos += cw
    divisor = _rs_divisor(ec_len)
    ecs = [_rs_remainder(b, divisor) for b in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        for b in blocks:
            if i < len(b):
                out.append(b[i])
    for i in range(ec_len):
        for e in ecs:
            out.append(e[i])
    return out


def _format_bits(mask):
    data = (0b00 << 3) | mask  # level M indicator = 00
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(version):
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return (version << 12) | rem


class _Matrix:
    def __init__(self, version):
        self.version = version
        self.size = version * 4 + 17
        self.mod = [[None] * self.size for _ in range(self.size)]
        self._function_patterns()

    def set(self, x, y, dark):
        if 0 <= x < self.size and 0 <= y < self.size:
            self.mod[y][x] = bool(dark)

    def _finder(self, cx, cy):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                dist = max(abs(dx), abs(dy))
                self.set(cx + dx, cy + dy, dist != 2 and dist != 4)

    def _function_patterns(self):
        s = self.size
        for i in range(s):
            self.set(6, i, i % 2 == 0)
            self.set(i, 6, i % 2 == 0)
        self._finder(3, 3)
        self._finder(s - 4, 3)
        self._finder(3, s - 4)
        coords = _ALIGNMENT[self.version]
        for cy in coords:
            for cx in coords:
                if (cx, cy) in ((6, 6), (6, s - 7), (s - 7, 6)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set(cx + dx, cy + dy,
                                 max(abs(dx), abs(dy)) != 1)
        # reserve format areas (filled later), dark module
        for i in range(9):
            if self.mod[8][i] is None:
                self.mod[8][i] = False
            if self.mod[i][8] is None:
                self.mod[i][8] = False
        for i in range(8):
            if self.mod[8][s - 1 - i] is None:
                self.mod[8][s - 1 - i] = False
            if self.mod[s - 1 - i][8] is None:
                self.mod[s - 1 - i][8] = False
        self.set(8, s - 8, True)
        if self.version >= 7:
            for i in range(18):
                bit = (_version_bits(self.version) >> i) & 1
                self.set(s - 11 + i % 3, i // 3, bit)
                self.set(i // 3, s - 11 + i % 3, bit)

    def place_data(self, codewords):
        bits = []
        for cw in codewords:
            for i in range(7, -1, -1):
                bits.append((cw >> i) & 1)
        bits.extend([0] * _REMAINDER_BITS[self.version])
        i = 0
        upward = True
        x = self.size - 1
        while x > 0:
            if x == 6:
                x -= 1
            rows = range(self.size - 1, -1, -1) if upward else range(self.size)
            for y in rows:
                for dx in (0, -1):
                    xx = x + dx
                    if self.mod[y][xx] is None:
                        self.mod[y][xx] = bool(bits[i]) if i < len(bits) else False
                        i += 1
            upward = not upward
            x -= 2

    def apply_mask(self, mask):
        s = self.size
        # data modules only: recompute function map by rebuilding template
        template = _Matrix(self.version)
        for y in range(s):
            for x in range(s):
                if template.mod[y][x] is not None:
                    continue
                if mask == 0:
                    flip = (x + y) % 2 == 0
                elif mask == 1:
                    flip = y % 2 == 0
                elif mask == 2:
                    flip = x % 3 == 0
                elif mask == 3:
                    flip = (x + y) % 3 == 0
                elif mask == 4:
                    flip = (x // 3 + y // 2) % 2 == 0
                elif mask == 5:
                    flip = (x * y) % 2 + (x * y) % 3 == 0
                elif mask == 6:
                    flip = ((x * y) % 2 + (x * y) % 3) % 2 == 0
                else:
                    flip = ((x + y) % 2 + (x * y) % 3) % 2 == 0
                if flip:
                    self.mod[y][x] = not self.mod[y][x]

    def draw_format(self, mask):
        bits = _format_bits(mask)
        s = self.size

        def bit(i):
            return (bits >> i) & 1

        for i in range(6):
            self.set(8, i, bit(i))
        self.set(8, 7, bit(6))
        self.set(8, 8, bit(7))
        self.set(7, 8, bit(8))
        for i in range(9, 15):
            self.set(14 - i, 8, bit(i))
        for i in range(8):
            self.set(s - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.set(8, s - 15 + i, bit(i))
        self.set(8, s - 8, True)

    def penalty(self):
        s, m = self.size, self.mod
        score = 0
        lines = [row[:] for row in m] + [[m[y][x] for y in range(s)]
                                          for x in range(s)]
        for line in lines:  # runs of >=5
            run, colour = 1, line[0]
            for cell in line[1:]:
                if cell == colour:
                    run += 1
                else:
                    if run >= 5:
                        score += 3 + (run - 5)
                    run, colour = 1, cell
            if run >= 5:
                score += 3 + (run - 5)
        for y in range(s - 1):  # 2x2 blocks
            for x in range(s - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    score += 3
        pattern = [True, False, True, True, True, False, True,
                   False, False, False, False]
        for line in lines:  # finder-like patterns
            for i in range(s - 10):
                if line[i:i + 11] == pattern or \
                        line[i:i + 11] == pattern[::-1]:
                    score += 40
        dark = sum(sum(1 for c in row if c) for row in m)
        percent = dark * 100 / (s * s)
        score += int(abs(percent - 50) / 5) * 10
        return score


def qr_matrix(text):
    """Return (version, rows of bool) for text at EC level M."""
    data = text.encode("utf-8")
    for version in range(1, 11):
        header = 2 if version <= 9 else 3
        if len(data) + header <= _data_capacity(version):
            break
    else:
        raise ValueError("text too long for QR versions 1-10 at level M")
    codewords = _interleave(_encode_data(data, version), version)
    best, best_score = None, None
    for mask in range(8):
        m = _Matrix(version)
        m.place_data(codewords)
        m.apply_mask(mask)
        m.draw_format(mask)
        score = m.penalty()
        if best_score is None or score < best_score:
            best, best_score = m, score
    return version, best.mod


def qr_svg(text, scale=6, border=4):
    version, rows = qr_matrix(text)
    size = len(rows)
    dim = (size + border * 2) * scale
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{dim}" '
             f'height="{dim}" viewBox="0 0 {dim} {dim}" role="img" '
             f'aria-label="QR code, version {version}">',
             f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>']
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                parts.append(
                    f'<rect x="{(x + border) * scale}" '
                    f'y="{(y + border) * scale}" width="{scale}" '
                    f'height="{scale}" fill="#0b3d2e"/>')
    parts.append("</svg>")
    return "".join(parts)
