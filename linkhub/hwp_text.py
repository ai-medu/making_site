"""한글 공고문(HWP, HWPX)에서 글자만 뽑는다. 외부 라이브러리 없이 표준 라이브러리만 사용."""
import html
import io
import re
import struct
import zipfile
import zlib

END = 0xFFFFFFFE
LIMIT = 30 * 1024 * 1024  # 압축을 풀었을 때 최대 크기


def streams(data):
    ssize, msize = 1 << struct.unpack_from('<H', data, 0x1E)[0], 1 << struct.unpack_from('<H', data, 0x20)[0]
    dir_start, cutoff, minifat_start = struct.unpack_from('<I', data, 0x30)[0], struct.unpack_from('<I', data, 0x38)[0], struct.unpack_from('<I', data, 0x3C)[0]
    sector = lambda n: data[(n + 1) * ssize:(n + 2) * ssize]
    difat = list(struct.unpack_from('<109I', data, 0x4C))
    nxt = struct.unpack_from('<I', data, 0x44)[0]
    while nxt < END:
        vals = struct.unpack('<%dI' % (ssize // 4), sector(nxt))
        difat += vals[:-1]
        nxt = vals[-1]
    fat = []
    for n in difat:
        if n < END:
            fat += struct.unpack('<%dI' % (ssize // 4), sector(n))

    def chain(start, table, read):
        out, seen = [], set()
        while start < len(table) and start not in seen:
            seen.add(start)
            out.append(read(start))
            start = table[start]
        return b''.join(out)

    directory = chain(dir_start, fat, sector)
    entries = []
    for i in range(0, len(directory), 128):
        e = directory[i:i + 128]
        n = struct.unpack_from('<H', e, 64)[0]
        entries.append((e[:max(n - 2, 0)].decode('utf-16le', 'ignore'), e[66], *struct.unpack_from('<III', e, 68), struct.unpack_from('<I', e, 116)[0], struct.unpack_from('<I', e, 120)[0]))
    mini = chain(entries[0][5], fat, sector)
    mfat_raw = chain(minifat_start, fat, sector)
    mfat = struct.unpack('<%dI' % (len(mfat_raw) // 4), mfat_raw)
    result = {}
    stack = [(entries[0][4], '')]
    while stack:
        idx, prefix = stack.pop()
        if idx >= len(entries):
            continue
        name, kind, left, right, child, start, size = entries[idx]
        stack += [(left, prefix), (right, prefix)]
        if kind == 1:
            stack.append((child, prefix + name + '/'))
        elif kind == 2:
            raw = chain(start, mfat, lambda n: mini[n * msize:(n + 1) * msize]) if size < cutoff else chain(start, fat, sector)
            result[prefix + name] = raw[:size]
    return result


def _inflate(raw):
    return zlib.decompressobj(-15).decompress(raw, LIMIT)


def _hwp(data):
    s = streams(data)
    compressed = s["FileHeader"][36] & 1
    lines = []
    sections = sorted((n for n in s if n.startswith("BodyText/Section")), key=lambda n: int(n[len("BodyText/Section"):]))
    for name in sections:
        buf = _inflate(s[name]) if compressed else s[name]
        pos = 0
        while pos + 4 <= len(buf):
            head = struct.unpack_from("<I", buf, pos)[0]
            pos += 4
            tag, size = head & 0x3FF, head >> 20
            if size == 0xFFF:
                size = struct.unpack_from("<I", buf, pos)[0]
                pos += 4
            if tag == 67:  # 문단 글자
                chars, i, rec = [], 0, buf[pos:pos + size]
                while i + 2 <= len(rec):
                    c = struct.unpack_from("<H", rec, i)[0]
                    if c >= 32:
                        chars.append(rec[i:i + 2])
                        i += 2
                    elif c in (0, 10, 13) or 24 <= c <= 31:
                        i += 2
                    else:  # 표·그림 등 조판 부호는 8글자 자리를 차지
                        i += 16
                lines.append(b"".join(chars).decode("utf-16le", "ignore"))
            pos += size
    return lines


def _hwpx(data):
    lines = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
        for name in sorted(names, key=lambda n: int(re.search(r"\d+", n).group())):
            with z.open(name) as f:
                xml = f.read(LIMIT).decode("utf-8", "ignore")
            for para in re.split(r"</hp:p>|<hp:p[ >]", xml):
                parts = re.findall(r"<hp:t(?:\s[^>]*)?>(.*?)</hp:t>", para, re.S)
                lines.append(html.unescape(re.sub(r"<[^>]+>", " ", "".join(parts))))
    return lines


def extract_lines(data):
    """파일 내용 → 빈 줄을 뺀 글줄 목록. 읽을 수 없는 형식이면 빈 목록."""
    if data[:4] == b"\xd0\xcf\x11\xe0":
        lines = _hwp(data)
    elif data[:2] == b"PK":
        lines = _hwpx(data)
    else:
        return []
    return [line.strip() for line in lines if line.strip()]
