#!/usr/bin/env python3
"""Linux build of Wild Commander Improved: the steps of build.ps1 as stages.

The Makefile calls one stage at a time (``wcbuild.py <stage>``); each stage
reads what the earlier ones left in Build/ and stops with an error the way
build.ps1 throws. The order, the commands and the checks follow build.ps1;
the comments there say why each step exists.

Tools come from the environment: SJASMPLUS, MHMT, PYTHON (the interpreter
with the ``z80`` module, for the machine tests), REFERENCE (the exe/ tree of
the original WC, pentevo/soft/WC/exe). Like build.ps1 the build writes the
runtime tree into the committed exe/ (the tests read exe/boot.$C): a build
that reproduces the release leaves ``git status exe`` clean.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / 'Build'
DRV = BUILD / 'driver-runtime'
EXE = ROOT / 'exe'

SJASMPLUS = os.environ.get('SJASMPLUS', 'sjasmplus')
MHMT = os.environ.get('MHMT', 'mhmt')
PYTHON = os.environ.get('PYTHON', sys.executable)
REFERENCE = os.environ.get('REFERENCE', '')


class BuildError(Exception):
    pass


def fail(msg: str):
    raise BuildError(msg)


def rel(p: Path) -> str:
    """Paths are handed to the tools relative to the project root (cwd)."""
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def run(cmd, cwd: Path = ROOT, what: str = '', quiet: bool = False):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd,
                       stdout=subprocess.PIPE if quiet else None,
                       stderr=subprocess.STDOUT if quiet else None)
    if r.returncode != 0:
        if quiet and r.stdout:
            sys.stdout.write(r.stdout.decode(errors='replace'))
        fail(f'{what or cmd[0]} failed (exit {r.returncode}).')
    return r


def sjasm(src: str, *, raw: str | None = None, sym: str | None = None,
          lst: str | None = None, defines=(), cwd: Path = ROOT, what: str = ''):
    cmd = [SJASMPLUS, '--nologo', '--msg=err']
    cmd += [f'-D{d}' for d in defines]
    if raw:
        cmd.append(f'--raw={raw}')
    if sym:
        cmd.append(f'--sym={sym}')
    if lst:
        cmd.append(f'--lst={lst}')
    cmd.append(src)
    run(cmd, cwd=cwd, what=what or f'{src} assembly')


def sha256(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def rm(*paths: Path):
    for p in paths:
        Path(p).unlink(missing_ok=True)


def set_hrust_packed_length(path: Path):
    """MHMT copies the unpacked size into +4; DEHR2 needs the stream length."""
    b = bytearray(path.read_bytes())
    if len(b) < 12 or b[0] != 0x48 or b[1] != 0x52:
        fail(f'not an HR block: {path}')
    if len(b) > 0xFFFF:
        fail(f'HR block does not fit the 16-bit length: {path}')
    b[4] = len(b) & 0xFF
    b[5] = (len(b) >> 8) & 0xFF
    path.write_bytes(bytes(b))


def mhmt_pack(raw: Path, packed: Path, verify: bool = True):
    """Pack with MHMT (HRUST), fix the length word, check the unpack."""
    rm(packed)
    run([MHMT, '-hst', '-zxh', rel(raw), rel(packed)], what=f'packing {raw.name}', quiet=True)
    set_hrust_packed_length(packed)
    if verify:
        check = packed.with_name(packed.name + '.verify')
        rm(check)
        run([MHMT, '-hst', '-zxh', '-d', rel(packed), rel(check)],
            what=f'unpack check of {packed.name}', quiet=True)
        if sha256(check) != sha256(raw):
            fail(f'{packed.name} does not unpack byte-for-byte.')
        rm(check)


def mhmt_unpack(packed: Path, raw: Path):
    rm(raw)
    run([MHMT, '-hst', '-zxh', '-d', rel(packed), rel(raw)], what=f'unpacking {packed.name}', quiet=True)


def symbols(path: Path) -> dict[str, int]:
    out = {}
    for m in re.finditer(r'(?m)^([^\s:]+):\s+EQU\s+0x([0-9A-Fa-f]+)', path.read_text(errors='replace')):
        out[m.group(1)] = int(m.group(2), 16)
    return out


def sym(table: dict[str, int], name: str, where: str) -> int:
    if name not in table:
        fail(f'{name} not found in {where}.')
    return table[name]


def py(script: str, *args, cwd: Path = ROOT, what: str = ''):
    run([PYTHON, '-B', str(ROOT / script), *[str(a) for a in args]], cwd=cwd,
        what=what or script)


# ---------------------------------------------------------------- stages

def stage_textcheck():
    """Active sources and texts are UTF-8 without BOM (build.ps1)."""
    exts = {'.asm', '.a80', '.s', '.c', '.h', '.txt', '.md'}
    for top in (ROOT / 'source', ROOT / 'FTViewConvert'):
        for p in top.rglob('*'):
            if not p.is_file() or p.suffix.lower() not in exts:
                continue
            if '/to delete/' in str(p).replace('\\', '/'):
                continue
            b = p.read_bytes()
            if b[:3] == b'\xef\xbb\xbf':
                fail(f'UTF-8 BOM is forbidden: {p}')
            try:
                b.decode('utf-8')
            except UnicodeDecodeError:
                fail(f'File is not valid UTF-8: {p}')


DRIVER_CHECKS = [
    ('DIDENEMO', 959, '9e093cc840ab0a810332232b9e74b36c9f09068c39452b1900876e9ccf4d6756'),
    ('DIDESMUC', 903, 'f9985ca2f5595979a02198991e9d412ed2cf43215def0c6310ebeac1edd4c635'),
    ('DSDZC', 1164, 'f3909ee06932ab8bea15894a3541b16614dfaa21641f207944d020b3e09de953'),
    ('DSDNGS', 1378, '468c306c1f10a6956faae65472315f37d78117779ceabd8ee371e2e72ede4ebe'),
]
STOCK_SDZC_CPD = '06742113aff8306b39a1a808ae6042cafc784d7dc9ee6aa0b178d75f9825c03d'


def stage_drivers():
    DRV.mkdir(parents=True, exist_ok=True)
    # The four original drivers must give the runtime images inside WildDOS.
    for name, length, digest in DRIVER_CHECKS:
        out = DRV / f'{name}.bin'
        rm(out)
        sjasm(f'source/{name}.ASM', raw=rel(out), sym=rel(DRV / f'{name}.sym'),
              lst=rel(DRV / f'{name}.lst'), what=f'{name}.ASM assembly')
        if out.stat().st_size != length:
            fail(f'Unexpected {name} runtime size.')
        if sha256(out) != digest:
            fail(f'{name} runtime hash mismatch: {sha256(out)}')
    # IDE drivers with CHS addressing, packed for FILEX.WMF.
    for name in ('DIDENEMO', 'DIDESMUC'):
        chs = f'{name}_CHS'
        raw = DRV / f'{chs}.bin'
        rm(raw)
        sjasm(f'source/{name}.ASM', raw=rel(raw), sym=rel(DRV / f'{chs}.sym'),
              lst=rel(DRV / f'{chs}.lst'), defines=['IDE_CHS'], what=f'{chs} assembly')
        if raw.stat().st_size > 0x800:
            fail(f'{chs} exceeds the #3800..#3FFF driver window.')
        mhmt_pack(raw, DRV / f'{chs}.CPD')
    # Diagnostic artifact: the rebuilt SD-ZC, packed and checked, not shipped.
    mhmt_pack(DRV / 'DSDZC.bin', DRV / 'DSDZC.fixed.CPD')
    # The shipped SD-ZC stays the exact stock HR stream.
    if sha256(ROOT / 'source/DOSpSDZC35.CPD') != STOCK_SDZC_CPD:
        fail('Stock SD-ZC packed hash mismatch.')
    # SD-ZC with the sector check before write-back (goes into FILEX.WMF).
    stock_raw = DRV / 'DSDZC_STOCK.bin'
    guard_raw = DRV / 'DSDZC_GUARD.bin'
    rm(stock_raw, guard_raw, DRV / 'DSDZC_GUARD.sym', DRV / 'SDZC_GUARD_PAGE.bin')
    mhmt_unpack(ROOT / 'source/DOSpSDZC35.CPD', stock_raw)
    sjasm('source/DSDZC_GUARD.ASM', sym=rel(DRV / 'DSDZC_GUARD.sym'),
          lst=rel(DRV / 'DSDZC_GUARD.lst'), what='DSDZC_GUARD.ASM assembly')
    mhmt_pack(guard_raw, DRV / 'DSDZC_GUARD.CPD')
    if stock_raw.stat().st_size != 1164:
        fail('Unexpected stock SD-ZC runtime size.')
    py('tools/check_sdzc_guard.py', stock_raw, guard_raw, DRV / 'DSDZC_GUARD.sym',
       what='SD-ZC guard variant check')


def stage_resources():
    sjasm('source/WMF_RUNTIME.ASM', raw='Build/WMF_RUNTIME.bin', sym='Build/WMF_RUNTIME.sym',
          lst='Build/WMF_RUNTIME.lst', what='WMF_RUNTIME.ASM assembly')
    mlz = (ROOT / 'source/MLZ50F.CCB').read_bytes()
    dehr = (ROOT / 'source/DEHR1M.CCB').read_bytes()
    if len(mlz) != 0xE9 or len(dehr) != 0x117:
        fail('MLZ50F.CCB or DEHR1M.CCB has the wrong size (#E9 and #117).')
    if (ROOT / 'source/FONT32L3.CDB').stat().st_size != 0x800:
        fail('FONT32L3.CDB has the wrong size (#800).')
    (BUILD / 'DECODERS.bin').write_bytes(mlz + dehr)
    mhmt_pack(ROOT / 'source/FONT32L3.CDB', BUILD / 'FONT32L3.CPD')
    mhmt_pack(BUILD / 'DECODERS.bin', BUILD / 'DECODERS.CPD')


def stage_core():
    """Symbol pass of BOOT.ASM, the WildDOS interface, the CORE32 code stream."""
    names = ['boot.symbol-pass.bin', 'boot.symbol-pass.sym', 'boot.symbol-pass.lst',
             'CORE32_WDOS_SYMBOLS.INC']
    rm(*(BUILD / n for n in names))
    sjasm('source/BOOT.ASM', raw='Build/boot.symbol-pass.bin', sym='Build/boot.symbol-pass.sym',
          lst='Build/boot.symbol-pass.lst', defines=['WDOS_SYMBOL_PASS=1'],
          what='BOOT.ASM symbol pass')
    py('tools/make_core32_ext_symbols.py',
       '--source', ROOT / 'source/CORE32_EXT.ASM',
       '--source', ROOT / 'source/plugins/filex/FILEX.ASM',
       '--source', ROOT / 'source/plugins/filex/FILEX_RUNTIME.ASM',
       '--symbols', BUILD / 'boot.symbol-pass.sym',
       '--output', BUILD / 'CORE32_WDOS_SYMBOLS.INC',
       what='CORE32 extension interface generation')
    t = symbols(BUILD / 'boot.symbol-pass.sym')
    where = 'boot.symbol-pass.sym'
    start = sym(t, 'WDOS.START', where)
    end = sym(t, 'WDOS.END', where)
    dr1 = sym(t, 'WDOS.DR1', where)
    off = sym(t, 'WDOS.CORE32', where) - 0x6011
    data = (BUILD / 'boot.symbol-pass.bin').read_bytes()
    if data[off - 12] != 0x21:
        fail('CORE32 not found at WDOS.CORE32 in the symbol pass.')
    runtime = data[off:off + end - start]
    (BUILD / 'CORE32_RUNTIME.bin').write_bytes(runtime)
    (BUILD / 'CORE32_CODE.bin').write_bytes(runtime[:dr1 - start])
    (BUILD / 'CORE32_RAW.bin').write_bytes(runtime[dr1 - start:])
    mhmt_pack(BUILD / 'CORE32_CODE.bin', BUILD / 'CORE32_CODE.CPD')


def stage_extension():
    names = ['CORE32_EXT.raw.bin', 'CORE32_EXT.CPD', 'CORE32_EXT.sym', 'CORE32_EXT.lst',
             'CORE32_EXT_BOOT.bin', 'CORE32_EXT_OVL.bin', 'CORE32_EXT.bin',
             'CORE32_EXT_OVERLAY.INC', 'boot.measure.sym', 'boot.measure.bin']
    rm(*(BUILD / n for n in names))
    sjasm('source/CORE32_EXT_BUILD.ASM', raw='Build/CORE32_EXT.raw.bin',
          sym='Build/CORE32_EXT.sym', lst='Build/CORE32_EXT.lst', what='CORE32_EXT.ASM assembly')
    py('tools/split_overlay.py', '--raw', BUILD / 'CORE32_EXT.raw.bin',
       '--symbols', BUILD / 'CORE32_EXT.sym', '--boot', BUILD / 'CORE32_EXT_BOOT.bin',
       '--overlay', BUILD / 'CORE32_EXT_OVL.bin', '--installed', BUILD / 'CORE32_EXT.bin',
       '--inc', BUILD / 'CORE32_EXT_OVERLAY.INC', what='CORE32 extension overlay split')
    py('tools/check_overlay_refs.py', BUILD / 'CORE32_EXT.lst',
       what='CORE32 boot part overlay reference check')
    if (BUILD / 'CORE32_EXT.bin').stat().st_size > 0x4000:
        fail('CORE32 extension exceeds one 16-KiB physical page.')
    # Measure pass: where the two extension streams go in boot.$C.
    sjasm('source/BOOT.ASM', raw='Build/boot.measure.bin', sym='Build/boot.measure.sym',
          defines=['WDOS_MEASURE_PASS=1'], what='BOOT.ASM measure pass')
    t = symbols(BUILD / 'boot.measure.sym')
    part1_room = 0xBF60 - sym(t, 'WDOS_EXTENSION_PACKED', 'boot.measure.sym')
    part2_room = 0xE000 - sym(t, 'WDOS_EXTENSION2_PACKED', 'boot.measure.sym') - 2
    r = subprocess.run([PYTHON, '-B', str(ROOT / 'tools/split_extension.py'),
                        '--raw', 'Build/CORE32_EXT_BOOT.bin',
                        '--part1-room', str(part1_room), '--part2-room', str(part2_room),
                        '--mhmt', MHMT, '--work', 'Build'],
                       cwd=ROOT, stdout=subprocess.PIPE, text=True)
    if r.returncode != 0:
        fail(f'boot.$C does not fit 32768 bytes: no extension split with part 1 room '
             f'{part1_room} and tail {part2_room}.')
    m = re.search(r'split=(\d+) part1=(\d+) part2=(\d+)', r.stdout)
    if not m:
        fail(f'Unexpected split_extension.py output: {r.stdout}')
    split, part2_len = int(m.group(1)), int(m.group(3))
    part2_start = 0xC000 + split
    print(f'CORE32 extension split at #{part2_start:04X}: part 2 stream {part2_len} '
          f'of {part2_room} bytes of tail room')
    ext = (BUILD / 'CORE32_EXT_BOOT.bin').read_bytes()
    (BUILD / 'CORE32_EXT1.bin').write_bytes(ext[:split])
    (BUILD / 'CORE32_EXT2.bin').write_bytes(ext[split:])
    mhmt_pack(BUILD / 'CORE32_EXT1.bin', BUILD / 'CORE32_EXT.CPD')
    mhmt_pack(BUILD / 'CORE32_EXT2.bin', BUILD / 'CORE32_EXT2.CPD')
    (BUILD / 'CORE32_EXT_PARTS.INC').write_text(
        f'; created by tools/linux/wcbuild.py\nWDOS_EXT_PART2_START EQU 0x{part2_start:04X}\n')


def stage_filex():
    out = BUILD / 'FILEX.WMF'
    rm(out, BUILD / 'FILEX.sym', BUILD / 'FILEX.lst')
    sjasm('source/plugins/filex/FILEX.ASM', sym='Build/FILEX.sym', lst='Build/FILEX.lst',
          what='FILEX.ASM assembly')
    if not out.is_file():
        fail('FILEX.WMF was not created.')
    if out.stat().st_size > 512 + 0x4000:
        fail('FILEX.WMF exceeds one 16-KiB runtime page.')


def stage_boot():
    """Main pass of BOOT.ASM, the CORE32 tail check, HoBeta."""
    payload = BUILD / 'boot.payload.bin'
    rm(payload)
    sjasm('source/BOOT.ASM', raw='Build/boot.payload.bin', sym='Build/boot.sym',
          lst='Build/boot.lst', what='BOOT.ASM assembly')
    if 'Negative BLOCK' in (BUILD / 'boot.lst').read_text(errors='replace'):
        fail('BOOT.ASM: negative DS (a module outgrew its fixed slot), see Build/boot.lst.')
    tail_end = sym(symbols(BUILD / 'boot.sym'), 'WDOS_BOOT_TAIL_END', 'boot.sym')
    logical = tail_end - 0x6011
    data = payload.read_bytes()
    core = (BUILD / 'CORE32_RUNTIME.bin').read_bytes()
    trailing = logical + 12
    if len(data) != trailing + len(core):
        fail(f'boot payload tail is not the CORE32 module: {len(data)} bytes.')
    for i in range(len(core)):
        if data[trailing + i] != core[i]:
            fail(f'CORE32 of the main pass differs from the symbol pass at +#{i:04X}.')
    payload.write_bytes(data[:logical])
    length = logical
    if length < 0x7000 or length > 0x8000 - 17:
        fail(f'Unexpected boot payload size: {length}')
    boot = EXE / 'boot.$C'
    rm(boot)
    py('tools/pack_hobeta.py', payload, boot, '--length', length, '--expected-size', length,
       what='HoBeta packing')
    if boot.stat().st_size > 0x8000:
        fail('boot.$C is longer than 32768 bytes: TS-Conf BIOS would not boot it '
             'from 32-KiB clusters.')
    print(f'boot.$C SHA-256: {sha256(boot)}')


PLUGINS = ROOT / 'source/plugins'


def need(path: Path, what: str, limit: int | None = None):
    if not path.is_file():
        fail(f'{what} was not created.')
    if limit is not None and path.stat().st_size > limit:
        fail(f'{what} is longer than {limit} bytes.')


def stage_plugins():
    """The plugins build.ps1 assembles itself or through the plugin scripts."""
    # TXTEDIT: the header 512 bytes, the code must stay below ENTRYN #B700.
    sjasm('source/plugins/txt_editor/TXTEDIT.ASM', raw='Build/TXTEDIT.WMF',
          sym='Build/TXTEDIT.sym', lst='Build/TXTEDIT.lst', what='TXTEDIT.ASM assembly')
    need(BUILD / 'TXTEDIT.WMF', 'TXTEDIT.WMF', 512 + 0x3700)
    # TXTVIEW: tables up to date; the code below its row history at #A800.
    py('tools/make_txthex_tables.py', '--check', what='TXT/HEX encoding table check')
    sjasm('source/plugins/txthex_viewer/TXTVIEW.ASM', raw='Build/TXTVIEW.WMF',
          sym='Build/TXTVIEW.sym', lst='Build/TXTVIEW.lst', what='TXTVIEW.ASM assembly')
    need(BUILD / 'TXTVIEW.WMF', 'TXTVIEW.WMF', 512 + 0x2800)
    # TXTVIEW2 (VDAC2): the font generated with Pillow's BASIC layout, as the
    # Windows wheel renders it (raqm of the Linux wheel shapes 700 glyphs
    # differently).
    v2 = PLUGINS / 'txthex_viewer_VDAC2'
    run([PYTHON, '-B', str(ROOT / 'tools/linux/gen_assets_basic.py')], cwd=v2,
        what='TXTVIEW2 font generation')
    (v2 / 'build').mkdir(exist_ok=True)
    sjasm('src/main.asm', raw='../../../Build/TXTVIEW2.WMF', sym='build/TXTVIEW2.sym',
          lst='build/TXTVIEW2.lst', cwd=v2, what='TXTVIEW2 assembly')
    need(BUILD / 'TXTVIEW2.WMF', 'TXTVIEW2.WMF')
    # UNZIP.
    uz = PLUGINS / 'unzip.wmf'
    (uz / 'build').mkdir(exist_ok=True)
    sjasm('src/unzip.asm', sym='build/code.sym', lst='build/code.lst', cwd=uz, what='UNZIP code')
    sjasm('src/wmf.asm', sym='build/UNZIP.sym', lst='build/UNZIP.lst', cwd=uz, what='UNZIP WMF')
    need(uz / 'build/code.bin', 'UNZIP code image', 0x4000)
    need(uz / 'build/UNZIP.WMF', 'UNZIP.WMF')
    # VIDEO_PL: its OUTPUT is video_pl.wmf in the current directory.
    rm(BUILD / 'video_pl.wmf', BUILD / 'VIDEO_PL.WMF')
    sjasm('../source/plugins/video_pl/PLUGXX.ASM', sym='VIDEO_PL.sym', lst='VIDEO_PL.lst',
          cwd=BUILD, what='VIDEO_PL assembly')
    need(BUILD / 'video_pl.wmf', 'VIDEO_PL.WMF')
    (BUILD / 'video_pl.wmf').rename(BUILD / 'VIDEO_PL.WMF')
    # PLM and SETUP: one 16-KiB page.
    for name, src in (('PLM', 'source/plugins/plm/PLM.ASM'),
                      ('SETUP', 'source/plugins/setup/SETUP.ASM')):
        rm(BUILD / f'{name}.WMF')
        sjasm(src, sym=f'Build/{name}.sym', lst=f'Build/{name}.lst', what=f'{name}.ASM assembly')
        need(BUILD / f'{name}.WMF', f'{name}.WMF', 512 + 0x4000)
    # The plugins with their own directory and build/.
    for d, src, name in (('FDI2FDD', 'FDI2FDD.ASM', 'FDI2FDD'), ('format', 'FORMAT.ASM', 'FORMAT'),
                         ('find', 'FIND.ASM', 'FIND'), ('menu', 'MENU.ASM', 'MENU'),
                         ('file_cr', 'PLUG06.ASM', 'FILE_CR')):
        pd = PLUGINS / d
        (pd / 'build').mkdir(exist_ok=True)
        rm(pd / f'build/{name}.WMF')
        sjasm(src, sym=f'build/{name}.sym', lst=f'build/{name}.lst', cwd=pd, what=f'{name} assembly')
        need(pd / f'build/{name}.WMF', f'{name}.WMF')
    # Harnesses of the FORMAT tests.
    ft = PLUGINS / 'format/tests'
    sjasm('layout_harness.asm', sym='../build/layout_harness.sym', cwd=ft, what='layout harness')
    sjasm('sectors_harness.asm', sym='../build/sectors_harness.sym', cwd=ft, what='sectors harness')
    # Test plugins of tests/core32_unreal: built with the core, never shipped.
    for name in ('CORE32T', 'FILEXT', 'FILEXNST'):
        rm(BUILD / f'{name}.WMF')
        sjasm(f'tests/core32_unreal/{name}.ASM', sym=f'Build/{name}.sym', lst=f'Build/{name}.lst',
              what=f'{name}.ASM assembly')
        need(BUILD / f'{name}.WMF', f'{name}.WMF', None if name == 'CORE32T' else 512 + 0x4000)


def stage_ftview():
    """FTVIEW with SDCC 4.3.0 (sdcc, sdasz80, sdldz80 in PATH)."""
    py('source/plugins/ftview/build.py', '--out', BUILD / 'ftview', what='FTVIEW.WMF build')
    need(BUILD / 'ftview/FTVIEW.WMF', 'FTVIEW.WMF')


# Files of exe/ that the project keeps itself; everything else comes from the
# reference tree of the original WC.
PROJECT_OWNED = {'boot.$C', 'WC_History.txt', 'WC_todo.txt', 'Help.txt',
                 'WC/TXTEDIT.WMF', 'WC/TXTVIEW.WMF', 'WC/TXTVIEW2.WMF', 'WC/TXTVIEW2.LIC',
                 'WC/UNZIP.WMF', 'WC/CHKDSK.WMF', 'WC/FTVIEW.WMF', 'WC/VIDEO_PL.WMF',
                 'WC/FILE_CR.WMF'}
RETIRED = {'WC/RE.WMF'}


def reference_exe() -> Path:
    if not REFERENCE:
        fail('REFERENCE is not set (the exe/ tree of the original WC).')
    ref = Path(REFERENCE)
    if not ref.is_dir():
        fail(f'Reference exe directory not found: {ref}')
    return ref


def stage_exe():
    """The runtime tree exe/: reference files, the plugins built, wc.ini."""
    ref = reference_exe()
    owned = {p.lower() for p in PROJECT_OWNED}
    retired = {p.lower() for p in RETIRED}
    for f in sorted(ref.rglob('*')):
        if not f.is_file():
            continue
        r = f.relative_to(ref).as_posix()
        if r.lower() in owned or r.lower() in retired:
            continue
        dst = EXE / r
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, dst)
    wc = EXE / 'WC'
    py('tools/install_filex_runtime.py', '--provider', BUILD / 'FILEX.WMF', '--wc-dir', wc,
       what='FILEX runtime installation')
    for src, dst in ((BUILD / 'TXTEDIT.WMF', wc / 'TXTEDIT.WMF'),
                     (BUILD / 'ftview/FTVIEW.WMF', wc / 'FTVIEW.WMF'),
                     (BUILD / 'ftview/FTVIEW.WMF', PLUGINS / 'ftview/ftview.wmf'),
                     (BUILD / 'VIDEO_PL.WMF', wc / 'VIDEO_PL.WMF'),
                     (BUILD / 'VIDEO_PL.WMF', PLUGINS / 'video_pl/video_pl.wmf'),
                     (PLUGINS / 'file_cr/build/FILE_CR.WMF', wc / 'FILE_CR.WMF'),
                     (BUILD / 'TXTVIEW.WMF', wc / 'TXTVIEW.WMF'),
                     (BUILD / 'TXTVIEW2.WMF', wc / 'TXTVIEW2.WMF'),
                     (BUILD / 'TXTVIEW2.WMF', PLUGINS / 'txthex_viewer_VDAC2/TXTVIEW2.WMF'),
                     (PLUGINS / 'txthex_viewer_VDAC2/fonts/OFL.txt', wc / 'TXTVIEW2.LIC')):
        shutil.copyfile(src, dst)
    rm(wc / 'RE.WMF')
    # wc.ini: OEM text with single CRs, edited byte for byte (Latin-1).
    ini = wc / 'wc.ini'
    text = ini.read_bytes().decode('latin-1')
    text = re.sub(r'(?im)(^|[\r\n])([ \t]*)RE\.WMF(?=[ \t;\r\n]|$)', r'\1\2TXTVIEW.WMF', text)
    m = re.search(r'DEFINE\s+WC_VERSION\s+"([^"]+)"', (ROOT / 'source/VERSION.ASM').read_text())
    if not m:
        fail('WC_VERSION not found in VERSION.ASM.')
    text = re.sub(r'\AWild Commander v1\.1[0-9]*i?(?=\r|\n|$)', lambda _: m.group(1), text)
    text = text.replace('3 - by size)', '3 - by size, 4 - by date)')
    text = text.replace('\rINFO=0;', '\rINFO=1;')
    ini.write_bytes(text.encode('latin-1'))
    py('tools/install_unzip_runtime.py', '--plugin', PLUGINS / 'unzip.wmf/build/UNZIP.WMF',
       '--wc-dir', wc, what='UNZIP runtime installation')
    py('tools/install_chkdsk_runtime.py', '--plugin', wc / 'CHKDSK.WMF', '--wc-dir', wc,
       what='CHKDSK runtime installation')
    for name, plugin in (('plm', BUILD / 'PLM.WMF'), ('setup', BUILD / 'SETUP.WMF'),
                         ('fdi2fdd', PLUGINS / 'FDI2FDD/build/FDI2FDD.WMF'),
                         ('format', PLUGINS / 'format/build/FORMAT.WMF'),
                         ('find', PLUGINS / 'find/build/FIND.WMF'),
                         ('menu', PLUGINS / 'menu/build/MENU.WMF')):
        py(f'tools/install_{name}_runtime.py', '--plugin', plugin, '--wc-dir', wc,
           what=f'{name.upper()} runtime installation')


EXPECTED_MISMATCH = {
    'boot.$C': None, 'WC_History.txt': None, 'WC_todo.txt': None, 'Help.txt': None,
    'WC/FILEX.WMF': None, 'WC/TXTEDIT.WMF': None, 'WC/RE.WMF': 'MISSING_ACTUAL',
    'WC/TXTVIEW.WMF': 'EXTRA_ACTUAL', 'WC/TXTVIEW2.WMF': 'EXTRA_ACTUAL',
    'WC/TXTVIEW2.LIC': 'EXTRA_ACTUAL', 'WC/UNZIP.WMF': None, 'WC/CHKDSK.WMF': None,
    'WC/FTVIEW.WMF': None, 'WC/VIDEO_PL.WMF': None, 'WC/PLM.WMF': 'EXTRA_ACTUAL',
    'WC/SETUP.WMF': 'EXTRA_ACTUAL', 'WC/FDI2FDD.WMF': 'EXTRA_ACTUAL',
    'WC/FORMAT.WMF': 'EXTRA_ACTUAL', 'WC/FIND.WMF': 'EXTRA_ACTUAL',
    'WC/MENU.WMF': 'EXTRA_ACTUAL', 'WC/FILE_CR.WMF': None, 'WC/wc.ini': None,
}


def stage_audit():
    """exe/ against the reference: the 21 + 1 expected differences, no others."""
    ref = reference_exe()
    report = BUILD / 'hash-report.tsv'
    subprocess.run([PYTHON, '-B', str(ROOT / 'tools/verify_hashes.py'), '--actual', str(EXE),
                    '--reference', str(ref), '--format', 'tsv', '--output', str(report)], cwd=ROOT)
    rows = [line.split('\t') for line in report.read_text().splitlines()]
    head = rows[0]
    rows = [dict(zip(head, r)) for r in rows[1:] if r and r[0]]
    bad = {r['path']: r['status'] for r in rows if r['status'] != 'MATCH'}
    unexpected = sorted(set(bad) - set(EXPECTED_MISMATCH))
    missing = sorted(set(EXPECTED_MISMATCH) - set(bad))
    if unexpected or missing:
        fail(f'Hash verification failed: unexpected {unexpected}, missing {missing}. See {report}')
    for path, status in EXPECTED_MISMATCH.items():
        if status and bad[path] != status:
            fail(f'Unexpected audit status for {path}: {bad[path]}')
    matches = sum(1 for r in rows if r['status'] == 'MATCH')
    print(f'exe audit: {matches} MATCH, {len(bad)} expected differences from the reference')
    print(f'boot.$C SHA-256: {sha256(EXE / "boot.$C")}')


# What build.ps1 writes into the tree; after a build it must equal git.
CHECK_PATHS = ['exe', 'source/plugins/ftview/ftview.wmf', 'source/plugins/video_pl/video_pl.wmf',
               'source/plugins/txthex_viewer_VDAC2/TXTVIEW2.WMF',
               'source/plugins/txthex_viewer_VDAC2/src']
# FTVIEW carries "Build xxxx", the first 4 hex digits of a hash of its src/.
# The FTVIEW.WMF of 46b5be4 says dad1, while the src/ of that commit gives
# e202: it was built from a working tree that was never committed. The code
# is the same; only these 4 bytes may differ.
FTVIEW_FILES = {'exe/WC/FTVIEW.WMF', 'source/plugins/ftview/ftview.wmf'}


def only_build_id_differs(path: str) -> bool:
    built = (ROOT / path).read_bytes()
    ref = subprocess.run(['git', 'show', f'HEAD:{path}'], cwd=ROOT,
                         stdout=subprocess.PIPE).stdout
    if len(built) != len(ref):
        return False
    diff = [i for i in range(len(ref)) if ref[i] != built[i]]
    if not diff or diff[-1] - diff[0] > 3:
        return not diff
    k = diff[0]
    tag = ref.rfind(b'Build ', 0, k + 1)
    return tag >= 0 and tag + 6 <= diff[0] and diff[-1] < tag + 10


def stage_check():
    """The build reproduces the release: the tree equals git."""
    r = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=all', '--', *CHECK_PATHS],
                       cwd=ROOT, stdout=subprocess.PIPE, text=True)
    bad = []
    for line in r.stdout.splitlines():
        status, path = line[:2], line[3:]
        if status.strip() == 'M' and path in FTVIEW_FILES and only_build_id_differs(path):
            print(f'{path}: only the FTVIEW build id differs (known, see wcbuild.py)')
            continue
        bad.append(line)
    if bad:
        fail('the build differs from git:\n' + '\n'.join(bad))
    print('The build reproduces the release: exe/ and the shipped plugins equal git.')


# The machine tests of build.ps1, grouped by what they need: (directory,
# command). 'core' runs after boot.$C, 'runtime' after exe/ is complete.
TESTS_PLUGINS = [
    ('.', ['tests/core32_unreal/test_txtedit_safety.py']),
    ('.', ['tests/core32_unreal/test_txtedit_editing.py']),
    ('.', ['tests/core32_unreal/test_txtedit_features.py']),
    ('.', ['tests/core32_unreal/test_txtedit_navigation.py']),
    ('.', ['tests/core32_unreal/test_txthex_viewer.py']),
    ('source/plugins/txthex_viewer_VDAC2', ['tests/test_viewer.py', 'CoreTests']),
    ('.', ['source/plugins/video_pl/tests/test_video_pl.py']),
    ('.', ['source/plugins/video_pl/tests/test_video_pl_ft.py']),
    ('.', ['tests/core32_unreal/test_setup_plugin.py']),
    ('source/plugins/format/tests', ['-m', 'unittest', 'test_layout', 'test_sectors']),
    ('source/plugins/find', ['-m', 'unittest', 'tests.test_find', 'tests.test_install']),
    ('source/plugins/menu', ['-m', 'unittest', 'tests.test_menu', 'tests.test_install']),
]
TESTS_FTVIEW = [
    ('.', ['source/plugins/ftview/tests/test_ftview.py', '--out', 'Build/ftview']),
    ('.', ['source/plugins/ftview/tests/test_gs.py', '--out', 'Build/ftview']),
]
TESTS_CORE = [f'tests/core32_unreal/test_{n}.py' for n in (
    'fat_allocator_hint', 'file_time', 'key_release', 'rename', 'volume_limit',
    'wcfx_copy_bounds', 'copy_window', 'lfn_namespace', 'plugin_panel_refresh', 'plugin_goto',
    'wcini_version', 'boot_resources', 'filex_overlay', 'media_guard', 'sdzc_guard', 'spi_idle',
    'filex_abi', 'core32_regressions', 'allocator_wrap', 'io_failures', 'crash_paths',
    'filex_move', 'dir_reuse', 'filex_truncate', 'filex_chain', 'dates_api', 'filex_time',
    'fat_stream_cache', 'overwrite_path', 'core_driver_fixes', 'sfn_alias',
    'panel_top_clamp', 'resident_call')]
TESTS_RUNTIME = [f'tests/core32_unreal/test_{n}.py' for n in (
    'plugin_manager', 'wmf_dynamic', 'full_plugin_table')]


def run_tests(tests):
    failed = []
    for cwd, args in tests:
        name = ' '.join(args)
        r = subprocess.run([PYTHON, '-B', *args], cwd=ROOT / cwd,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        ok = r.returncode == 0
        print(f'{"ok  " if ok else "FAIL"} {name}', flush=True)
        if not ok:
            sys.stdout.write(r.stdout.decode(errors='replace')[-3000:])
            failed.append(name)
    if failed:
        fail(f'{len(failed)} test run(s) failed: {", ".join(failed)}')


def stage_test():
    run_tests(TESTS_PLUGINS)
    run_tests([('.', [t]) for t in TESTS_CORE])
    run_tests([('.', [t]) for t in TESTS_RUNTIME])
    # UNZIP: its inflate harness and its own unittest discovery.
    uz = PLUGINS / 'unzip.wmf'
    sjasm('tests/inflate_harness.asm', sym='build/inflate_test.sym', lst='build/inflate_test.lst',
          cwd=uz, what='inflate harness')
    run_tests([('source/plugins/unzip.wmf', ['-m', 'unittest', 'discover', '-s', 'tests',
                                             '-p', 'test_*.py'])])
    # FDI2FDD: seven or eight minutes and disk images that are not in git.
    images = ['IS_BASE.FDI', 'ISDOS.ZIP', 'voron1/voron1.fdi', 'voron1/voron2.fdi']
    missing = [i for i in images if not (PLUGINS / 'FDI2FDD' / i).is_file()]
    if os.environ.get('WC_SKIP_FDI2FDD_TESTS') == '1':
        print('skip FDI2FDD machine tests (WC_SKIP_FDI2FDD_TESTS=1)')
    elif missing:
        print(f'skip FDI2FDD machine tests: disk images not in the repository ({", ".join(missing)})')
    else:
        run_tests([('.', ['source/plugins/FDI2FDD/tests/run.py'])])


def stage_test_ftview():
    run_tests(TESTS_FTVIEW)


STAGES = {
    'textcheck': stage_textcheck,
    'drivers': stage_drivers,
    'resources': stage_resources,
    'core': stage_core,
    'extension': stage_extension,
    'filex': stage_filex,
    'boot': stage_boot,
    'plugins': stage_plugins,
    'ftview': stage_ftview,
    'exe': stage_exe,
    'audit': stage_audit,
    'check': stage_check,
    'test': stage_test,
    'test-ftview': stage_test_ftview,
}


def main(argv):
    if len(argv) < 2 or argv[1] not in STAGES:
        print('usage: wcbuild.py <' + '|'.join(STAGES) + '>', file=sys.stderr)
        return 2
    try:
        STAGES[argv[1]]()
    except BuildError as e:
        print(f'wcbuild {argv[1]}: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
