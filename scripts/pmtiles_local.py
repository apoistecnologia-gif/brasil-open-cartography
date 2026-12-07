#!/usr/bin/env python3
"""Read-only PMTiles v3 / MVT probe; no credentials, writes or external traffic."""
import argparse
import bisect
import gzip
import io
import json
import math
import pathlib
import re
import struct

LIMIT = 2 * 1024 * 1024
DECODE_LIMIT = 16 * 1024 * 1024
EXPECTED = {"roads", "places", "water", "waterway", "green", "buildings"}

def require(ok, code):
    if not ok:
        raise ValueError(code)

def varint(data, pos):
    value = 0
    for shift in range(0, 70, 7):
        require(pos < len(data), "truncated_varint")
        byte = data[pos]
        pos += 1
        value |= (byte & 127) << shift
        if not byte & 128:
            return value, pos
    raise ValueError("varint_overflow")

def decompress(data, codec):
    if codec == 1:
        return data
    require(codec == 2, "unsupported_compression")
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
        result = gz.read(DECODE_LIMIT + 1)
    require(len(result) <= DECODE_LIMIT, "decoded_size_limit")
    return result

def directory(data):
    n, pos = varint(data, 0)
    require(0 < n <= 1000000, "directory_count")
    columns = []
    for _ in range(4):
        col = []
        for _ in range(n):
            value, pos = varint(data, pos)
            col.append(value)
        columns.append(col)
    require(pos == len(data), "directory_trailing_bytes")
    entries = []
    tile_id = 0
    for i, (delta, run, length, encoded) in enumerate(zip(*columns)):
        tile_id += delta
        require(length > 0 and (i == 0 or delta > 0), "directory_entry")
        require(encoded > 0 or i > 0, "directory_offset")
        offset = encoded - 1 if encoded else entries[-1][2] + entries[-1][3]
        entries.append((tile_id, run, offset, length))
    return entries

def tileid(z, x, y):
    n = 1 << z
    require(0 <= x < n and 0 <= y < n, "tile_bounds")
    d = (n*n-1)//3
    s = n//2
    while s:
        rx, ry = int(bool(x&s)), int(bool(y&s))
        d += s*s*((3*rx)^ry)
        if ry == 0:
            if rx:
                x, y = s-1-x, s-1-y
            x, y = y, x
        s //= 2
    return d

def xy(lat, lon, z):
    n = 1 << z
    return int((lon+180)/360*n), int((1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2*n)

def protobuf(data):
    pos = 0
    while pos < len(data):
        tag, pos = varint(data, pos)
        field, wire = tag >> 3, tag & 7
        require(field > 0, "protobuf_field")
        if wire == 0:
            value, pos = varint(data, pos)
        elif wire == 2:
            length, pos = varint(data, pos)
            require(length <= len(data)-pos, "protobuf_truncated")
            value = data[pos:pos+length]
            pos += length
        elif wire in (1, 5):
            length = 8 if wire == 1 else 4
            require(length <= len(data)-pos, "protobuf_truncated")
            value = data[pos:pos+length]
            pos += length
        else:
            raise ValueError("protobuf_wire")
        yield field, wire, value

def layer_counts(data):
    counts = {}
    for field, wire, layer in protobuf(data):
        if field != 3 or wire != 2:
            continue
        name = None
        features = 0
        for f, w, value in protobuf(layer):
            if f == 1 and w == 2:
                name = value.decode("utf-8")
            elif f == 2 and w == 2:
                features += 1
        require(name and name not in counts, "mvt_layer_name")
        counts[name] = features
    return counts

class Archive:
    def __init__(self, read, size):
        self.read, self.size = read, size
        self.cache = {}
        h = read(0, 127)
        require(h[:8] == b"PMTiles\x03", "header")
        self.root, self.meta, self.leaf, self.tiles = [struct.unpack_from("<QQ", h, p) for p in (8,24,40,56)]
        self.internal, self.tile_codec, kind, self.minzoom, self.maxzoom = h[97:102]
        require(kind == 1 and self.minzoom == 6 and self.maxzoom == 15, "archive_contract")
        require(self.internal in (1,2) and self.tile_codec in (1,2), "archive_compression")
        for off, length in (self.root, self.meta, self.leaf, self.tiles):
            require(off >= 127 and off + length <= size, "section_bounds")
        require(self.root[0]+self.root[1] <= 16384, "root_bounds")
        metadata = json.loads(decompress(read(*self.meta), self.internal))
        self.layers = sorted(x["id"] for x in metadata["vector_layers"])
        require(EXPECTED <= set(self.layers), "metadata_layers")
        self.dirs(self.root)
    def dirs(self, span):
        if span not in self.cache:
            entries = directory(decompress(self.read(*span), self.internal))
            self.cache[span] = ([entry[0] for entry in entries], entries)
        return self.cache[span]
    def get(self, z, x, y):
        target = tileid(z,x,y)
        span = self.root
        for _ in range(4):
            ids, entries = self.dirs(span)
            i = bisect.bisect_right(ids,target)-1
            if i < 0:
                return None
            start, run, offset, length = entries[i]
            section = self.tiles if run else self.leaf
            if run and target >= start+run:
                return None
            require(offset+length <= section[1], "entry_section_bounds")
            span = (section[0]+offset,length)
            if run:
                return layer_counts(decompress(self.read(*span),self.tile_codec))
        raise ValueError("directory_depth")

def enc(n):
    data=bytearray()
    while n>=128:
        data.append((n&127)|128)
        n>>=7
    data.append(n)
    return bytes(data)

def pb(field,data):
    return enc(field*8+2)+enc(len(data))+data

def self_test():
    assert [tileid(1,x,y) for x,y in ((0,0),(0,1),(1,1),(1,0))]==[1,2,3,4]
    assert len({tileid(4,x,y) for x in range(16) for y in range(16)})==256
    layer=pb(1,b"roads")+pb(2,b"")+pb(2,b"")
    mvt=pb(3,layer)
    tile=gzip.compress(mvt)
    meta=gzip.compress(json.dumps({"vector_layers":[{"id":v} for v in sorted(EXPECTED)]}).encode())
    target=tileid(15,12000,17000)
    # One leaf directory, two consecutive IDs share the same content.
    leaf=gzip.compress(b"".join(map(enc,(1,target,2,len(tile),1))))
    root=gzip.compress(b"".join(map(enc,(1,target,0,len(leaf),1))))
    off=127
    sections=[]
    for blob in (root,meta,leaf,tile):
        sections.extend((off,len(blob)))
        off+=len(blob)
    h=bytearray(127)
    h[:8]=b"PMTiles\x03"
    struct.pack_into("<8Q",h,8,*sections)
    h[97:102]=bytes((2,2,1,6,15))
    raw=bytes(h)+root+meta+leaf+tile
    a=Archive(lambda o,n:raw[o:o+n],len(raw))
    assert a.get(15,12000,17000)=={"roads":2}
    assert a.get(15,0,0) is None
    assert directory(bytes((2,1,2,1,1,3,4,1,0)))==[(1,1,0,3),(3,1,3,4)]
    for bad in (b"\x80",b"\x00",b"\x01\x01"):
        try:
            directory(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid directory accepted")
    print("PMTILES_SYNTHETIC_HEADER_DIRECTORY_GZIP_MVT_TEST_OK")

if __name__=="__main__":
    self_test()
