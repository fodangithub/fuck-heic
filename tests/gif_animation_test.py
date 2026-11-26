#!/usr/bin/env python3
"""
End-to-end tests for animated GIF playback in PhotoViewer.

Creates synthetic GIF89a fixtures (multi-frame, disposal methods, single-frame,
and a sibling static BMP), launches the Debug build of PhotoViewer, and verifies
automatic playback, infinite looping, visual pixel updates across frames,
transforms during playback, and preloader/navigation transitions.

Requires: Python 3.7+ (stdlib only) and a built Debug PhotoViewer.exe.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "PhotoViewer" / "bin" / "Debug" / "net9.0-windows" / "win-x64" / "PhotoViewer.exe"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8321
BASE = f"http://127.0.0.1:{PORT}"

_passed = 0
_failed = 0
_failures = []


def check(name, cond, detail=""):
    global _passed, _failed
    if cond:
        _passed += 1
        print(f"  PASS  {name}")
    else:
        _failed += 1
        _failures.append(f"{name}  ({detail})")
        print(f"  FAIL  {name}   {detail}")


def _request(method, path):
    req = urllib.request.Request(BASE + path, method=method)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get(path):
    return _request("GET", path)


def post(path):
    return _request("POST", path)


def get_screenshot_png():
    req = urllib.request.Request(BASE + "/screenshot", method="GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.read()


def decode_png_pixel_rgb(png_bytes, px, py):
    """Minimal stdlib PNG decoder returning (r, g, b) at (px, py) of an RGBA/RGB PNG."""
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n", "Invalid PNG signature"
    pos = 8
    width = height = bit_depth = color_type = 0
    idat = bytearray()
    while pos < len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos:pos + 4])[0]
        ctype = png_bytes[pos + 4:pos + 8]
        data = png_bytes[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type = struct.unpack(">IIBB", data[:10])
        elif ctype == b"IDAT":
            idat.extend(data)
        elif ctype == b"IEND":
            break

    assert bit_depth == 8 and color_type in (2, 6), f"Unsupported PNG format: {bit_depth}/{color_type}"
    bpp = 4 if color_type == 6 else 3
    raw = zlib.decompress(bytes(idat))
    stride = width * bpp
    recon = bytearray((py + 1) * stride)

    def paeth(a, b, c):
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        return b if pb <= pc else c

    src_i = 0
    for y in range(py + 1):
        ftype = raw[src_i]
        src_i += 1
        row_start = y * stride
        prev_start = (y - 1) * stride
        if ftype == 0:
            recon[row_start:row_start + stride] = raw[src_i:src_i + stride]
            src_i += stride
        elif ftype == 1:
            row_in = raw[src_i:src_i + stride]
            src_i += stride
            recon[row_start:row_start + bpp] = row_in[:bpp]
            for x in range(bpp, stride):
                recon[row_start + x] = (row_in[x] + recon[row_start + x - bpp]) & 0xFF
        elif ftype == 2:
            row_in = raw[src_i:src_i + stride]
            src_i += stride
            if y == 0:
                recon[row_start:row_start + stride] = row_in
            else:
                for x in range(stride):
                    recon[row_start + x] = (row_in[x] + recon[prev_start + x]) & 0xFF
        else:
            for x in range(stride):
                v = raw[src_i]
                src_i += 1
                a = recon[row_start + x - bpp] if x >= bpp else 0
                b = recon[prev_start + x] if y > 0 else 0
                c = recon[prev_start + x - bpp] if (y > 0 and x >= bpp) else 0
                if ftype == 3:
                    val = (v + ((a + b) >> 1)) & 0xFF
                elif ftype == 4:
                    val = (v + paeth(a, b, c)) & 0xFF
                else:
                    raise ValueError(f"Unknown PNG filter {ftype}")
                recon[row_start + x] = val

    idx = py * stride + px * bpp
    return recon[idx], recon[idx + 1], recon[idx + 2]


def _lzw_encode_uncompressed(indices):
    """Valid GIF LZW stream using 8-bit min code size + periodic clear codes (9-bit codes)."""
    min_code_size = 8
    clear_code = 256
    eoi_code = 257

    bit_buf = 0
    bit_count = 0
    out = bytearray()

    def write_code(code):
        nonlocal bit_buf, bit_count
        bit_buf |= (code << bit_count)
        bit_count += 9
        while bit_count >= 8:
            out.append(bit_buf & 0xFF)
            bit_buf >>= 8
            bit_count -= 8

    write_code(clear_code)
    since_clear = 0
    for px in indices:
        write_code(px)
        since_clear += 1
        if since_clear >= 200:
            write_code(clear_code)
            since_clear = 0
    write_code(eoi_code)
    if bit_count > 0:
        out.append(bit_buf & 0xFF)

    blocks = bytearray([min_code_size])
    for i in range(0, len(out), 255):
        chunk = out[i:i + 255]
        blocks.append(len(chunk))
        blocks.extend(chunk)
    blocks.append(0)  # block terminator
    return bytes(blocks)


def write_gif(path, width, height, palette_rgb, frames, loop_count=None):
    """Write a valid GIF89a file.

    palette_rgb: list of (r, g, b) tuples (padded to 256 entries).
    frames: list of dicts with keys:
        left, top, width, height, pixels (bytes of palette indices),
        delay_cs (1/100 s), disposal (0..3), transparent_index (int or None)
    """
    pal = list(palette_rgb) + [(0, 0, 0)] * (256 - len(palette_rgb))
    out = bytearray()
    out.extend(b"GIF89a")
    # Logical Screen Descriptor: 256-color global palette (packed = 0xF7)
    out.extend(struct.pack("<HHBBB", width, height, 0xF7, 0, 0))
    for r, g, b in pal[:256]:
        out.extend(bytes((r, g, b)))

    if loop_count is not None:
        # NETSCAPE2.0 application extension
        out.extend(b"\x21\xFF\x0BNETSCAPE2.0\x03\x01")
        out.extend(struct.pack("<H", loop_count))
        out.append(0x00)

    for f in frames:
        disposal = f.get("disposal", 0) & 0x07
        trans = f.get("transparent_index", None)
        delay_cs = f.get("delay_cs", 10)
        packed = (disposal << 2) | (1 if trans is not None else 0)
        # Graphic Control Extension
        out.extend(b"\x21\xF9\x04")
        out.extend(struct.pack("<BHB", packed, delay_cs, 0 if trans is None else trans))
        out.append(0x00)

        # Image Descriptor
        out.append(0x2C)
        out.extend(struct.pack("<HHHHB", f["left"], f["top"], f["width"], f["height"], 0x00))
        out.extend(_lzw_encode_uncompressed(f["pixels"]))

    out.append(0x3B)  # Trailer
    Path(path).write_bytes(out)


def write_solid_bmp(path, width, height, r, g, b):
    row_stride = (width * 3 + 3) & ~3
    img_size = row_stride * height
    file_size = 54 + img_size
    header = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 54)
    dib = struct.pack("<IIIHHIIIIII", 40, width, height, 1, 24, 0, img_size, 2835, 2835, 0, 0)
    row = bytes([b, g, r]) * width + b"\x00" * (row_stride - width * 3)
    Path(path).write_bytes(header + dib + row * height)


def wait_for_server(timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            return get("/info")
        except Exception:
            time.sleep(0.15)
    raise RuntimeError(f"PhotoViewer debug server did not become ready on {BASE}")


def wait_for_file(expected_name, timeout=5.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = get("/info")
        if last.get("file") and os.path.basename(last["file"]).lower() == expected_name.lower():
            return last
        time.sleep(0.08)
    return last


def main():
    if not EXE.exists():
        print(f"Debug executable not found: {EXE}")
        return 2

    tmpdir = Path(tempfile.mkdtemp(prefix="photoviewer_gif_test_"))
    proc = None
    try:
        # Palette: 0=transparent, 1=red, 2=green, 3=blue, 4=yellow, 5=magenta
        palette = [
            (0, 0, 0),
            (240, 20, 20),
            (20, 220, 20),
            (20, 60, 240),
            (240, 220, 20),
            (220, 20, 220),
        ]

        # 1) 4-frame animated GIF with explicit finite loop_count=1 (app must still infinite-loop!)
        anim_path = tmpdir / "01_anim_colors.gif"
        write_gif(
            anim_path, 160, 160, palette,
            frames=[
                {"left": 0, "top": 0, "width": 160, "height": 160, "pixels": bytes([1]) * (160 * 160), "delay_cs": 8, "disposal": 1},
                {"left": 0, "top": 0, "width": 160, "height": 160, "pixels": bytes([2]) * (160 * 160), "delay_cs": 8, "disposal": 1},
                {"left": 0, "top": 0, "width": 160, "height": 160, "pixels": bytes([3]) * (160 * 160), "delay_cs": 8, "disposal": 1},
                {"left": 0, "top": 0, "width": 160, "height": 160, "pixels": bytes([4]) * (160 * 160), "delay_cs": 8, "disposal": 1},
            ],
            loop_count=1,
        )

        # 2) Disposal & sub-rect animated GIF (tests disposal=1, disposal=3, disposal=2 + transparency)
        disposal_path = tmpdir / "02_disposal.gif"
        write_gif(
            disposal_path, 160, 160, palette,
            frames=[
                # Frame 0: full red canvas, do not dispose
                {"left": 0, "top": 0, "width": 160, "height": 160, "pixels": bytes([1]) * (160 * 160), "delay_cs": 35, "disposal": 1},
                # Frame 1: centered 80x80 green box, restore to previous (so frame 2 should NOT have green in center!)
                {"left": 40, "top": 40, "width": 80, "height": 80, "pixels": bytes([2]) * (80 * 80), "delay_cs": 35, "disposal": 3, "transparent_index": 0},
                # Frame 2: top-left 40x40 blue box, restore to background (clears top-left to transparent on frame 3!)
                {"left": 0, "top": 0, "width": 40, "height": 40, "pixels": bytes([3]) * (40 * 40), "delay_cs": 35, "disposal": 2, "transparent_index": 0},
                # Frame 3: bottom-right 40x40 yellow box; top-left must now be cleared to dark viewport background (#1E1E1E)
                {"left": 120, "top": 120, "width": 40, "height": 40, "pixels": bytes([4]) * (40 * 40), "delay_cs": 35, "disposal": 1, "transparent_index": 0},
            ],
            loop_count=0,
        )

        # 3) Single-frame static GIF
        static_gif_path = tmpdir / "03_static.gif"
        write_gif(
            static_gif_path, 160, 160, palette,
            frames=[
                {"left": 0, "top": 0, "width": 160, "height": 160, "pixels": bytes([5]) * (160 * 160), "delay_cs": 10, "disposal": 0},
            ],
        )

        # 4) Static sibling BMP
        static_bmp_path = tmpdir / "04_static.bmp"
        write_solid_bmp(static_bmp_path, 160, 160, 100, 140, 200)

        print(f"Launching PhotoViewer with {anim_path} ...")
        proc = subprocess.Popen([str(EXE), str(anim_path)])
        info = wait_for_server()

        # ---- Test 1: Animated GIF opens and starts automatically ----
        print("\n[1] Animated GIF opens & plays automatically (infinite loop)")
        check("isAnimated is True on open", info.get("isAnimated") is True, str(info))
        check("frameCount == 4", info.get("frameCount") == 4, str(info.get("frameCount")))
        check("slideshow isAutoPlaying remains False", info.get("isAutoPlaying") is False, str(info.get("isAutoPlaying")))
        check("dimensions match logical screen 160x160",
              info["image"]["pixelWidth"] == 160 and info["image"]["pixelHeight"] == 160,
              str(info.get("image")))

        seen_frames = set()
        max_loops = 0
        deadline = time.time() + 3.0
        while time.time() < deadline:
            cur = get("/info")
            seen_frames.add(cur.get("currentFrame"))
            max_loops = max(max_loops, cur.get("gifLoopCount", 0))
            if len(seen_frames) == 4 and max_loops >= 2:
                break
            time.sleep(0.025)

        check("visited all 4 frames automatically", seen_frames == {0, 1, 2, 3}, f"seen={seen_frames}")
        check("infinite loop wrapped >= 2 times (ignoring finite GIF loop=1)", max_loops >= 2, f"max_loops={max_loops}")

        # Verify actual rendered pixels change visually across frames (sample exact rendered image center)
        bounds = get("/renderbounds")
        cx = bounds["left"] + bounds["width"] // 2
        cy = bounds["top"] + bounds["height"] // 2
        seen_colors = set()
        deadline = time.time() + 4.0
        while time.time() < deadline and len(seen_colors) < 3:
            png = get_screenshot_png()
            rgb = decode_png_pixel_rgb(png, cx, cy)
            seen_colors.add((rgb[0] > 150, rgb[1] > 150, rgb[2] > 150))
            time.sleep(0.06)
        check("rendered viewport pixels visually changed across frames", len(seen_colors) >= 3, f"colors={seen_colors}")

        # ---- Test 2: Transforms (zoom + rotate) keep animation playing ----
        print("\n[2] Zoom & rotate preserve GIF animation")
        post("/rotate?deg=90")
        post("/zoom?scale=2")
        before_loops = get("/info").get("gifLoopCount", 0)
        deadline = time.time() + 1.5
        after_loops = before_loops
        while time.time() < deadline:
            after_loops = get("/info").get("gifLoopCount", 0)
            if after_loops > before_loops:
                break
            time.sleep(0.05)
        check("GIF keeps looping while rotated and zoomed", after_loops > before_loops,
              f"{before_loops} -> {after_loops}")

        # ---- Test 3: Disposal methods (1, 2, 3) & sub-rect compositing ----
        print("\n[3] Disposal=1/2/3 & sub-rect compositing")
        d_info = post("/open?path=" + urllib.parse.quote(str(disposal_path)))
        check("disposal GIF is animated", d_info.get("isAnimated") is True, str(d_info))
        check("disposal GIF has 4 frames", d_info.get("frameCount") == 4, str(d_info.get("frameCount")))

        d_bounds = get("/renderbounds")
        dcx = d_bounds["left"] + d_bounds["width"] // 2
        dcy = d_bounds["top"] + d_bounds["height"] // 2
        dtlx = d_bounds["left"] + 15
        dtly = d_bounds["top"] + 15

        frame_pngs = {}
        deadline = time.time() + 6.0
        while time.time() < deadline and len(frame_pngs) < 4:
            cur = get("/info")
            idx = cur.get("currentFrame")
            if idx not in frame_pngs:
                png = get_screenshot_png()
                cur2 = get("/info")
                # Only record if frame didn't flip mid-screenshot
                if cur2.get("currentFrame") == idx:
                    frame_pngs[idx] = png
            time.sleep(0.04)

        check("captured all 4 disposal frames", len(frame_pngs) == 4, f"captured={sorted(frame_pngs.keys())}")
        if len(frame_pngs) == 4:
            c0 = decode_png_pixel_rgb(frame_pngs[0], dcx, dcy)
            c1 = decode_png_pixel_rgb(frame_pngs[1], dcx, dcy)
            c2 = decode_png_pixel_rgb(frame_pngs[2], dcx, dcy)
            tl2 = decode_png_pixel_rgb(frame_pngs[2], dtlx, dtly)
            tl3 = decode_png_pixel_rgb(frame_pngs[3], dtlx, dtly)
            check("frame 0 center is red", c0[0] > 180 and c0[1] < 80 and c0[2] < 80, str(c0))
            check("frame 1 center is green (sub-rect overlay)", c1[1] > 180 and c1[0] < 80 and c1[2] < 80, str(c1))
            check("frame 2 center restored to red (disposal=3)", c2[0] > 180 and c2[1] < 80 and c2[2] < 80, str(c2))
            check("frame 2 top-left is blue (sub-rect overlay)", tl2[2] > 180 and tl2[0] < 80 and tl2[1] < 80, str(tl2))
            check("frame 3 top-left cleared to dark bg (disposal=2)", tl3[0] < 50 and tl3[1] < 50 and tl3[2] < 50, str(tl3))

        # ---- Test 4: Single-frame GIF is static ----
        print("\n[4] Single-frame GIF is treated as static")
        s_info = post("/open?path=" + urllib.parse.quote(str(static_gif_path)))
        check("single-frame GIF isAnimated is False", s_info.get("isAnimated") is False, str(s_info))
        check("single-frame GIF frameCount == 1", s_info.get("frameCount") == 1, str(s_info.get("frameCount")))

        # ---- Test 5: Navigating away stops animation; navigating back restarts cached GIF ----
        print("\n[5] Navigate GIF -> static BMP -> back to cached GIF")
        post("/open?path=" + urllib.parse.quote(str(anim_path)))
        check("re-opened animated GIF is playing", get("/info").get("isAnimated") is True)

        # Navigate to 04_static.bmp via Prev (wraps from index 0 to index 3)
        post("/nav/prev")
        bmp_info = wait_for_file("04_static.bmp")
        check("navigated to 04_static.bmp", os.path.basename(bmp_info["file"]) == "04_static.bmp", str(bmp_info.get("file")))
        check("animation stopped on static BMP", bmp_info.get("isAnimated") is False, str(bmp_info))

        # Navigate forward back to 01_anim_colors.gif (hits ImagePreloader cache!)
        post("/nav/next")
        back_info = wait_for_file("01_anim_colors.gif")
        check("navigated back to 01_anim_colors.gif", os.path.basename(back_info["file"]) == "01_anim_colors.gif", str(back_info.get("file")))
        check("cached GIF is animated again", back_info.get("isAnimated") is True, str(back_info))
        deadline = time.time() + 1.5
        loops_after_nav = 0
        while time.time() < deadline:
            loops_after_nav = get("/info").get("gifLoopCount", 0)
            if loops_after_nav >= 1:
                break
            time.sleep(0.05)
        check("cached GIF loops after navigating back", loops_after_nav >= 1, f"loops={loops_after_nav}")

        print("\n" + "=" * 46)
        print(f"  {_passed} passed, {_failed} failed")
        if _failures:
            print("  Failures:")
            for f in _failures:
                print(f"    - {f}")
        print("=" * 46)
        return 0 if _failed == 0 else 1
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
