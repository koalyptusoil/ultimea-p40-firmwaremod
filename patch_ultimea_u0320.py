#!/usr/bin/env python3
"""
Ultimea U0320 (MT5862 / MT9255 BGA) Low-Latency & 24-bit Color Firmware Patcher

Applies verified, exact-length in-place patches to stock MstarUpgrade9255BGA.bin
(U0320-VER3.19) with zero external dependencies (pure Python 3 standard library).

Usage:
    python3 patch_ultimea_u0320.py MstarUpgrade9255BGA.bin MstarUpgrade9255BGA_lowlatency_v3.bin
    python3 patch_ultimea_u0320.py --verify MstarUpgrade9255BGA_lowlatency_v3.bin
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import sys
import zlib

EXPECTED_SIZE = 1506418720
HEADER_SIZE = 0x4000
STOCK_HEADER_CRC = 0x773C04AB

TVCONFIG_OFF = 0x804000
TVCONFIG_SIZE = 0x2000000

VENDOR_CHUNK0_OFF = 0x455FF000
VENDOR_CHUNK0_SIZE = 0x63FF064
VENDOR_CHUNK1_OFF = 0x4B9FF000
VENDOR_CHUNK1_SIZE = 0x507E058

# --- tvconfig text patches ---
DISP_OLD = b"[MjcEffect]\n#MJC Level 0:Off 1:Low 2:Middle 3:High\nMEMC_Effect = 2;"
DISP_NEW = b"[MjcEffect]\n#MJC Level 0:Off 1:Low 2:Middle 3:High\nMEMC_Effect = 0;"

PQ_OLD = (
    b"tDynamicNRTbl_Motion_HDMI_DTV = \\\n"
    b"{   {0x68, 0x45, 0x23, 0x01, 0x00, 0x00, 0x00, 0x00}, \\\n"
    b"    {0xA8, 0x89, 0x67, 0x45, 0x23, 0x01, 0x00, 0x00}, \\\n"
    b"    {0xC8, 0xAB, 0x89, 0x67, 0x45, 0x23, 0x01, 0x00}, \\\n"
    b"    {0xE8, 0xCD, 0xAB, 0x89, 0x67, 0x45, 0x23, 0x00}, };"
)
PQ_NEW = (
    b"tDynamicNRTbl_Motion_HDMI_DTV = \\\n"
    b"{   {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00}, \\\n"
    b"    {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00}, \\\n"
    b"    {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00}, \\\n"
    b"    {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00}, };"
)

TRAPEZOID_COLOR_OLD = b"MALI_OUTPUT_COLOR    =        RGB565;"
TRAPEZOID_COLOR_NEW = b"MALI_OUTPUT_COLOR    =      ARGB8888;"

# --- vendor chunk 0: /vendor/bin/trapezoidServer Thumb-2 patches ---
# Each entry: (name, pre_bytes, old_bytes, new_bytes, post_bytes)
TRAPEZOID_BIN_PATCHES = [
    (
        "DisplayThread::initDisplayInfo (clamp mBufferCount 8 -> 2)",
        bytes.fromhex("5e4ab0fbf7f07a44"),
        bytes.fromhex("082828bf0820"),
        bytes.fromhex("022828bf0220"),
        bytes.fromhex("206459480aae3146"),
    ),
    (
        "DrawingThread::onFrameAvailable (drop stale frames at >= 2)",
        bytes.fromhex("527222f00702801a"),
        bytes.fromhex("0429"),
        bytes.fromhex("0129"),
        bytes.fromhex("c4f8bc011adb1b4d"),
    ),
    (
        "DrawingThread::onFrameAvailable (loop drop until 1 frame left)",
        bytes.fromhex("527222f00702801a"),
        bytes.fromhex("0529"),
        bytes.fromhex("0229"),
        bytes.fromhex("c4f8c001e8dc4046"),
    ),
    (
        "DrawingThread::onFrameAvailable (NOP logcat print in drop loop)",
        bytes.fromhex("7e44042029463246"),
        bytes.fromhex("04f0defb"),
        bytes.fromhex("00bf00bf"),
        bytes.fromhex("d4f8c001d4f88813"),
    ),
    (
        "DrawingThread::onFrameAvailable (NOP 60Hz property_set IPC)",
        bytes.fromhex("08f9314839467844"),
        bytes.fromhex("04f059fd"),
        bytes.fromhex("00bf00bf"),
        bytes.fromhex("04f5dc78404604f0"),
    ),
    (
        "DrawingThread::threadLoop (skip 60Hz showfps/dumpfb property_get)",
        bytes.fromhex("4050002103f06cfc"),
        bytes.fromhex("02ae"),
        bytes.fromhex("23e0"),
        bytes.fromhex("5c21304603f037f9"),
    ),
]

# --- vendor chunk 1: /vendor/lib/modules/xcker.ko Thumb-2 patch ---
# MI_DISP_IMPL_XC_SetWin_EX: force PQ GameMode = 1 & XC No-Delay LowLatency = 1 on MAIN_WINDOW
XCKER_OLD = bytes.fromhex(
    "905d0000"
    "99f87c27"  # ldrb.w r2, [r9, #1916]
    "40f20003c0f200032046069305920793fff7feff059a82420cd0069b22462846"
    "93f87c17"  # ldrb.w r1, [r3, #1916]
    "ecf76efc"
)
XCKER_NEW = bytes.fromhex(
    "905d0000"
    "012200bf"  # movs r2, #1; nop
    "40f20003c0f200032046069305920793fff7feff059a82420cd0069b22462846"
    "012100bf"  # movs r1, #1; nop
    "ecf76efc"
)

# --- vendor chunk 1: init .rc services to disable ---
INIT_SERVICE_BLOCKS = [
    (
        "init.fusion.rc:k2logcat",
        b"# k2logcat service\n"
        b"service k2logcat /vendor/bin/k2logcat\n"
        b"    class main\n"
        b"    oneshot\n"
        b"    seclabel u:r:mt_k2logcat:s0",
    ),
    (
        "init.fusion.rc:aiaq-audio",
        b"# aiaq_audio service\n"
        b"service aiaq-audio /vendor/bin/aiaq_audio\n"
        b"    setenv LD_LIBRARY_PATH /system/lib\n"
        b"    class main\n"
        b"    user system\n"
        b"    group system\n"
        b"    console\n"
        b"    oneshot\n"
        b"    seclabel u:r:mt_aiaq_audio-svc:s0",
    ),
    (
        "init.fusion.rc:set_swap",
        b"# set_swap service\n"
        b"service set_swap /vendor/bin/sh /vendor/bin/set_swap.sh\n"
        b"    class late_start\n"
        b"    user root\n"
        b"    group root\n"
        b"    console\n"
        b"    oneshot\n"
        b"    seclabel u:r:shell:s0",
    ),
    (
        "android.hardware.cas@1.0-service.rc",
        b"service vendor.cas-hal-1-0 /vendor/bin/hw/android.hardware.cas@1.0-service\n"
        b"    class hal\n"
        b"    user media\n"
        b"    group mediadrm drmrpc\n"
        b"    ioprio rt 4\n"
        b"    writepid /dev/cpuset/foreground/tasks\n",
    ),
    (
        "vendor.mediatek.hardware.wifidisplay@1.0-service.rc",
        b"service wifidisplay-hal-1-0 /vendor/bin/hw/vendor.mediatek.hardware.wifidisplay@1.0-service\n"
        b"    class hal animation\n"
        b"    user system\n"
        b"    group system inet net_admin net_raw\n",
    ),
    (
        "vendor.mediatek.tv.mtkloadingequalizer@1.0-service.rc",
        b"service tv-mtkloadingequalizer-1-0 /vendor/bin/hw/vendor.mediatek.tv.mtkloadingequalizer@1.0-service\n"
        b"    class hal\n"
        b"    user system\n"
        b"    group root media system graphics input bluetooth shell drmrpc media_rw\n",
    ),
]

BUILD_PROP_START = b"\nro.product.first_api_level=28\nro.vendor.build.date=Wed Apr "
BUILD_PROP_END = b"st.bluetooth.aiccoex=true\nbluetooth.enable_timeout_ms=11000\n"


def compute_crc32_slice(path: str, end_offset: int) -> int:
    crc = 0
    with open(path, "rb") as f:
        rem = end_offset
        while rem > 0:
            chunk = f.read(min(4 * 1024 * 1024, rem))
            if not chunk:
                break
            crc = zlib.crc32(chunk, crc)
            rem -= len(chunk)
    return crc & 0xFFFFFFFF


def verify_bin(path: str) -> None:
    size = os.path.getsize(path)
    if size < HEADER_SIZE + 32:
        raise ValueError(f"File too small ({size} bytes)")
    with open(path, "rb") as f:
        hdr = f.read(HEADER_SIZE)
        hdr_crc = zlib.crc32(hdr) & 0xFFFFFFFF
        f.seek(size - 32)
        footer = f.read(32)

    if footer[:8] != b"12345678":
        raise ValueError(f"Invalid MStar footer magic: {footer[:8]!r}")
    if footer[16:] != hdr[:16]:
        raise ValueError("MStar footer header-echo mismatch")

    stored_hdr_crc, stored_full_crc = struct.unpack("<II", footer[8:16])
    calc_full_crc = compute_crc32_slice(path, size - 20)

    print(f"File:       {path} ({size} bytes)")
    print(f"Header CRC: stored=0x{stored_hdr_crc:08x}, calc=0x{hdr_crc:08x}")
    print(f"Full CRC:   stored=0x{stored_full_crc:08x}, calc=0x{calc_full_crc:08x}")
    if stored_hdr_crc != hdr_crc or stored_full_crc != calc_full_crc:
        raise ValueError("CRC32 verification FAILED")
    print("Verification PASSED.")


def replace_exact_once(buf: bytearray, old: bytes, new: bytes, label: str) -> int:
    if len(old) != len(new):
        raise ValueError(f"{label}: length mismatch ({len(old)} != {len(new)})")
    cnt = buf.count(old)
    if cnt != 1:
        raise ValueError(f"{label}: expected 1 occurrence, found {cnt}")
    idx = buf.index(old)
    buf[idx : idx + len(new)] = new
    return idx


def comment_out_service_block(block: bytes) -> bytes:
    lines = block.split(b"\n")
    out = []
    for line in lines:
        if line.startswith(b"service "):
            out.append(b"#off    " + line[8:])
        elif line.startswith(b" "):
            out.append(b"#" + line[1:])
        else:
            out.append(line)
    res = b"\n".join(out)
    assert len(res) == len(block)
    return res


def build_1080p_sdr_edid(base_2k: bytes, port: int) -> bytes:
    assert len(base_2k) == 256
    assert base_2k[128] == 0x02 and base_2k[129] == 0x03
    old_dtd_off = base_2k[130]
    pos = 132
    new_blocks = bytearray()

    while pos < 128 + old_dtd_off:
        hdr = base_2k[pos]
        tag = (hdr >> 5) & 7
        blen = hdr & 0x1F
        payload = bytearray(base_2k[pos + 1 : pos + 1 + blen])
        pos += 1 + blen

        if tag == 2:
            vics = []
            for b in payload:
                vic = b & 0x7F
                assert vic < 93, f"Unexpected 4K VIC {vic}"
                if vic == 16:
                    b |= 0x80
                vics.append(b)
            payload = bytearray(vics)
        elif tag == 3 and bytes(payload[:3]) == b"\xd8\x5d\xc4":
            continue
        elif tag == 7 and payload[0] in (5, 6, 14, 15):
            continue

        new_blocks.append((tag << 5) | len(payload))
        new_blocks.extend(payload)

    dtds = bytearray()
    dpos = 128 + old_dtd_off
    new_dtd_off = 4 + len(new_blocks)
    max_dtd_space = 127 - new_dtd_off
    while dpos + 18 <= 255:
        dtd = base_2k[dpos : dpos + 18]
        dpos += 18
        if dtd[0] == 0 and dtd[1] == 0:
            break
        if len(dtds) + 18 <= max_dtd_space:
            dtds.extend(dtd)

    blk0 = bytearray(base_2k[:128])
    blk0[127] = (-sum(blk0[:127])) & 0xFF
    blk1 = bytearray(128)
    blk1[0:4] = bytes([0x02, 0x03, new_dtd_off, base_2k[131]])
    blk1[4 : 4 + len(new_blocks)] = new_blocks
    blk1[new_dtd_off : new_dtd_off + len(dtds)] = dtds
    blk1[127] = (-sum(blk1[:127])) & 0xFF

    edid = bytes(blk0 + blk1)
    assert len(edid) == 256 and sum(edid[:128]) % 256 == 0 and sum(edid[128:]) % 256 == 0
    return edid


def patch_edids_in_tvconfig(tvc: bytearray) -> None:
    hdr = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    pos = 0
    active_4k: dict[int, list[int]] = {}
    template_2k: dict[int, list[bytes]] = {}

    while True:
        idx = tvc.find(hdr, pos)
        if idx == -1 or idx + 256 > len(tvc):
            break
        pos = idx + 8
        d = bytes(tvc[idx : idx + 256])
        if d[128] != 0x02 or d[129] != 0x03:
            continue
        hact = d[56] | ((d[58] & 0xF0) << 4)
        vact = d[59] | ((d[61] & 0xF0) << 4)
        dtd_off = d[130]
        if dtd_off < 4 or dtd_off > 127:
            continue

        p = 132
        has_hdr = False
        has_hf = False
        has_3d = False
        port_num = None
        while p < 128 + dtd_off:
            h = d[p]
            tag = (h >> 5) & 7
            bl = h & 0x1F
            pl = d[p + 1 : p + 1 + bl]
            p += 1 + bl
            if tag == 3 and pl[:3] == b"\x03\x0c\x00" and len(pl) >= 5:
                if pl[4] == 0x00 and pl[3] in (0x10, 0x20, 0x30, 0x40):
                    port_num = pl[3] >> 4
                if bl >= 10:
                    has_3d = True
            elif tag == 3 and pl[:3] == b"\xd8\x5d\xc4":
                has_hf = True
            elif tag == 7 and len(pl) >= 1 and pl[0] == 6:
                has_hdr = True

        if port_num is not None:
            if hact == 3840 and vact == 2160 and has_hdr and has_hf and has_3d and dtd_off == 81:
                active_4k.setdefault(port_num, []).append(idx)
            elif hact == 1920 and vact == 1080 and has_hdr and not has_hf and dtd_off == 38:
                template_2k.setdefault(port_num, []).append(d)

    for port in (1, 2, 3, 4):
        assert len(active_4k.get(port, [])) == 1, f"Expected 1 4K HDR EDID for port {port}"
        assert len(template_2k.get(port, [])) == 1, f"Expected 1 2K template for port {port}"
        new_edid = build_1080p_sdr_edid(template_2k[port][0], port)
        off = active_4k[port][0]
        tvc[off : off + 256] = new_edid
        print(f"  [tvconfig] Patched HDMI port {port} EDID -> 1080p60 SDR at 0x{TVCONFIG_OFF + off:08x}")


def patch_build_prop(
    old_prop: bytes,
    *,
    keep_adb: bool,
    disable_keystone: bool,
) -> bytes:
    replacements = [
        (b"vendor.mstar.debug.hwcomposer20=12", b"vendor.mstar.debug.hwcomposer20=0"),
        (b"vendor.mstar.cap.framerate=30", b"vendor.mstar.cap.framerate=60"),
        (b"persist.svt.auto.trapezoid=1", b"persist.svt.auto.trapezoid=0"),
        (b"persist.svt.auto.AutoFocus=1", b"persist.svt.auto.AutoFocus=0"),
        (b"ro.svt.boot.video.animation=TRUE", b"ro.svt.boot.video.animation=FALSE"),
        (b"persist.logd.size.main=1048576", b"persist.logd.size.main=65536"),
        (b"persist.logd.size.system=524288", b"persist.logd.size.system=65536"),
        (b"persist.logd.size.crash=262144", b"persist.logd.size.crash=65536"),
        (b"ro.logd.size=5242880", b"ro.logd.size=65536"),
    ]
    if not keep_adb:
        replacements += [
            (b"service.adb.tcp.port=5555", b"service.adb.tcp.port=-1"),
            (b"persist.adb.tcp.port=5555", b"persist.adb.tcp.port=-1"),
            (b"persist.service.adb.enable=1", b"persist.service.adb.enable=0"),
            (b"ro.adb.secure=0", b"ro.adb.secure=1"),
        ]
    if disable_keystone:
        replacements.append((b"vendor.mstar.trapezoid.enable=1", b"vendor.mstar.trapezoid.enable=0"))

    new_prop = old_prop
    for old, new in replacements:
        cnt = new_prop.count(old)
        assert cnt == 1, f"build.prop: expected 1 match for {old!r}, got {cnt}"
        new_prop = new_prop.replace(old, new, 1)

    new_prop += b"vendor.mstar.vdec.lowlatencymode=1\n"

    # Compensate net length delta inside comment line(s) so ext4 i_size stays identical
    delta = len(new_prop) - len(old_prop)
    comment1 = b"# autogenerated by vendor_buildinfo.sh"
    comment2 = b"# ADDITIONAL VENDOR BUILD PROPERTIES"
    assert new_prop.count(comment1) == 1 and new_prop.count(comment2) == 1

    if delta > 0:
        # Shorten comment1 (and comment2 if needed)
        target_c1 = b"# lowlatency"
        max_trim1 = len(comment1) - len(target_c1)
        if delta <= max_trim1:
            pad = max_trim1 - delta
            new_c1 = target_c1 + (b" " * pad)
            new_prop = new_prop.replace(comment1, new_c1, 1)
        else:
            new_prop = new_prop.replace(comment1, target_c1, 1)
            rem = delta - max_trim1
            new_c2 = b"# VENDOR PROPS" + (b" " * (len(comment2) - len(b"# VENDOR PROPS") - rem))
            assert len(new_c2) == len(comment2) - rem
            new_prop = new_prop.replace(comment2, new_c2, 1)
    elif delta < 0:
        new_prop = new_prop.replace(comment1, comment1 + (b" " * (-delta)), 1)

    assert len(new_prop) == len(old_prop), f"build.prop delta mismatch: {len(new_prop)} != {len(old_prop)}"
    return new_prop


def patch_firmware(
    src_path: str,
    dst_path: str,
    *,
    keep_adb: bool = False,
    disable_keystone: bool = False,
    rgb565: bool = False,
    keep_edid: bool = False,
) -> None:
    size = os.path.getsize(src_path)
    if size != EXPECTED_SIZE:
        raise ValueError(
            f"Unexpected input size {size} (expected {EXPECTED_SIZE} for stock U0320-VER3.19 MstarUpgrade9255BGA.bin)"
        )

    with open(src_path, "rb") as f:
        orig_hdr = f.read(HEADER_SIZE)
        if (zlib.crc32(orig_hdr) & 0xFFFFFFFF) != STOCK_HEADER_CRC:
            raise ValueError("Input file header CRC32 does not match stock U0320-VER3.19 MstarUpgrade9255BGA.bin")

    print(f"Copying {src_path} -> {dst_path} ...")
    shutil.copyfile(src_path, dst_path)

    with open(dst_path, "r+b") as f:
        # 1. U-Boot header script
        f.seek(0)
        hdr = bytearray(f.read(HEADER_SIZE))
        for old, new in [
            (b"KDebug=1", b"KDebug=0"),
            (b"bootvideo.enable=1", b"bootvideo.enable=0"),
            (b"ac loglevel 3", b"ac loglevel 0"),
        ]:
            replace_exact_once(hdr, old, new, f"U-Boot header {old.decode()}")
        f.seek(0)
        f.write(hdr)
        new_hdr_crc = zlib.crc32(hdr) & 0xFFFFFFFF
        print(f"[header] Patched U-Boot script (CRC32 = 0x{new_hdr_crc:08x})")

        # 2. tvconfig partition
        f.seek(TVCONFIG_OFF)
        tvc = bytearray(f.read(TVCONFIG_SIZE))
        off = replace_exact_once(tvc, DISP_OLD, DISP_NEW, "DispoutDev.ini MEMC_Effect")
        print(f"[tvconfig] MEMC_Effect = 0 at 0x{TVCONFIG_OFF + off:08x}")
        off = replace_exact_once(tvc, PQ_OLD, PQ_NEW, "PQConfig.ini HDMI DNR")
        print(f"[tvconfig] Zeroed HDMI Temporal 3D DNR at 0x{TVCONFIG_OFF + off:08x}")
        if not rgb565:
            off = replace_exact_once(tvc, TRAPEZOID_COLOR_OLD, TRAPEZOID_COLOR_NEW, "trapezoidcorrect.ini ARGB8888")
            print(f"[tvconfig] MALI_OUTPUT_COLOR = ARGB8888 at 0x{TVCONFIG_OFF + off:08x}")
        if not keep_edid:
            patch_edids_in_tvconfig(tvc)
        f.seek(TVCONFIG_OFF)
        f.write(tvc)

        # 3. vendor chunk 0 (/vendor/bin/trapezoidServer)
        f.seek(VENDOR_CHUNK0_OFF)
        c0 = bytearray(f.read(VENDOR_CHUNK0_SIZE))
        for desc, pre, old_b, new_b, post in TRAPEZOID_BIN_PATCHES:
            off = replace_exact_once(c0, pre + old_b + post, pre + new_b + post, desc)
            print(f"[trapezoidServer] {desc} at 0x{VENDOR_CHUNK0_OFF + off + len(pre):08x}")
        f.seek(VENDOR_CHUNK0_OFF)
        f.write(c0)

        # 4. vendor chunk 1 (xcker.ko, init .rc files, vendor/build.prop)
        f.seek(VENDOR_CHUNK1_OFF)
        c1 = bytearray(f.read(VENDOR_CHUNK1_SIZE))

        off = replace_exact_once(c1, XCKER_OLD, XCKER_NEW, "xcker.ko SetWin_EX GameMode+NoDelay")
        print(f"[xcker.ko] Forced PQ GameMode + XC No-Delay at 0x{VENDOR_CHUNK1_OFF + off:08x}")

        for name, block in INIT_SERVICE_BLOCKS:
            off = replace_exact_once(c1, block, comment_out_service_block(block), name)
            print(f"[vendor/init] Disabled {name} at 0x{VENDOR_CHUNK1_OFF + off:08x}")

        s_cnt = c1.count(BUILD_PROP_START)
        e_cnt = c1.count(BUILD_PROP_END)
        assert s_cnt == 1 and e_cnt == 1, f"build.prop anchors not unique ({s_cnt}, {e_cnt})"
        bp_start = c1.index(BUILD_PROP_START)
        bp_end = c1.index(BUILD_PROP_END) + len(BUILD_PROP_END)
        old_prop = bytes(c1[bp_start:bp_end])
        new_prop = patch_build_prop(old_prop, keep_adb=keep_adb, disable_keystone=disable_keystone)
        c1[bp_start:bp_end] = new_prop
        print(f"[vendor/build.prop] Patched ({len(new_prop)} bytes) at 0x{VENDOR_CHUNK1_OFF + bp_start:08x}")

        f.seek(VENDOR_CHUNK1_OFF)
        f.write(c1)

        # 5. Update MStar footer CRCs
        f.seek(size - 32)
        footer = f.read(32)
        assert footer[:8] == b"12345678" and footer[16:] == orig_hdr[:16]
        f.seek(size - 24)
        f.write(struct.pack("<I", new_hdr_crc))

    new_full_crc = compute_crc32_slice(dst_path, size - 20)
    with open(dst_path, "r+b") as f:
        f.seek(size - 20)
        f.write(struct.pack("<I", new_full_crc))
    print(f"[footer] Updated full CRC32 = 0x{new_full_crc:08x}")
    print(f"Done! Output written to: {dst_path}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Patch stock Ultimea U0320 (MT5862/MT9255) MstarUpgrade9255BGA.bin for low latency and 24-bit color."
    )
    parser.add_argument("input_bin", help="Path to stock MstarUpgrade9255BGA.bin (or image to --verify)")
    parser.add_argument("output_bin", nargs="?", help="Path to write patched firmware .bin")
    parser.add_argument("--verify", action="store_true", help="Verify MStar footer CRC32 checksums and exit")
    parser.add_argument("--keep-adb", action="store_true", help="Keep Wi-Fi ADB on port 5555 enabled")
    parser.add_argument("--disable-keystone", action="store_true", help="Set vendor.mstar.trapezoid.enable=0 (no digital keystone)")
    parser.add_argument("--rgb565", action="store_true", help="Keep stock 16-bit RGB565 instead of 24-bit ARGB8888")
    parser.add_argument("--keep-edid", action="store_true", help="Keep stock 4K/HDR EDIDs instead of native 1080p60 SDR")
    args = parser.parse_args()

    if args.verify:
        verify_bin(args.input_bin)
        return 0

    if not args.output_bin:
        parser.error("output_bin is required unless --verify is passed")

    patch_firmware(
        args.input_bin,
        args.output_bin,
        keep_adb=args.keep_adb,
        disable_keystone=args.disable_keystone,
        rgb565=args.rgb565,
        keep_edid=args.keep_edid,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
