#!/usr/bin/env python3
"""Generate tiny, 100% synthetic non-copyright Dolby Vision sample MKVs & ISOs.

Produces 3 MKV files and 3 UHD Blu-ray ISO files under `samples/` showcasing:
- Video: Dolby Vision Profile 7 FEL, Profile 7 MEL, and Profile 5
- Audio: TrueHD Atmos, TrueHD 7.1, DTS-HD MA, DTS:X, DD+, and DD+ / Atmos
- Subtitles: Multi-language HDMV PGS (.sup) and UTF-8 SubRip (.srt)

No copyright media or external fixtures are used: all video frames are generated
from synthetic test patterns (or lossless neutral 10-bit 512 frames for MEL),
audio frames are synthesized with FFmpeg plus spec-compliant extension headers,
and subtitles are generated in-memory in multiple languages.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import struct
import subprocess
import tempfile
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "samples"
DEFAULT_EVIDENCE_DIR = ROOT / "site" / "data" / "samples"
DEFAULT_IMAGE = "xbmc4lyfe/dv-analyzer:2026-12-31-nightly"
DEFAULT_DIGEST = "sha256:28e90942a9d721084c874883079ab386fa65d9e3ab9b6e8b15cfbb40b38a0314"

LANG_NAMES = {
    "eng": "English",
    "fra": "French",
    "deu": "German",
    "spa": "Spanish",
    "jpn": "Japanese",
}


class BitReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def read_bit(self) -> int:
        b = (self.data[self.pos >> 3] >> (7 - (self.pos & 7))) & 1
        self.pos += 1
        return b

    def read_bits(self, n: int) -> int:
        val = 0
        for _ in range(n):
            val = (val << 1) | self.read_bit()
        return val

    def read_ue(self) -> int:
        zeros = 0
        while self.read_bit() == 0:
            zeros += 1
        return ((1 << zeros) - 1) + self.read_bits(zeros)

    def read_se(self) -> int:
        val = self.read_ue()
        return (val + 1) // 2 if (val & 1) else -(val // 2)


class BitWriter:
    def __init__(self) -> None:
        self.bits: list[int] = []

    @property
    def bit_length(self) -> int:
        return len(self.bits)

    def write_bit(self, b: int) -> None:
        self.bits.append(1 if b else 0)

    def write_bits(self, val: int, n: int) -> None:
        for i in range(n - 1, -1, -1):
            self.bits.append((val >> i) & 1)

    def write_ue(self, v: int) -> None:
        v1 = v + 1
        n = v1.bit_length() - 1
        for _ in range(n):
            self.bits.append(0)
        self.write_bits(v1, n + 1)

    def write_bytes(self, data: bytes) -> None:
        for b in data:
            self.write_bits(b, 8)

    def to_bytes(self) -> bytes:
        padded = list(self.bits)
        while len(padded) & 7:
            padded.append(0)
        out = bytearray()
        for i in range(0, len(padded), 8):
            val = 0
            for j in range(8):
                val = (val << 1) | padded[i + j]
            out.append(val)
        return bytes(out)


def _unescape_annexb(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        if i + 2 < len(data) and data[i] == 0 and data[i + 1] == 0 and data[i + 2] == 3:
            out.extend((0, 0))
            i += 3
        else:
            out.append(data[i])
            i += 1
    return bytes(out)


def _escape_annexb(data: bytes) -> bytes:
    out = bytearray()
    zeros = 0
    for b in data:
        if zeros == 2 and b <= 3:
            out.append(3)
            zeros = 0
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


def _crc32_mpeg2(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if (crc & 0x80000000) else (crc << 1) & 0xFFFFFFFF
    return crc


def _crc16_ac3(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x8005) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc


def _crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc


def _transform_p81_nal_to_p7(nal_bytes: bytes, *, fel: bool) -> bytes:
    """Convert a dovi_tool Profile 8.1 RPU NALU into a valid Profile 7 FEL or MEL RPU."""
    unescaped = _unescape_annexb(nal_bytes)
    assert unescaped[-1] == 0x80
    payload = unescaped[:-5]
    r = BitReader(payload)
    assert r.read_bits(8) == 0x19
    assert r.read_bits(6) == 2
    r.read_bits(11)
    r.read_bits(4)
    r.read_bits(4)
    assert r.read_bit() == 1
    r.read_bit()
    cdt = r.read_bits(2)
    denom = r.read_ue() if cdt == 0 else 32
    r.read_bits(2)
    r.read_bit()
    bl_bd = r.read_ue() + 8
    el_bd = (r.read_ue() & 0xFF) + 8
    _ = r.read_ue()
    r.read_bit()
    r.read_bits(3)
    el_spatial_pos = r.pos
    r.read_bit()
    disable_res_pos = r.pos
    r.read_bit()
    r.read_bit()
    assert r.read_bit() == 0

    r.read_ue()
    r.read_ue()
    r.read_ue()
    for _ in range(3):
        np = r.read_ue()
        for _ in range(np + 2):
            r.read_bits(bl_bd)
    after_pivots = r.pos
    r.read_ue()
    r.read_ue()
    for _ in range(3):
        assert r.read_ue() == 0
        po = r.read_ue()
        if po == 0:
            r.read_bit()
        for _ in range(po + 2):
            if cdt == 0:
                r.read_se()
            r.read_bits(denom)
    after_curves = r.pos

    dr = BitReader(payload)
    dr.pos = after_curves
    dr.read_ue()
    dr.read_ue()
    dr.read_ue()
    dr.read_bits(9 * 16 + 3 * 32 + 9 * 16 + 3 * 16 + 32 + 5 + 2 + 2 + 2 + 12 + 12 + 10)
    dr.read_ue()
    dm_before_align = dr.pos
    ext_bytes_start = (dm_before_align + 7) // 8

    def bit(idx: int) -> int:
        return (payload[idx >> 3] >> (7 - (idx & 7))) & 1

    w = BitWriter()
    for i in range(el_spatial_pos):
        w.write_bit(bit(i))
    w.write_bit(1)  # el_spatial_resampling_filter_flag = True
    w.write_bit(0)  # disable_residual_flag = False (NLQ carried for P7 FEL/MEL)
    for i in range(disable_res_pos + 1, after_pivots):
        w.write_bit(bit(i))
    w.write_bits(0, 3)  # nlq_method_idc = LinearDeadzone
    w.write_bits(0, bl_bd)
    w.write_bits(1023, bl_bd)
    for i in range(after_pivots, after_curves):
        w.write_bit(bit(i))
    for _ in range(3):
        w.write_bits(512 if fel else 0, el_bd)
        w.write_ue(1)
        w.write_bits(0, denom)
        w.write_ue(0)
        w.write_bits((1 << 22) if fel else 0, denom)
        w.write_ue(0)
        w.write_bits(1024 if fel else 0, denom)
    for i in range(after_curves, dm_before_align):
        w.write_bit(bit(i))
    body = bytearray(w.to_bytes())
    body.extend(payload[ext_bytes_start:])
    crc = _crc32_mpeg2(bytes(body[1:]))
    return b"\x00\x00\x00\x01" + _escape_annexb(bytes(body) + crc.to_bytes(4, "big") + b"\x80")


def _truehd_major_crc(data_no_crc: bytes) -> int:
    crc = 0
    for b in data_no_crc[:-2]:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x002D) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc ^ int.from_bytes(data_no_crc[-2:], "big")


def _truehd_restart_crc8(sub_payload: bytes, bit_size: int) -> int:
    crc = 0
    for bit_pos in range(2, 2 + bit_size):
        bit = (sub_payload[bit_pos >> 3] >> (7 - (bit_pos & 7))) & 1
        crc = (crc << 1) ^ bit
        if crc & 0x100:
            crc ^= 0x11D
    return crc & 0xFF


def _truehd_parity(header: bytes, directory: bytes) -> int:
    parity = 15
    for v in header:
        parity ^= (v >> 4) ^ (v & 15)
    for v in directory:
        parity ^= (v >> 4) ^ (v & 15)
    return parity & 0x0F


def _write_truehd_restart(sync_word: int, max_channel: int, quant_step: int = 0) -> bytes:
    bw = BitWriter()
    bw.write_bit(1)
    bw.write_bit(1)
    bw.write_bits(sync_word & 0x3FFF, 14)
    bw.write_bits(0, 16)
    bw.write_bits(0, 4)
    bw.write_bits(max_channel, 4)
    bw.write_bits(max_channel, 4)
    bw.write_bits(0, 4)
    bw.write_bits(0x12345, 23)
    bw.write_bits(0, 19)
    bw.write_bit(0)
    bw.write_bits(0, 8)
    bw.write_bits(0, 16)
    for ch in range(max_channel + 1):
        bw.write_bits(ch, 6)
    crc8 = _truehd_restart_crc8(bw.to_bytes(), bw.bit_length - 2)
    bw.write_bits(crc8, 8)
    bw.write_bit(0)
    bw.write_bit(0)
    bw.write_bit(0)
    bw.write_bit(0)
    bw.write_bit(1)
    for _ in range(max_channel + 1):
        bw.write_bits(quant_step, 4)
    while bw.bit_length < 32 * 8:
        bw.write_bit(0)
    return bw.to_bytes()[:32]


def _make_truehd_stream(atmos: bool, n_aus: int = 1200) -> tuple[bytes, int]:
    """Synthesize a 1.0s (1200 AU @ 48 kHz) TrueHD 7.1 or TrueHD Atmos elementary stream."""
    if atmos:
        # 4 substreams, 7.1 bed + 6 dynamic objects (16-ch MLP FBA), valid major sync CRC
        major = bytes.fromhex("F8726FBA0067804FB7521000000089FA43FC00354B4FE907E9012FC6F2887E50679B")
        directory = bytes([0, 16, 0, 32, 0, 48, 0, 64])
        payload = (
            _write_truehd_restart(0xF1EA, 1, 0)
            + _write_truehd_restart(0xF1EB, 5, 0)
            + _write_truehd_restart(0xF1EB, 7, 0)
            + _write_truehd_restart(0xF1EC, 1, 0)
        )
    else:
        mw = BitWriter()
        mw.write_bits(0xF8726FBA, 32)
        mw.write_bits(0, 4)
        mw.write_bits(0, 4)
        mw.write_bits(0, 2)
        mw.write_bits(0, 2)
        mw.write_bits(0x0F, 5)
        mw.write_bits(0, 2)
        mw.write_bits(0x004F, 13)
        mw.write_bits(0xB752, 16)
        mw.write_bits(0x1000, 16)
        mw.write_bits(0x0000, 16)
        mw.write_bit(1)
        mw.write_bits(2554, 15)
        mw.write_bits(3, 4)
        mw.write_bits(0, 2)
        mw.write_bits(0, 2)
        mw.write_bits(0x74, 8)
        mw.write_bits(0, 63)
        mw.write_bit(0)
        no_crc = mw.to_bytes()
        mw.write_bits(_truehd_major_crc(no_crc), 16)
        major = mw.to_bytes()
        directory = bytes([0, 16, 0, 32, 0, 48])
        payload = (
            _write_truehd_restart(0xF1EA, 1, 0)
            + _write_truehd_restart(0xF1EB, 5, 0)
            + _write_truehd_restart(0xF1EB, 7, 0)
        )

    words = (4 + len(major) + len(directory) + len(payload)) // 2
    base_hdr = bytearray([0, words & 0xFF, 0x44, 0x67])
    base_hdr[0] = (_truehd_parity(bytes(base_hdr), directory) << 4) | ((words >> 8) & 0x0F)
    single_au = bytes(base_hdr) + major + directory + payload
    au_len = len(single_au)

    # Constant XOR contribution of directory bytes
    dir_parity = 15
    for v in directory:
        dir_parity ^= (v >> 4) ^ (v & 15)

    out = bytearray()
    for i in range(n_aus):
        au = bytearray(single_au)
        t = (0x4467 + i * 40) & 0xFFFF
        au[2] = (t >> 8) & 0xFF
        au[3] = t & 0xFF
        p = dir_parity ^ (au[0] & 0x0F) ^ (au[1] >> 4) ^ (au[1] & 0x0F) ^ (au[2] >> 4) ^ (au[2] & 0x0F) ^ (au[3] >> 4) ^ (au[3] & 0x0F)
        au[0] = ((p & 0x0F) << 4) | (au[0] & 0x0F)
        out.extend(au)
    return bytes(out), au_len


def _interleave_thd_ac3(thd: bytes, au_size: int, ac3: bytes, ac3_size: int = 2560) -> bytes:
    n_aus = len(thd) // au_size
    n_ac3 = len(ac3) // ac3_size
    out = bytearray()
    au_idx = 0
    for i in range(n_ac3):
        target_au = int(round((i + 1) * 1536 / 40))
        while au_idx < min(target_au, n_aus):
            out.extend(thd[au_idx * au_size : (au_idx + 1) * au_size])
            au_idx += 1
        out.extend(ac3[i * ac3_size : (i + 1) * ac3_size])
    while au_idx < n_aus:
        out.extend(thd[au_idx * au_size : (au_idx + 1) * au_size])
        au_idx += 1
    return bytes(out)


def _write_var_bits(bw: BitWriter, value: int, nbits: int) -> None:
    radix = 1 << nbits
    chunks = []
    rem = value
    while rem >= radix:
        chunks.append(rem % radix)
        rem = rem // radix - 1
    chunks.append(rem)
    for i in range(len(chunks) - 1, -1, -1):
        bw.write_bits(chunks[i], nbits)
        bw.write_bit(1 if i > 0 else 0)


def _make_ddp_atmos(base_eac3: bytes) -> bytes:
    """Inject addbsi (JOC complexity=16) and EMDF (OAMD + JOC) into synthetic E-AC-3."""
    oamd = BitWriter()
    oamd.write_bits(0, 2)
    oamd.write_bits(15, 5)
    oamd.write_bit(0)
    oamd.write_bits(0x5, 4)
    oamd.write_bit(0)
    oamd.write_bit(0)
    oamd.write_bit(0)
    oamd.write_bit(1)
    oamd.write_bits(0x000F, 10)
    oamd.write_bits(9, 5)
    oamd_bytes = oamd.to_bytes()

    joc = BitWriter()
    joc.write_bits(0, 3)
    joc.write_bits(14, 6)
    joc.write_bits(0, 3)
    joc.write_bits(4, 3)
    joc.write_bits(0, 5)
    joc.write_bits(0, 10)
    for _ in range(15):
        joc.write_bit(0)
    while joc.bit_length < 32 * 8:
        joc.write_bit(0)
    joc_bytes = joc.to_bytes()

    body = BitWriter()
    body.write_bits(0, 2)
    body.write_bits(0, 3)
    for pid, pbytes in [(11, oamd_bytes), (14, joc_bytes)]:
        body.write_bits(pid, 5)
        body.write_bit(0)
        body.write_bit(0)
        body.write_bit(0)
        body.write_bit(0)
        body.write_bit(1)
        _write_var_bits(body, len(pbytes), 8)
        body.write_bytes(pbytes)
    body.write_bits(0, 5)
    body.write_bits(1, 2)
    body.write_bits(0, 2)
    body.write_bits(0, 8)
    emdf_body = body.to_bytes()

    wrap = BitWriter()
    wrap.write_bits(0x5838, 16)
    wrap.write_bits(len(emdf_body), 16)
    wrap.write_bytes(emdf_body)
    emdf = wrap.to_bytes()

    out = bytearray()
    pos = 0
    while pos + 4 <= len(base_eac3):
        assert base_eac3[pos : pos + 2] == b"\x0b\x77"
        w = int.from_bytes(base_eac3[pos + 2 : pos + 4], "big")
        orig_len = ((w & 0x7FF) + 1) * 2
        orig = base_eac3[pos : pos + orig_len]
        pos += orig_len

        r = BitReader(orig[:-2])
        assert r.read_bits(16) == 0x0B77
        strmtyp = r.read_bits(2)
        r.read_bits(3)
        r.read_bits(11)
        fscod = r.read_bits(2)
        numblkscod = r.read_bits(2)
        acmod = r.read_bits(3)
        lfeon = r.read_bit()
        r.read_bits(5)
        r.read_bits(5)
        if r.read_bit():
            r.read_bits(8)
        if acmod == 0:
            r.read_bits(5)
            if r.read_bit():
                r.read_bits(8)
        if strmtyp == 1 and r.read_bit():
            r.read_bits(16)
        if strmtyp == 0 and r.read_bit():
            if acmod > 2:
                r.read_bits(2)
            if (acmod & 1) and acmod > 2:
                r.read_bits(6)
            if acmod & 4:
                r.read_bits(6)
            if lfeon and r.read_bit():
                r.read_bits(5)
            if r.read_bit():
                r.read_bits(6)
            if r.read_bit():
                r.read_bits(6)
            mt = r.read_bits(2)
            if mt == 1:
                r.read_bits(5)
            elif mt == 2:
                r.read_bits(12)
            elif mt == 3:
                msz = (r.read_bits(5) + 2) << 3
                r.read_bits(msz)
            if acmod < 2 and r.read_bit():
                r.read_bits(14)
            if r.read_bit():
                for _ in range(6):
                    if numblkscod == 3 and r.read_bit():
                        r.read_bits(5)
        if r.read_bit():
            r.read_bits(3)
            r.read_bits(2)
            if acmod == 2:
                r.read_bits(4)
            if acmod >= 6:
                r.read_bits(2)
            if r.read_bit():
                r.read_bits(8)
            if fscod != 3:
                r.read_bit()
        addbsie_pos = r.pos
        assert r.read_bit() == 0

        new_len = 2560
        bw = BitWriter()
        for i in range(addbsie_pos):
            bw.write_bit((orig[i >> 3] >> (7 - (i & 7))) & 1)
        bw.write_bit(1)
        bw.write_bits(1, 6)
        bw.write_bits(0x01, 8)
        bw.write_bits(0x10, 8)
        for i in range(addbsie_pos + 1, (len(orig) - 4) * 8):
            bw.write_bit((orig[i >> 3] >> (7 - (i & 7))) & 1)
        hb = bw.to_bytes()
        frame = bytearray(new_len)
        frame[: len(hb)] = hb
        frame[2:4] = (((w & ~0x7FF) | (new_len // 2 - 1))).to_bytes(2, "big")
        emdf_off = len(hb) + 8
        frame[emdf_off : emdf_off + len(emdf)] = emdf
        frame[-2:] = _crc16_ac3(bytes(frame[2:-2])).to_bytes(2, "big")
        out.extend(frame)
    return bytes(out)


def _make_dtshd_stream(core_dts: bytes, *, dtsx: bool) -> bytes:
    """Pair a synthetic 5.1 DTS core with ExSS + XLL (7.1 24-bit, optional DTS:X 7.1.4 + 10 objects)."""
    trailing = b""
    priv_off = -1
    priv_size = 0
    if dtsx:
        wrapper = bytearray(bytes.fromhex("02000850284BFA710D6202FA02DC13710DC8373C") + b"\x00\x00")
        wrapper[-2:] = _crc16_ccitt(bytes(wrapper[:-2])).to_bytes(2, "big")

        h_size = 16
        h_bw = BitWriter()
        h_bw.write_bits(h_size - 1, 10)
        h_bw.write_bits(3, 4)
        h_bw.write_bits(0xF, 4)
        h_bw.write_bits(23, 5)
        h_bw.write_bits(23, 5)
        h_bw.write_bits(12, 4)
        h_bw.write_bits(0, 2)
        h_bw.write_bits(0, 2)
        h_bw.write_bit(1)
        h_bw.write_bit(0)
        h_bw.write_bit(0)
        h_bw.write_bit(1)
        h_bw.write_bits(0x06C0, 16)
        h_b = bytearray(h_bw.to_bytes().ljust(h_size, b"\x00"))
        h_b[-2:] = _crc16_ccitt(bytes(h_b[:-2])).to_bytes(2, "big")

        h_navi = bytearray(4)
        h_navi[0:2] = (4 - 1).to_bytes(2, "big")
        h_navi[-2:] = _crc16_ccitt(bytes(h_navi[:-2])).to_bytes(2, "big")
        h_band = bytearray(4)
        h_band[0] = 0x80

        pm = BitWriter()
        pm.write_bits(0xF1, 8)
        pm.write_bits(0x40, 8)
        pm.write_bits(0, 10)
        pm.write_bit(0)
        pm.write_bit(1)
        pm.write_bits(9, 4)  # 10 dynamic objects
        pm_b = bytearray(pm.to_bytes() + b"\x00\x00")
        pm_b[-2:] = _crc16_ccitt(bytes(pm_b[:-2])).to_bytes(2, "big")

        pm_rel = len(wrapper) + len(h_b) + len(h_navi) + len(h_band)
        trailing = bytes(wrapper) + bytes(h_b) + bytes(h_navi) + bytes(h_band) + bytes(pm_b)
        priv_size = len(pm_b) - 4

    cs_size = 20
    cs = BitWriter()
    cs.write_bits(cs_size - 1, 10)
    cs.write_bits(7, 4)
    cs.write_bits(0xFF, 8)
    cs.write_bits(23, 5)
    cs.write_bits(23, 5)
    cs.write_bits(12, 4)
    cs.write_bits(0, 2)
    cs.write_bits(0, 2)
    cs.write_bit(1)
    cs.write_bit(0)
    cs.write_bit(0)
    cs.write_bit(1)
    cs.write_bits(0x01BF, 16)
    cs_b = bytearray(cs.to_bytes().ljust(cs_size, b"\x00"))
    cs_b[-2:] = _crc16_ccitt(bytes(cs_b[:-2])).to_bytes(2, "big")

    navi_b = bytearray(4)
    navi_b[0:2] = (4 - 1).to_bytes(2, "big")
    navi_b[-2:] = _crc16_ccitt(bytes(navi_b[:-2])).to_bytes(2, "big")

    cmn_size = 16
    band_bytes = bytearray(4)
    band_bytes[0] = 0x80
    band_end = cmn_size + cs_size + len(navi_b) + 4
    total_xll = band_end + len(trailing)
    cmn = BitWriter()
    cmn.write_bits(0x41A29547, 32)
    cmn.write_bits(0, 4)
    cmn.write_bits(cmn_size - 1, 8)
    cmn.write_bits(15, 5)
    cmn.write_bits(total_xll - 1, 16)
    cmn.write_bits(0, 4)
    cmn.write_bits(0, 4)
    cmn.write_bits(9, 4)
    cmn.write_bits(15, 5)
    cmn.write_bits(0, 2)
    cmn.write_bit(0)
    cmn.write_bits(15, 5)
    cmn_b = bytearray(cmn.to_bytes().ljust(cmn_size, b"\x00"))
    cmn_b[-2:] = _crc16_ccitt(bytes(cmn_b[4:-2])).to_bytes(2, "big")
    xll_payload = bytes(cmn_b) + bytes(cs_b) + bytes(navi_b) + bytes(band_bytes) + trailing
    if dtsx:
        priv_off = band_end + pm_rel

    desc = BitWriter()
    desc.write_bit(0)
    desc.write_bit(0)
    desc.write_bit(0)
    desc.write_bits(23, 5)
    desc.write_bits(12, 4)
    desc.write_bits(7, 8)
    desc.write_bit(1)
    desc.write_bit(0)
    desc.write_bit(0)
    desc.write_bit(1)
    desc.write_bits(3, 2)
    desc.write_bits(0x084B, 16)
    desc.write_bits(0, 3)
    desc.write_bit(0)
    desc.write_bit(0)
    desc.write_bits(0, 2)
    desc.write_bits(0x0201, 12)
    desc.write_bits(len(xll_payload) - 1, 16)
    desc.write_bit(0)
    if priv_off >= 0:
        desc.write_bits(0, 3)
        desc.write_bit(0)
        desc.write_bit(0)
        desc.write_bit(0)
        desc.write_bits(0, 2)
        desc.write_bit(1)
        desc.write_bit(0)
        desc.write_bits(priv_off, 16)
        desc.write_bits(0, 4)
        desc.write_bits(priv_size, 8)
    total_desc_bytes = (12 + desc.bit_length + 7) // 8
    fdesc = BitWriter()
    fdesc.write_bits(total_desc_bytes - 1, 9)
    fdesc.write_bits(0, 3)
    fdesc.bits.extend(desc.bits)
    fdesc_bytes = fdesc.to_bytes().ljust(total_desc_bytes, b"\x00")

    stat = BitWriter()
    stat.write_bit(1)
    stat.write_bits(2, 2)
    stat.write_bits(0, 3)
    stat.write_bit(0)
    stat.write_bits(0, 3)
    stat.write_bits(0, 3)
    stat.write_bits(1, 1)
    stat.write_bits(1, 8)
    stat.write_bit(0)

    hdr_size = (32 + 8 + 2 + 1 + 8 + 16 + stat.bit_length + 16 + len(fdesc_bytes) * 8 + 7) // 8 + 2
    frame_size = hdr_size + len(xll_payload)
    hdr = BitWriter()
    hdr.write_bits(0x64582025, 32)
    hdr.write_bits(0, 8)
    hdr.write_bits(0, 2)
    hdr.write_bit(0)
    hdr.write_bits(hdr_size - 1, 8)
    hdr.write_bits(frame_size - 1, 16)
    hdr.bits.extend(stat.bits)
    hdr.write_bits(len(xll_payload) - 1, 16)
    hdr.write_bytes(fdesc_bytes)
    hdr_b = bytearray(hdr.to_bytes().ljust(hdr_size, b"\x00"))
    hdr_b[-2:] = _crc16_ccitt(bytes(hdr_b[5:-2])).to_bytes(2, "big")
    exss = bytes(hdr_b) + xll_payload

    assert len(core_dts) % 1024 == 0
    out = bytearray()
    for i in range(0, len(core_dts), 1024):
        out.extend(core_dts[i : i + 1024])
        out.extend(exss)
    return bytes(out)


def _write_pgs_sup(path: pathlib.Path, lang: str, width: int = 3840, height: int = 2160) -> None:
    def seg(seg_type: int, payload: bytes, pts: int, dts: int = 0) -> bytes:
        return b"PG" + struct.pack(">IIBH", pts, dts, seg_type, len(payload)) + payload

    idx = list(LANG_NAMES).index(lang) if lang in LANG_NAMES else 0
    x = 1520 + idx * 40
    y = 1900 + idx * 8
    pts0 = 90000
    pts_clear = pts0 + 82000
    pcs = struct.pack(">HHHBHBBB", width, height, 0x10, 0, 0x80, 0, 0, 1) + struct.pack(">HBBHH", 0, 0, 0, x, y)
    wds = struct.pack(">BBHHHH", 1, 0, x, y, 60, 16)
    pds = struct.pack(">BB", 0, 0) + bytes([0, 16, 128, 128, 0, 1, 235, 128, 128, 255])
    rle_data = bytes([0x00, 0x80 | 60, 0x01, 0x00, 0x00]) * 16
    ods = struct.pack(">HB", 0, 0) + bytes([0xC0]) + struct.pack(">I", len(rle_data) + 4)[1:] + struct.pack(">HH", 60, 16) + rle_data
    pcs_clear = struct.pack(">HHHBHBBB", width, height, 0x10, 1, 0x00, 0, 0, 0)
    data = (
        seg(0x16, pcs, pts0)
        + seg(0x17, wds, pts0)
        + seg(0x14, pds, pts0)
        + seg(0x15, ods, pts0)
        + seg(0x80, b"", pts0)
        + seg(0x16, pcs_clear, pts_clear)
        + seg(0x17, wds, pts_clear)
        + seg(0x80, b"", pts_clear)
    )
    path.write_bytes(data)


def _write_srt(path: pathlib.Path, lang: str, profile_label: str) -> None:
    lines = {
        "eng": f"Synthetic Dolby Vision ({profile_label}) test sample — English subtitle",
        "fra": f"Échantillon de test synthétique Dolby Vision ({profile_label}) — Sous-titres français",
        "deu": f"Synthetische Dolby-Vision-Testprobe ({profile_label}) — Deutscher Untertitel",
        "spa": f"Muestra de prueba sintética Dolby Vision ({profile_label}) — Subtítulo en español",
        "jpn": f"合成 Dolby Vision ({profile_label}) テストサンプル — 日本語字幕",
    }
    text = f"1\n00:00:00,000 --> 00:00:00,950\n{lines[lang]}\n"
    path.write_text(text, encoding="utf-8")


def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def generate(
    out_dir: pathlib.Path,
    evidence_dir: pathlib.Path,
    *,
    tsmuxer_bin: str,
    image: str,
    image_digest: str,
) -> list[dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="dv-samples-") as tmp_str:
        tmp = pathlib.Path(tmp_str)
        vid = tmp / "vid"
        aud = tmp / "aud"
        sub = tmp / "sub"
        vid.mkdir()
        aud.mkdir()
        sub.mkdir()

        # 1. Encode compact 24-frame synthetic HEVC video bitstreams.
        #    HDR10 BL (shared by FEL and MEL)
        _run([
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", "testsrc2=s=3840x2160:r=24000/1001:d=1.001", "-frames:v", "24",
            "-pix_fmt", "yuv420p10le", "-c:v", "libx265", "-preset", "fast", "-crf", "36",
            "-x265-params", "colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):max-cll=1000,400:repeat-headers=1:aud=1:hrd=1:vbv-maxrate=40000:vbv-bufsize=30000:keyint=24:min-keyint=24",
            str(vid / "bl_hdr10.hevc"),
        ])
        #    Profile 7 FEL 1080p EL (non-neutral synthetic signal -> 24 non-neutral / 0 neutral)
        _run([
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", "testsrc2=s=1920x1080:r=24000/1001:d=1.001", "-frames:v", "24",
            "-pix_fmt", "yuv420p10le", "-c:v", "libx265", "-preset", "fast", "-crf", "36",
            "-x265-params", "colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:repeat-headers=1:aud=1:hrd=1:vbv-maxrate=15000:vbv-bufsize=15000:keyint=24:min-keyint=24",
            str(vid / "el_fel_raw.hevc"),
        ])
        #    Profile 7 MEL 1080p EL (lossless constant 10-bit 512 -> 0 non-neutral / 24 neutral)
        neutral_yuv = vid / "neutral.yuv"
        neutral_yuv.write_bytes((b"\x00\x02" * (1920 * 1080 * 3 // 2)) * 24)
        _run([
            "ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p10le",
            "-s", "1920x1080", "-r", "24000/1001", "-i", str(neutral_yuv), "-frames:v", "24",
            "-pix_fmt", "yuv420p10le", "-c:v", "libx265", "-preset", "fast",
            "-x265-params", "lossless=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:repeat-headers=1:aud=1:hrd=1:vbv-maxrate=15000:vbv-bufsize=15000:keyint=24:min-keyint=24",
            str(vid / "el_mel_raw.hevc"),
        ])
        neutral_yuv.unlink()

        #    Profile 5 2160p BL (full-range unspecified colorimetry + P5 RPU)
        _run([
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", "testsrc2=s=3840x2160:r=24000/1001:d=1.001", "-frames:v", "24",
            "-pix_fmt", "yuv420p10le", "-c:v", "libx265", "-preset", "fast", "-crf", "36",
            "-x265-params", "range=full:colorprim=2:transfer=2:colormatrix=2:repeat-headers=1:aud=1:hrd=1:vbv-maxrate=40000:vbv-bufsize=30000:keyint=24:min-keyint=24",
            str(vid / "bl_p5_raw.hevc"),
        ])

        # 2. Generate 24-frame RPUs via dovi_tool + Profile 7 converter
        (tmp / "gen_p81.json").write_text(json.dumps({
            "cm_version": "V29",
            "profile": "8.1",
            "length": 24,
            "level5": {"active_area_left_offset": 0, "active_area_right_offset": 0, "active_area_top_offset": 0, "active_area_bottom_offset": 0},
            "level6": {"max_display_mastering_luminance": 1000, "min_display_mastering_luminance": 1, "max_content_light_level": 1000, "max_frame_average_light_level": 400},
        }), encoding="utf-8")
        (tmp / "gen_p5.json").write_text(json.dumps({
            "cm_version": "V29",
            "profile": "5",
            "length": 24,
            "level5": {"active_area_left_offset": 0, "active_area_right_offset": 0, "active_area_top_offset": 0, "active_area_bottom_offset": 0},
            "level6": {"max_display_mastering_luminance": 1000, "min_display_mastering_luminance": 1, "max_content_light_level": 1000, "max_frame_average_light_level": 400},
        }), encoding="utf-8")

        _run(["docker", "run", "--rm", "-v", f"{tmp}:/w", "--entrypoint", "dovi_tool", image, "generate", "-j", "/w/gen_p81.json", "-o", "/w/p81.bin"])
        _run(["docker", "run", "--rm", "-v", f"{tmp}:/w", "--entrypoint", "dovi_tool", image, "generate", "-j", "/w/gen_p5.json", "-o", "/w/p5.bin"])

        nals = [n for n in (tmp / "p81.bin").read_bytes().split(b"\x00\x00\x00\x01") if n]
        assert len(nals) == 24
        (tmp / "p7_fel.bin").write_bytes(b"".join(_transform_p81_nal_to_p7(n, fel=True) for n in nals))
        (tmp / "p7_mel.bin").write_bytes(b"".join(_transform_p81_nal_to_p7(n, fel=False) for n in nals))

        _run(["docker", "run", "--rm", "-v", f"{tmp}:/w", "--entrypoint", "dovi_tool", image, "inject-rpu", "-i", "/w/vid/el_fel_raw.hevc", "--rpu-in", "/w/p7_fel.bin", "-o", "/w/vid/el_fel_rpu.hevc"])
        _run(["docker", "run", "--rm", "-v", f"{tmp}:/w", "--entrypoint", "dovi_tool", image, "inject-rpu", "-i", "/w/vid/el_mel_raw.hevc", "--rpu-in", "/w/p7_mel.bin", "-o", "/w/vid/el_mel_rpu.hevc"])
        _run(["docker", "run", "--rm", "-v", f"{tmp}:/w", "--entrypoint", "dovi_tool", image, "inject-rpu", "-i", "/w/vid/bl_p5_raw.hevc", "--rpu-in", "/w/p5.bin", "-o", "/w/vid/bl_p5.hevc"])
        _run(["docker", "run", "--rm", "-v", f"{tmp}:/w", "--entrypoint", "dovi_tool", image, "mux", "--bl", "/w/vid/bl_hdr10.hevc", "--el", "/w/vid/el_fel_rpu.hevc", "-o", "/w/vid/bl_el_fel.hevc"])
        _run(["docker", "run", "--rm", "-v", f"{tmp}:/w", "--entrypoint", "dovi_tool", image, "mux", "--bl", "/w/vid/bl_hdr10.hevc", "--el", "/w/vid/el_mel_rpu.hevc", "-o", "/w/vid/bl_el_mel.hevc"])

        # 3. Generate all 6 synthetic audio bitstreams (each ~1.0s)
        _run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1.0", "-af", "pan=5.1|c0=0.2*c0|c1=0.2*c0|c2=0.15*c0|c3=0.1*c0|c4=0.15*c0|c5=0.15*c0", "-c:a", "ac3", "-b:a", "640k", str(aud / "core.ac3")])
        _run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=523.25:sample_rate=48000:duration=1.0", "-af", "pan=5.1|c0=0.2*c0|c1=0.2*c0|c2=0.15*c0|c3=0.1*c0|c4=0.15*c0|c5=0.15*c0", "-c:a", "eac3", "-b:a", "384k", str(aud / "ddp.eac3")])
        _run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=1.0", "-af", "pan=5.1|c0=0.2*c0|c1=0.2*c0|c2=0.15*c0|c3=0.1*c0|c4=0.15*c0|c5=0.15*c0", "-c:a", "dca", "-strict", "-2", "-b:a", "768k", str(aud / "core.dts")])

        core_ac3 = (aud / "core.ac3").read_bytes()
        ddp = (aud / "ddp.eac3").read_bytes()
        core_dts = (aud / "core.dts").read_bytes()

        thd_atmos, atmos_au_len = _make_truehd_stream(atmos=True)
        thd_71, thd71_au_len = _make_truehd_stream(atmos=False)
        (aud / "truehd_atmos.thd").write_bytes(thd_atmos)
        (aud / "truehd_atmos.thd+ac3").write_bytes(_interleave_thd_ac3(thd_atmos, atmos_au_len, core_ac3))
        (aud / "truehd_71.thd").write_bytes(thd_71)
        (aud / "truehd_71.thd+ac3").write_bytes(_interleave_thd_ac3(thd_71, thd71_au_len, core_ac3))
        (aud / "ddp_atmos.eac3").write_bytes(_make_ddp_atmos(ddp))
        (aud / "dtshdma.dtshd").write_bytes(_make_dtshd_stream(core_dts, dtsx=False))
        (aud / "dtsx.dtshd").write_bytes(_make_dtshd_stream(core_dts, dtsx=True))

        # 4. Generate multi-language PGS (.sup) and SRT (.srt) subtitle streams
        for lang in LANG_NAMES:
            _write_pgs_sup(sub / f"{lang}.sup", lang)
            for tag, prof in [("fel", "Profile 7 FEL"), ("mel", "Profile 7 MEL"), ("p5", "Profile 5")]:
                _write_srt(sub / f"{tag}_{lang}.srt", lang, prof)

        # 5. Mux the 3 MKV files + 3 UHD Blu-ray ISO files
        # Sample 1: DV Profile 7 FEL — TrueHD Atmos (eng), TrueHD 7.1 (fra), DD+ (spa)
        fel_mkv = out_dir / "dv-p7-fel-sample.mkv"
        fel_iso = out_dir / "dv-p7-fel-sample.iso"
        _run([
            "mkvmerge", "-q", "-o", str(fel_mkv),
            "--title", "DV-Analyzer Sample: Dolby Vision Profile 7 FEL",
            "--default-duration", "0:24000/1001fps", str(vid / "bl_el_fel.hevc"),
            "--language", "0:eng", "--track-name", "0:Dolby TrueHD Atmos 7.1", str(aud / "truehd_atmos.thd"),
            "--language", "0:fra", "--track-name", "0:Dolby TrueHD 7.1", str(aud / "truehd_71.thd"),
            "--language", "0:spa", "--track-name", "0:Dolby Digital Plus 5.1", str(aud / "ddp.eac3"),
            "--language", "0:eng", "--track-name", "0:English PGS", str(sub / "eng.sup"),
            "--language", "0:fra", "--track-name", "0:French PGS", str(sub / "fra.sup"),
            "--language", "0:jpn", "--track-name", "0:Japanese PGS", str(sub / "jpn.sup"),
            "--language", "0:eng", "--track-name", "0:English SRT", str(sub / "fel_eng.srt"),
            "--language", "0:fra", "--track-name", "0:French SRT", str(sub / "fel_fra.srt"),
            "--language", "0:deu", "--track-name", "0:German SRT", str(sub / "fel_deu.srt"),
        ])
        (tmp / "fel.meta").write_text("\n".join([
            'MUXOPT --no-pcr-on-video-pid --new-audio-pes --blu-ray-v3 --label="DV_ANALYZER_FEL_SAMPLE" --vbr --vbv-len=500',
            f'V_MPEGH/ISO/HEVC, "{vid / "bl_hdr10.hevc"}", fps=23.976, insertSEI, contSPS',
            f'V_MPEGH/ISO/HEVC, "{vid / "el_fel_rpu.hevc"}", fps=23.976, secondary',
            f'A_AC3, "{aud / "truehd_atmos.thd+ac3"}", lang=eng',
            f'A_AC3, "{aud / "truehd_71.thd+ac3"}", lang=fra',
            f'A_AC3, "{aud / "ddp.eac3"}", lang=spa',
            f'S_HDMV/PGS, "{sub / "eng.sup"}", fps=23.976, lang=eng',
            f'S_HDMV/PGS, "{sub / "fra.sup"}", fps=23.976, lang=fra',
            f'S_HDMV/PGS, "{sub / "jpn.sup"}", fps=23.976, lang=jpn',
        ]) + "\n", encoding="utf-8")
        _run([tsmuxer_bin, str(tmp / "fel.meta"), str(fel_iso)])
        fel_iso.chmod(0o644)

        # Sample 2: DV Profile 7 MEL — DTS:X (eng), DTS-HD MA (deu), DD+/Atmos (fra)
        mel_mkv = out_dir / "dv-p7-mel-sample.mkv"
        mel_iso = out_dir / "dv-p7-mel-sample.iso"
        _run([
            "mkvmerge", "-q", "-o", str(mel_mkv),
            "--title", "DV-Analyzer Sample: Dolby Vision Profile 7 MEL",
            "--default-duration", "0:24000/1001fps", str(vid / "bl_el_mel.hevc"),
            "--language", "0:eng", "--track-name", "0:DTS:X Master Audio 7.1.4", str(aud / "dtsx.dtshd"),
            "--language", "0:deu", "--track-name", "0:DTS-HD Master Audio 7.1", str(aud / "dtshdma.dtshd"),
            "--language", "0:fra", "--track-name", "0:Dolby Digital Plus Atmos 5.1", str(aud / "ddp_atmos.eac3"),
            "--language", "0:eng", "--track-name", "0:English PGS", str(sub / "eng.sup"),
            "--language", "0:deu", "--track-name", "0:German PGS", str(sub / "deu.sup"),
            "--language", "0:spa", "--track-name", "0:Spanish PGS", str(sub / "spa.sup"),
            "--language", "0:eng", "--track-name", "0:English SRT", str(sub / "mel_eng.srt"),
            "--language", "0:deu", "--track-name", "0:German SRT", str(sub / "mel_deu.srt"),
            "--language", "0:spa", "--track-name", "0:Spanish SRT", str(sub / "mel_spa.srt"),
            "--language", "0:jpn", "--track-name", "0:Japanese SRT", str(sub / "mel_jpn.srt"),
        ])
        (tmp / "mel.meta").write_text("\n".join([
            'MUXOPT --no-pcr-on-video-pid --new-audio-pes --blu-ray-v3 --label="DV_ANALYZER_MEL_SAMPLE" --vbr --vbv-len=500',
            f'V_MPEGH/ISO/HEVC, "{vid / "bl_hdr10.hevc"}", fps=23.976, insertSEI, contSPS',
            f'V_MPEGH/ISO/HEVC, "{vid / "el_mel_rpu.hevc"}", fps=23.976, secondary',
            f'A_DTS, "{aud / "dtsx.dtshd"}", lang=eng',
            f'A_DTS, "{aud / "dtshdma.dtshd"}", lang=deu',
            f'A_AC3, "{aud / "ddp_atmos.eac3"}", lang=fra',
            f'S_HDMV/PGS, "{sub / "eng.sup"}", fps=23.976, lang=eng',
            f'S_HDMV/PGS, "{sub / "deu.sup"}", fps=23.976, lang=deu',
            f'S_HDMV/PGS, "{sub / "spa.sup"}", fps=23.976, lang=spa',
        ]) + "\n", encoding="utf-8")
        _run([tsmuxer_bin, str(tmp / "mel.meta"), str(mel_iso)])

        # Sample 3: DV Profile 5 — DD+/Atmos (eng), DD+ (jpn), TrueHD Atmos (eng), DTS-HD MA (fra)
        p5_mkv = out_dir / "dv-p5-sample.mkv"
        p5_iso = out_dir / "dv-p5-sample.iso"
        _run([
            "mkvmerge", "-q", "-o", str(p5_mkv),
            "--title", "DV-Analyzer Sample: Dolby Vision Profile 5",
            "--default-duration", "0:24000/1001fps", str(vid / "bl_p5.hevc"),
            "--language", "0:eng", "--track-name", "0:Dolby Digital Plus Atmos 5.1", str(aud / "ddp_atmos.eac3"),
            "--language", "0:jpn", "--track-name", "0:Dolby Digital Plus 5.1", str(aud / "ddp.eac3"),
            "--language", "0:eng", "--track-name", "0:Dolby TrueHD Atmos 7.1", str(aud / "truehd_atmos.thd"),
            "--language", "0:fra", "--track-name", "0:DTS-HD Master Audio 7.1", str(aud / "dtshdma.dtshd"),
            "--language", "0:eng", "--track-name", "0:English PGS", str(sub / "eng.sup"),
            "--language", "0:jpn", "--track-name", "0:Japanese PGS", str(sub / "jpn.sup"),
            "--language", "0:spa", "--track-name", "0:Spanish PGS", str(sub / "spa.sup"),
            "--language", "0:eng", "--track-name", "0:English SRT", str(sub / "p5_eng.srt"),
            "--language", "0:fra", "--track-name", "0:French SRT", str(sub / "p5_fra.srt"),
            "--language", "0:jpn", "--track-name", "0:Japanese SRT", str(sub / "p5_jpn.srt"),
            "--language", "0:spa", "--track-name", "0:Spanish SRT", str(sub / "p5_spa.srt"),
        ])
        (tmp / "p5.meta").write_text("\n".join([
            'MUXOPT --no-pcr-on-video-pid --new-audio-pes --blu-ray-v3 --label="DV_ANALYZER_P5_SAMPLE" --vbr --vbv-len=500',
            f'V_MPEGH/ISO/HEVC, "{vid / "bl_p5.hevc"}", fps=23.976, insertSEI, contSPS',
            f'A_AC3, "{aud / "ddp_atmos.eac3"}", lang=eng',
            f'A_AC3, "{aud / "ddp.eac3"}", lang=jpn',
            f'A_AC3, "{aud / "truehd_atmos.thd+ac3"}", lang=eng',
            f'A_DTS, "{aud / "dtshdma.dtshd"}", lang=fra',
            f'S_HDMV/PGS, "{sub / "eng.sup"}", fps=23.976, lang=eng',
            f'S_HDMV/PGS, "{sub / "jpn.sup"}", fps=23.976, lang=jpn',
            f'S_HDMV/PGS, "{sub / "spa.sup"}", fps=23.976, lang=spa',
        ]) + "\n", encoding="utf-8")
        _run([tsmuxer_bin, str(tmp / "p5.meta"), str(p5_iso)])

        # 6. Run DV-Analyzer on all 6 samples and save clean evidence JSONs.
        targets = [
            ("dv-p7-fel-sample-mkv", fel_mkv, True),
            ("dv-p7-fel-sample-iso", fel_iso, True),
            ("dv-p7-mel-sample-mkv", mel_mkv, True),
            ("dv-p7-mel-sample-iso", mel_iso, True),
            ("dv-p5-sample-mkv", p5_mkv, False),
            ("dv-p5-sample-iso", p5_iso, False),
        ]
        results = []
        for slug, fpath, verify_res in targets:
            bundle_dir = tmp / f"out-{slug}"
            bundle_dir.mkdir(parents=True, exist_ok=True)
            cmd = [
                "docker", "run", "--rm",
                "-v", f"{out_dir}:/in:ro",
                "-v", f"{bundle_dir}:/out",
                image,
                "analyze", f"/in/{fpath.name}",
                "-o", "/out",
                "--sanitize-name", fpath.name,
                "--image-digest", image_digest,
            ]
            if verify_res:
                cmd.append("--verify-residuals")
            _run(cmd)
            ev = json.loads((bundle_dir / "evidence.json").read_text(encoding="utf-8"))
            (evidence_dir / f"{slug}.json").write_text(json.dumps(ev, indent=2) + "\n", encoding="utf-8")
            results.append({"slug": slug, "file": fpath.name, "bytes": fpath.stat().st_size})
        return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=pathlib.Path, default=DEFAULT_OUT)
    parser.add_argument("--evidence-dir", type=pathlib.Path, default=DEFAULT_EVIDENCE_DIR)
    parser.add_argument("--tsmuxer-bin", default=shutil.which("tsMuxeR") or os.environ.get("TSMUXER_BIN", "tsMuxeR"))
    parser.add_argument("--image", default=DEFAULT_IMAGE)
    parser.add_argument("--image-digest", default=DEFAULT_DIGEST)
    args = parser.parse_args()
    results = generate(
        args.out_dir.resolve(),
        args.evidence_dir.resolve(),
        tsmuxer_bin=args.tsmuxer_bin,
        image=args.image,
        image_digest=args.image_digest,
    )
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
