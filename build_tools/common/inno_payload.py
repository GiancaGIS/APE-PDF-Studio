"""Static verification of the solid LZMA2 payload produced by our Inno Setup 7 recipe."""
from collections import Counter
import hashlib
import lzma
import re
import struct
import zlib

from release_privacy import has_local_path

FILE_RECORD = struct.Struct('<IIQQQQ32sQQB')


def require(condition):
    if not condition:
        raise RuntimeError('Unexpected Inno Setup layout or payload mismatch. Check the compiler and bundle.')


def headers(data, start):
    # Setup ID, checksummed loader descriptor, then metadata, file locations and setup engine.
    pos = start + 64
    require(zlib.crc32(data[pos + 4:pos + 53]) == struct.unpack_from('<I', data, pos)[0])
    pos += 53
    for _ in range(3):
        crc, length, compressed = struct.unpack_from('<IQB', data, pos)
        require(crc == zlib.crc32(data[pos + 4:pos + 13]) and length < 64 * 1024**2)
        pos += 13
        end = pos + length
        require(end <= len(data))
        block = bytearray()
        while pos < end:
            chunk = data[pos + 4:min(pos + 4100, end)]
            require(chunk and zlib.crc32(chunk) == struct.unpack_from('<I', data, pos)[0])
            block.extend(chunk)
            pos += 4 + len(chunk)
        if compressed:
            dictionary = struct.unpack_from('<I', block, 1)[0]
            require(block[0] == 93 and dictionary <= 128 * 1024**2)
            decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW,
                                           filters=[{'id': lzma.FILTER_LZMA1, 'dict_size': dictionary}])
            block = decoder.decompress(block[5:], max_length=128 * 1024**2)
            require(decoder.eof and not decoder.unused_data)
        yield block
    if pos != len(data):
        # A signed PE may end in alignment bytes and its Authenticode certificate table.
        pe = struct.unpack_from('<I', data, 60)[0]
        optional = pe + 24
        directory = optional + (112 if struct.unpack_from('<H', data, optional)[0] == 0x20b else 96)
        offset, size = struct.unpack_from('<II', data, directory + 32)
        require(0 <= offset - pos < 8 and not any(data[pos:offset]) and size and offset + size == len(data))


def filtered(source):
    """Apply Inno's reversible x86 call filter to compare the decompressed bytes."""
    output = bytearray(source)
    for begin in range(0, len(source), 65536):
        for match in re.finditer(rb'[\xe8\xe9]....', source[begin:begin + 65536], re.S):
            i = begin + match.start() + 1
            if source[i + 3] in (0, 255):
                addr = (int.from_bytes(source[i:i + 3], 'little') + i + 4) & 0xffffff
                output[i:i + 3] = addr.to_bytes(3, 'little')
                if source[i + 2] & 0x80:
                    output[i + 3] ^= 255
    return output


def verify_installer(installer, bundle, license_file, search):
    data = installer.read_bytes()
    end = data.rindex(b'Inno Setup Setup Data')
    meta, table, engine = headers(data, end)
    require(engine.startswith(b'MZ') and len(table) % FILE_RECORD.size == 0)
    if any(has_local_path(part, search) for part in (meta, table, engine)):
        raise RuntimeError('Private metadata inside the installer')
    expected = Counter()
    sources = {}
    paths = [(file.relative_to(bundle).as_posix(), file) for file in bundle.rglob('*') if file.is_file()]
    paths.append(('INSTALLATION-LICENSE', license_file))
    names = meta.lower()
    for name, file in paths:
        require(('{app}\\' + name.replace('/', '\\')).encode('utf-16le').lower() in names)
        with file.open('rb') as stream:
            key = hashlib.file_digest(stream, 'sha256').digest()
        expected[key] += 1
        sources[key] = file
    records = list(FILE_RECORD.iter_unpack(table))
    require(Counter(row[6] for row in records) == expected)
    pos = data.index(b'zlb\x1a') + 4
    prop = data[pos]
    require(prop <= 34)
    dictionary = (2 | (prop & 1)) << ((prop // 2) + 11)
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW,
                                   filters=[{'id': lzma.FILTER_LZMA2, 'dict_size': dictionary}])
    pos += 1
    total = 0
    for _, _, _, offset, size, _, key, _, _, flags in records:
        source = sources[key]
        require(offset == total and size == source.stat().st_size)
        payload = bytearray()
        while len(payload) < size:
            chunk = b''
            if decoder.needs_input:
                chunk = data[pos:min(end, pos + 1024**2)]
                require(chunk)
                pos += len(chunk)
            payload.extend(decoder.decompress(chunk, max_length=size - len(payload)))
        if hashlib.sha256(payload).digest() != key:
            require(flags & 4 and filtered(source.read_bytes()) == payload)
        total += size
    if not decoder.eof:
        require(not decoder.decompress(data[pos:end], max_length=1))
        pos = end
    require(pos == end and decoder.eof and not decoder.unused_data)
    return len(records)
