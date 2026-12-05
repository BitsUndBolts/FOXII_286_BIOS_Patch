#!/usr/bin/env python3
"""Round 6b tests: the tools of BUBios/286 0.7 and the POST screen changes.

    python3 py/tools_test.py              all parts (about 15 minutes)
    python3 py/tools_test.py umb boot     some parts
    FOXII_ROM=binary/X.BIN python3 py/tools_test.py

Parts:
  umb      HT12UMB.SYS in the slot F000:6000-67FF (the file, zeros, the tag,
           its check word) and the Tools page that shows the DEBUG recipe
  bar      the memory bar with the EMS size raised (17h/18h 2048, 30h/31h
           3072): full when AMI's count ends (6a stopped at 72%), and the
           Base / XMS / EMS line, from CMOS while counting and at the end
  screen   the end-of-POST screen against 6a: only the title, the BIOS row
           and the new memory row differ
  info     Disk info C: (IDENTIFY), D: (none), Enter = auto-detect as type 47
  part     Partition check: a table that fits, one made with 64 heads, a BPB
           with 16 heads, an extended chain; the POST warning line
  speed    Disk speed: three KB/s readings and an access time
  mem      Memory test: base, extended, EMS pages (HT12 window, emulated);
           a stuck bit in an EMS page is found with its address and bit
  stack    every tool in one setup visit, ESC back each time, then Exit
           without saving: POST must still reach INT 19h (setup's stack
           wraps to 0:FFxx-102FF; the tools must leave it alone)
  bootkey  A / C during POST: the memory test, the DEL window, after 7Fh
  v074     0.7.4: Swap Floppy Drives: Off as before; On, a DOS-style boot
           sector (drive byte 00h at 7C24) boots from the B: connector and
           reads both drives with swapped numbers (AH=08h's DL, an error from
           the empty drive); A:+B:; no hard disk (INT 13h taken instead of
           40h); C: then A:; the boot-path stack; the POST screen's markers
  fpu      0.7.6 (from branch v074-fpu-line): Standard page, row 19 with a 287
           fitted (2048 and 14336 KB extended): fits in 80 columns, nothing
           wraps into row 20
  v077     0.7.7: setup shows the floppy types from CMOS 10h, not AMI's override
           from POST's drive check (a connected drive set to Not Installed was
           shown and saved as 1.2 MB); also checked on 0.7.6, where it fails
  v074s    0.7.4 in setup: the Advanced field, the markers on the Standard and
           Summary pages, saved in 3Eh bit 3
  v073     0.7.3: the memory test's key line (and A/C, DEL shown at once),
           "Auto" with Auto-Detect On, a wrong type 47 rewritten; with it Off,
           AMI's "C: drive error": F1 boots, DEL enters setup, a DEL from
           POST enters it without the wait; a cleared CMOS: F1 / DEL -> setup
"""
import hashlib, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from post_emu import Post, make_cmos, fix_cmos
os.environ.setdefault('FOXII_ROM', os.path.join(os.path.dirname(HERE), 'binary', 'FOXII_STEP6B.BIN'))
from unicorn import UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_SP, UC_X86_REG_SS
import setup_test as T

ROOT = os.path.dirname(HERE)
ROM  = os.environ.get('FOXII_ROM') or os.path.join(ROOT, 'binary', 'FOXII_STEP6B.BIN')
REF  = os.path.join(ROOT, 'binary', 'FOXII_STEP6A.BIN')
UMB  = os.path.join(ROOT, 'extra', 'HT12UMB.SYS')
TAB, DOWN, ENTER, ESC, KEY_Y = 0x0F, 0x50, 0x1C, 0x01, 0x15
TOOLS = ['infoc', 'infod', 'partc', 'partd', 'speedc', 'speedd', 'mem', 'umb']

fails = []
def check(ok, what):
    print('  %s  %s' % ('ok  ' if ok else 'FAIL', what))
    if not ok: fails.append(what)
    return ok
def rows(p): return [l.rstrip() for l in p.text().split('\n')] + [''] * 25   # (not splitlines: 1Dh)
def norm(s): return ' '.join(s.split())
def norm_sp(s): return ' '.join(w for w in s.split(' ') if w)   # keeps 1Ch-1Fh (split() eats them)

# ---------------------------------------------------------------- disks
def chs(lba, H, S):
    c = min(lba // (H * S), 1023); r = lba % (H * S)
    return bytes([r // S, (r % S + 1) | ((c >> 8) << 6), c & 0xFF])
def entry(boot, typ, start, size, H, S, rel=None):
    return (bytes([boot]) + chs(start, H, S) + bytes([typ]) + chs(start + size - 1, H, S)
            + struct.pack('<II', start if rel is None else rel, size))
def bootsec(H, S, hidden):
    b = bytearray(512); b[0:3] = b'\xeb\x3c\x90'; b[3:11] = b'MSDOS5.0'
    struct.pack_into('<HBHBHHBHHHII', b, 11, 512, 32, 1, 2, 512, 0, 0xF8, 250, S, H, hidden, 0)
    b[510:] = b'\x55\xaa'; return bytes(b)
def disk(H, S, logical=True, bpbH=None):
    """a FAT16 primary, and an extended partition with two logical drives,
    all on cylinder boundaries of H heads / S sectors"""
    cyl = H * S; secs = {}; mbr = bytearray(512)
    mbr[0x1BE:0x1CE] = entry(0x80, 0x06, S, 400 * cyl - S, H, S)
    secs[S] = bootsec(bpbH or H, S, S)
    if logical:
        es = 400 * cyl
        mbr[0x1CE:0x1DE] = entry(0, 0x05, es, 500 * cyl, H, S)
        e1 = bytearray(512)
        e1[0x1BE:0x1CE] = entry(0, 0x06, es + S, 200 * cyl - S, H, S, rel=S)
        e1[0x1CE:0x1DE] = entry(0, 0x05, es + 200 * cyl, 300 * cyl, H, S, rel=200 * cyl)
        e1[510:] = b'\x55\xaa'; secs[es] = bytes(e1); secs[es + S] = bootsec(bpbH or H, S, S)
        e2 = bytearray(512)
        e2[0x1BE:0x1CE] = entry(0, 0x06, es + 200 * cyl + S, 300 * cyl - S, H, S, rel=S)
        e2[510:] = b'\x55\xaa'; secs[es + 200 * cyl] = bytes(e2)
        secs[es + 200 * cyl + S] = bootsec(bpbH or H, S, S)
    mbr[510:] = b'\x55\xaa'; secs[0] = bytes(mbr)
    return secs
def bootcode(msg):
    code = bytes.fromhex('31c08ed8be217cb40eac08c07404cd10ebf7f4ebfd')
    b = bytearray(512); b[:len(code)] = code; b[0x21:0x21 + len(msg) + 1] = msg + b'\0'
    b[510:] = b'\x55\xaa'; return bytes(b)
def ems_cmos(ext=2048, ems=16, prev=None):
    c = make_cmos(ext_kb=ext, extra={0x35: 48, 0x36: ems})
    if prev: c[0x30:0x32] = struct.pack('<H', prev)
    fix_cmos(c); return bytes(c)

def tool(img, name, ms=600, secs=None, stuck=None, **kw):
    """setup, Tools page, Enter on a tool; returns the Post"""
    p = T.enter(img, **kw)
    if secs: p.ides[0].sectors.update(secs)
    if stuck: p.ems_stuck = stuck
    T.press(p, [TAB] * 4); T.press(p, [DOWN] * TOOLS.index(name)); T.press(p, [ENTER], ms)
    return p

# ---------------------------------------------------------------- parts
def umb_case(img, ref):
    print('HT12UMB.SYS in the ROM')
    drv = open(UMB, 'rb').read()
    check(hashlib.md5(drv).hexdigest() == 'ce87362d4f0b50ff6a3ba7fbaad9ddb4' and len(drv) == 1813,
          'extra/HT12UMB.SYS is HT12UMB 1.0 (1813 bytes)')
    check(img[0x6000:0x6000 + len(drv)] == drv, 'the driver at F000:6000')
    check(not any(img[0x6000 + len(drv):0x6800]), 'zeros after it up to 67FF')
    check(img[0x5FF0:0x5FF6] == b'BUBUMB' and img[0x5FF6:0x5FFA] == b'1.0\0'
          and struct.unpack_from('<H', img, 0x5FFA)[0] == len(drv), 'the tag at 5FF0: BUBUMB, 1.0, length')
    s = (sum(struct.unpack_from('<1024H', img, 0x6000)) + struct.unpack_from('<H', img, 0x5FFC)[0]) & 0xFFFF
    check(s == 0, 'the tag\'s check word balances the slot')
    p = tool(img, 'umb', 300)
    r = rows(p)
    check(norm(r[3]) == 'HT12UMB.SYS in this BIOS', 'page title')
    check(norm(r[5]) == 'Driver HT12UMB 1.0, 1813 bytes at F000:6000, checksum OK', r[5].strip())
    rec = [norm(x) for x in r[8:15]]
    check(rec == ['C:\\>DEBUG', '-N C:\\DOS\\HT12UMB.SYS', '-M F000:6000 L800 100', '-R CX', ':800', '-W', '-Q'],
          'the DEBUG recipe: %s' % ' | '.join(rec))
    check(norm(r[7]) == 'To write it to a file, type in DOS:' and r[15].strip() == ''
          and norm(r[16]).startswith('Then in CONFIG.SYS'), 'no DOS versions; an empty row before CONFIG.SYS')
    check(norm(r[17]) == 'DEVICE=C:\\DOS\\HT12UMB.SYS' and norm(r[18]) == 'DOS=HIGH,UMB', 'CONFIG.SYS lines')
    check(norm(r[24]) == 'ESC:Back', 'key row: ESC:Back')
    T.press(p, [ESC], 300)
    check(norm(rows(p)[15]) == 'Get HT12UMB.SYS (UMB driver in this BIOS)', 'ESC: back on the Tools page')
    # a damaged slot is reported
    bad = bytearray(img); bad[0x6100] ^= 1; bad[0x6FFE] ^= 1    # (the module XOR 0000-6FFF still 0)
    p = tool(bytes(bad), 'umb', 300)
    check('checksum WRONG' in rows(p)[5], 'a changed byte in the slot: %s' % rows(p)[5].strip()[-16:])

def bar_case(img, ref):
    print('the memory bar after raising the EMS size; the Base / XMS / EMS line')
    def at_end_of_count(rom, cmos, ext):
        p = Post(rom, cmos=cmos, ext_kb=ext)
        p.run(max_ms=30000, until=lambda q: any(c == 0x50 for c, *_ in q.p80))
        u, t = struct.unpack('<HH', p.mu.mem_read(0x4F2, 4))
        return p, u, t
    p, u, t = at_end_of_count(ref, ems_cmos(prev=3072), 2048)
    check(u < t, '6a (the bug, for reference): %d of %d blocks when the count ends' % (u, t))
    p, u, t = at_end_of_count(img, ems_cmos(prev=3072), 2048)
    check(u == t == 42, 'EMS raised: the bar full when the count ends (%d of %d)' % (u, t))
    check(norm(rows(p)[8]) == 'Base 640 KB XMS 2048 KB EMS 1024 KB', 'while counting: %s' % norm(rows(p)[8]))
    p, u, t = at_end_of_count(img, ems_cmos(ext=3072, ems=0, prev=2048), 3072)
    check(u == t == 58, 'EMS lowered: full (%d of %d)' % (u, t))
    p = Post(img, cmos=ems_cmos(), ext_kb=2048); p.run(max_ms=30000)
    check(norm(rows(p)[7]).endswith('2688 KB') and norm(rows(p)[8]) == 'Base 640 KB XMS 2048 KB EMS 1024 KB',
          'end of POST, 1024K EMS: %s / %s' % (norm(rows(p)[7])[-8:], norm(rows(p)[8])))
    p = Post(img); p.run(max_ms=30000)
    check(norm(rows(p)[8]) == 'Base 640 KB XMS 3072 KB EMS None', 'end of POST, no EMS: %s' % norm(rows(p)[8]))

def screen_case(img, ref):
    print('the end-of-POST screen against 6a')
    a = Post(ref); a.run(max_ms=30000); b = Post(img); b.run(max_ms=30000)
    ra, rb = rows(a), rows(b)
    diff = [i for i in range(25) if ra[i] != rb[i]]
    check(diff == [0, 5, 8, 11], 'rows that differ: %s (title, BIOS, memory line, C:\'s "Auto" (0.7.3))' % diff)
    check(rb[0].startswith(' BUBios/286 %s ' % T.VER) and rb[5].strip().endswith('BUBios/286 ' + T.VER), 'version ' + T.VER)
    check(a.stop == b.stop == 'int19', 'both reach INT 19h')
    check(bytes(b.mu.mem_read(0x4F0, 16)) == bytes(16), '40:F0-FF cleared at INT 19h (no boot key)')

def info_case(img, ref):
    print('Disk info and auto-detect')
    p = tool(img, 'infoc')
    r = [norm(x) for x in rows(p)]
    check(r[3] == 'Hard disk C: (IDE master)', r[3])
    check(r[5] == 'Model SanDisk SDCFJ-1024 CF card', r[5])
    check(r[6] == 'Serial number BU20TEST0001' and r[7] == 'Firmware HDX 4.04', '%s / %s' % (r[6], r[7]))
    check(r[9] == 'Geometry 1986/16/63 default current 1986/16/63', r[9])
    check(r[10] == 'Capacity 2001888 sectors, 977 MB, LBA', r[10])
    check(r[11].startswith('Transfer PIO mode'), r[11])
    check(r[13] == 'Setup Type 47 1986/16/63', r[13])
    check(r[14] == 'BIOS gives DOS 992/32/63 (INT 13h, after ECHS)', r[14])
    check(r[16] == "Setup's geometry is the drive's own.", r[16])
    check(r[24] == 'Enter:Use as type 47 (auto-detect) ESC:Back', r[24])
    # a drive that reports PIO 3/4 (word 53 bit 1, word 64), as the board's
    # SanDisk does: 0.7 lost the drive number there and showed "Not Installed"
    p = T.enter(img); d = p.ides[0]; base = d.identify
    def ident_pio4():
        w = list(struct.unpack('<256H', base()))
        w[47] = 0x8004; w[49] = 0x0B00; w[51] = 0x0200; w[53] |= 2; w[59] = 0x0104; w[64] = 3
        return struct.pack('<256H', *w)
    d.identify = ident_pio4
    T.press(p, [TAB] * 4); T.press(p, [ENTER], 600)
    r = [norm(x) for x in rows(p)]
    check(r[11] == 'Transfer PIO mode 4 multiple sectors: 4 IORDY DMA' and r[13] == 'Setup Type 47 1986/16/63'
          and r[16] == "Setup's geometry is the drive's own.", 'PIO 4 drive: %s / %s / %s' % (r[11], r[13], r[16]))
    p = tool(img, 'infod')
    r = [norm(x) for x in rows(p)]
    check(r[5] == 'No drive answers IDENTIFY DEVICE here (none, or ATAPI).', r[5])
    check(r[13] == 'Setup Not Installed' and r[14] == 'BIOS gives DOS Not set up in this POST', '%s / %s' % (r[13], r[14]))
    cm = make_cmos(drive=2, extra={0x3E: 0x04, 0x3F: 0x04 ^ 0xA5}); fix_cmos(cm)   # Auto-Detect Off: from 0.7.3 On
    p = tool(img, 'infoc', cmos=bytes(cm))                                          # would make it type 47 first
    r = [norm(x) for x in rows(p)]
    check(r[13].startswith('Setup Type 2 ') and r[16].startswith("Setup's geometry is not the drive's own"),
          'type 2 in setup: %s / %s' % (r[13], r[16][:40]))
    T.press(p, [ENTER], 800)
    check(rows(p)[22].strip().startswith('Found: written as type 47'), 'Enter: %s' % rows(p)[22].strip()[:40])
    T.press(p, [ENTER], 800)
    check(norm(rows(p)[13]) == 'Setup Type 47 1986/16/63' and
          norm(rows(p)[16]) == "Setup's geometry is the drive's own.", 'again: %s' % norm(rows(p)[13]))

def part_case(img, ref):
    print('Partition check')
    hdr = 'Partition check C:'
    p = tool(img, 'partc', secs=disk(32, 63))
    r = [norm(x) for x in rows(p)]
    check(r[3] == hdr and r[5] == 'BIOS gives DOS 992/32/63 (INT 13h, after ECHS)', r[5])
    exp = ['1 * 06 FAT16 0/1/1 399/31/63 393 MB 32/63 OK',
           '2 05 Extended 400/0/1 899/31/63 492 MB OK',
           '3 06 FAT16 400/1/1 599/31/63 196 MB 32/63 OK',
           '4 06 FAT16 600/1/1 899/31/63 295 MB 32/63 OK']
    check(r[8:12] == exp, 'made with 32/63: four rows OK')
    check(r[13] == 'The partitions fit the geometry this BIOS gives DOS.', r[13])
    p = tool(img, 'partc', secs=disk(64, 63))
    r = [norm(x) for x in rows(p)]
    check(r[8].endswith('64/63 !') and r[9].endswith('!'), 'made with 64 heads: rows marked: %s' % r[8][-8:])
    check('Made with 64 heads / 63 sectors, the BIOS 32 / 63' in ' '.join(r), 'the verdict names 64 / 63 and 32 / 63')
    p = tool(img, 'partc', secs=disk(32, 63, logical=False, bpbH=16))
    r = [norm(x) for x in rows(p)]
    check(r[8] == '1 * 06 FAT16 0/1/1 399/31/63 393 MB 16/63 !' and r[10].startswith('Made with 16 heads / 63 sectors'),
          'the MBR fits, the BPB says 16 heads: %s' % r[10][:40])
    p = tool(img, 'partc')
    check(norm(rows(p)[7]) == 'No partition table (no 55AA signature in the MBR).', norm(rows(p)[7]))
    p = tool(img, 'partd')
    check(norm(rows(p)[5]) == 'Not set up in this POST', 'D: %s' % norm(rows(p)[5]))
    print('  the POST line')
    for secs, want in ((disk(64, 63), 'C: partitions use 64 heads / 63 sectors, the BIOS 32 / 63 - see Setup, Tools'),
                       (disk(32, 63), ''), ({}, '')):
        p = Post(img); p.ides[0].sectors.update(secs); p.run(max_ms=30000)
        check(norm(rows(p)[14]) == want and p.stop == 'int19', 'row 14: "%s"' % norm(rows(p)[14]))

def speed_case(img, ref):
    print('Disk speed')
    p = tool(img, 'speedc', 12000, secs=disk(32, 63))
    r = [norm(x) for x in rows(p)]
    import re
    ok = all(re.fullmatch(r'Read, %s \d+ KB/s' % w, r[7 + i]) for i, w in enumerate(('start', 'middle', 'end')))
    check(ok, 'reads: %s | %s | %s' % (r[7], r[8], r[9]))
    check(re.fullmatch(r'Access time \d+\.\d ms \(random sector\)', r[11]) is not None, r[11])
    check(r[13] == 'Done.' and r[24] == 'ESC:Back', 'at the end: Done. and ESC:Back')
    p = tool(img, 'speedd', 600)
    check(norm(rows(p)[5]) == 'Not set up in this POST', 'D: %s' % norm(rows(p)[5]))

def mem_case(img, ref):
    print('Memory test')
    p = tool(img, 'mem', 150000)
    r = [norm(x) for x in rows(p)]
    check(r[5:8] == ['Base memory 68 - 640 KB OK', 'Extended 1024 - 4096 KB OK', 'EMS pages None (EMS size 0)'],
          ' | '.join(r[5:8]))
    check(r[8] == '' and r[9] == 'Done.' and r[15].startswith('Patterns'), 'Done. one row below the results')
    p = tool(img, 'mem', 150000, cmos=ems_cmos(), ext_kb=2048, ems_kb=1024)
    r = [norm(x) for x in rows(p)]
    check(r[6] == 'Extended 1024 - 3072 KB OK' and r[7] == 'EMS pages C0-FFh window D000 OK', '%s | %s' % (r[6], r[7]))
    p = tool(img, 'mem', 150000, cmos=ems_cmos(), ext_kb=2048, ems_kb=1024, stuck=(0xC5, 0x1234, 0x04))
    r = [norm(x) for x in rows(p)]
    check(r[7] == 'EMS pages C0-FFh window D000 1 error' and r[13] == 'First error at 315234h wrote AA55h bits 0004',
          '%s | %s' % (r[7], r[13]))
    check(p.ht12[0x19] == 0 and p.ht12[0x20] == 0, 'HT12 EMS registers restored (19h, 20h)')

def stack_case(img, ref):
    print('every tool, then Exit without saving: POST still reaches INT 19h')
    p = T.enter(img); p.ides[0].sectors.update(disk(32, 63))
    T.press(p, [TAB] * 4)
    for i, name in enumerate(TOOLS):
        T.press(p, [ENTER], 150000 if name == 'mem' else 12000 if name.startswith('speed') else 800)
        if name.startswith('info'):
            pass
        T.press(p, [ESC], 300)
        ok = norm(rows(p)[4]) == 'Hard disk C: info / auto-detect' and p.stop is None
        check(ok, '%s, ESC: the Tools page again' % name)
        if not ok: return
        T.press(p, [DOWN])
    T.press(p, [TAB], 200); T.press(p, [DOWN], 200); T.press(p, [ENTER], 300)
    check('Exit without saving (Y/N)?' in rows(p)[24], 'Exit without saving asks')
    T.press(p, [KEY_Y], 300)
    if p.stop is None: p.run(max_ms=30000)
    check(p.stop == 'int19', 'POST goes on to INT 19h (%s)' % p.stop)
    check(rows(p)[10].strip() == 'Disk C:  CF  SanDisk SDCFJ-1024', 'the POST screen again')

def bootkey_case(img, ref):
    print('the one-time boot key')
    def run(key=None, at=None, order=0, cp=None):
        cm = make_cmos(extra={0x3E: order, 0x3F: order ^ 0xA5}); fix_cmos(cm)
        p = Post(img, cmos=bytes(cm)); p.stop_at_int19 = False
        fl = bytearray(1474560); fl[:512] = bootcode(b'Floppy boot\r\n'); p.floppy = bytes(fl)
        p.ides[0].sectors[0] = bootcode(b'C: boot\r\n')
        if cp is not None:
            p.run(max_ms=40000, until=lambda q: q.p80 and q.p80[-1][0] == cp); p.type_key(key)
        elif key: p.type_key(key, at_ms=at)
        p.run(max_ms=40000)
        r = rows(p)
        st = next((x.split('│')[0].strip() for x in r if 'Booting' in x), '?')
        return st, ('Floppy boot' if any('Floppy boot' in x for x in r) else 'C: boot' if any('C: boot' in x for x in r) else '?'), \
               p.mu.mem_read(0x4FF, 1)[0], [x for x in r if 'DEL: Setup' in x]
    for args, st, boot, what in (
            (dict(), 'Booting: A: then C:', 'Floppy boot', 'no key, A: then C:'),
            (dict(order=1), 'Booting: C: then A:', 'C: boot', 'no key, C: then A:'),
            (dict(key=0x2E, at=2500), 'Booting: C: (this time)', 'C: boot', 'C during the memory test'),
            (dict(key=0x2E, cp=0x74), 'Booting: C: (this time)', 'C: boot', 'C in the DEL window'),
            (dict(key=0x1E, cp=0x74, order=1), 'Booting: A: (this time)', 'Floppy boot', 'A with C: then A:'),
            (dict(key=0x1E, at=9800, order=2), 'Booting: C: only', 'Floppy boot', 'A after 7Fh, C: only (INT 19h takes it)'),
            (dict(key=0x2E, at=9800), 'Booting: A: then C:', 'C: boot', 'C after 7Fh')):
        s, b, ff, _ = run(**args)
        check(s == st and b == boot and ff == 0, '%s: "%s", %s, 40:FF = %02X' % (what, s, b, ff))
    p = Post(img); p.run(max_ms=40000, until=lambda q: q.p80 and q.p80[-1][0] == 0x75)
    check('DEL: Setup   A/C: boot from A:/C:' in rows(p)[24], 'the DEL window says: %s' % rows(p)[24].strip()[:36])

def v073_case(img, ref):
    print('0.7.3: the memory test\'s key line, "Auto", DEL at the F1 prompt')
    F1, DEL = 0x3B, 0x53
    OFF = {0x3E: 0x04, 0x3F: 0x04 ^ 0xA5}
    p = Post(img); p.run(max_ms=10000, until=lambda q: q.p80 and q.p80[-1][0] == 0x3C)
    check(rows(p)[24].split('\u2502')[0].strip() == 'ESC: Skip   DEL: Setup   A/C: Boot',
          'memory test status: %s' % rows(p)[24].split('\u2502')[0].strip())
    p = Post(img); p.type_key(0x2E, at_ms=1000); p.run(max_ms=1500)
    check(p.p80[-1][0] == 0x3C and rows(p)[24].strip().startswith('Booting: C: (this time)'),
          'C during the memory count: "Booting: C: (this time)" at once (cp %02X)' % p.p80[-1][0])
    p = Post(img); p.type_key(DEL, at_ms=1000); p.run(max_ms=1500)
    check(rows(p)[24].strip().startswith('Entering Setup'), 'DEL during the memory count: "Entering Setup ..."')
    p = Post(img); p.run(max_ms=30000)
    r11 = norm(rows(p)[11])
    check(r11.startswith('Auto 1986/16/63 ') and r11.endswith(' DOS 992/32/63 977 MB'),
          'Auto-Detect On, C: entered as type 47: "%s"' % r11)
    cm = make_cmos(extra=OFF); fix_cmos(cm)
    p = Post(img, cmos=bytes(cm)); p.run(max_ms=30000)
    check(norm(rows(p)[11]).startswith('Type 47 1986/16/63'), 'Auto-Detect Off: "%s"' % norm(rows(p)[11])[:20])
    # auto-detect On rewrites a wrong entry; Off keeps it and AMI reports "C: drive error" (F1 only)
    cm = make_cmos(drive=(4000, 16, 63)); fix_cmos(cm)
    p = Post(img, cmos=bytes(cm)); p.run(max_ms=30000)
    c = p.cmos
    check(p.stop == 'int19' and c[0x19] == 47 and struct.unpack_from('<H', c, 0x1B)[0] == 1986 and c[0x1D] == 16 and c[0x23] == 63
          and sum(c[0x10:0x2E]) == (c[0x2E] << 8 | c[0x2F]),
          'On, C: type 47 4000/16/63 on the 1986/16/63 card: CMOS rewritten, checksum, boots without an error')
    cm = make_cmos(drive=(4000, 16, 63), extra=OFF); fix_cmos(cm)
    def err():
        q = Post(img, cmos=bytes(cm)); q.run(max_ms=12000); return q
    def where(q):
        r = rows(q)
        return 'setup' if r[1].split() and r[1].split()[0] == 'Summary' else q.stop or 'waiting'
    p = err(); r = rows(p)
    msgs = [x.strip() for x in r[18:24] if x.strip()]
    check(msgs == ['C: drive error', 'Press <F1> to RESUME, <DEL> to run SETUP'], 'Off, the same entry: %s' % ' / '.join(msgs))
    check(r[24].split('\u2502')[0].strip() == 'F1: Continue   DEL: Setup', 'status: %s' % r[24].split('\u2502')[0].strip())
    check(p.p80[-1][0] == 0x85 and p.stop is None, 'POST waits at checkpoint 85h')
    regs = {}
    from unicorn import UC_HOOK_CODE
    from unicorn.x86_const import UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI, \
        UC_X86_REG_BP, UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SP
    RR = (UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP,
          UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SP)
    q = Post(img, cmos=bytes(cm))
    q.mu.hook_add(UC_HOOK_CODE, lambda uc, a, z, d: regs.__setitem__('in', [uc.reg_read(x) for x in RR]),
                  begin=0xF9754, end=0xF9754)
    q.mu.hook_add(UC_HOOK_CODE, lambda uc, a, z, d: regs.__setitem__('out', [uc.reg_read(x) for x in RR]),
                  begin=0xF975D, end=0xF975D)
    q.run(max_ms=12000); q.type_key(F1); q.run(max_ms=8000)
    check(q.stop == 'int19', 'F1: POST goes on to INT 19h, as AMI (%s)' % q.stop)
    check(regs.get('in') == regs.get('out'), 'bu_f1wait keeps every register but AX')
    p = err(); p.type_key(ENTER); p.run(max_ms=2000)
    check(where(p) == 'waiting', 'Enter: still waiting')
    p.type_key(DEL); p.run(max_ms=4000)
    check(where(p) == 'setup', 'DEL: setup, without F1 (%s)' % where(p))
    p = Post(img, cmos=bytes(cm))
    for t in range(1000, 4000, 400): p.type_key(DEL, at_ms=t)
    p.run(max_ms=14000)
    check(where(p) == 'setup', 'DEL during POST, then the error: setup at once, no F1 (%s)' % where(p))
    # AMI's own "RUN SETUP UTILITY" errors: F1 still enters setup
    p = Post(img, cmos=bytes(128)); p.run(max_ms=15000)
    msgs = [x.strip() for x in rows(p)[18:24] if x.strip()]
    check(msgs[-2:] == ['RUN SETUP UTILITY', 'Press <F1> to RESUME, <DEL> to run SETUP'], 'cleared CMOS: %s' % ' / '.join(msgs))
    p.type_key(F1); p.run(max_ms=4000)
    check(where(p) == 'setup', 'cleared CMOS, F1: setup, as AMI')
    p = Post(img, cmos=bytes(128)); p.run(max_ms=15000); p.type_key(DEL); p.run(max_ms=4000)
    check(where(p) == 'setup', 'cleared CMOS, DEL: setup')

# py/fswap_bs.asm: a DOS 5/6-style boot sector (drive byte at 7C24 = 00h, used for every read)
FSWAP_BS = bytes.fromhex(
    'eb3c900000000000000000000000000000000000000000000000000000000000000000000000000000000000000000'
    '000000000000000000000000000000fa31c08ed88ec08ed0bc007cfb88160005bea07de87100bef47ce86b00a00005'
    'e873008a16247ce82c008a16247c80f201e82200befe7ce84e00b4088a16247ccd135288d8e84e0058e84a00be04'
    '7de83600faf4ebfebef97ce82c0088d0e83500c606000600b80102b9020030f6bb0006cd139c88e0e81d009db02d72'
    '05be0006eb05b40ecd10c3ac08c07408b40e31dbcd10ebf3c350c0e804e80a0058240fe80400b020eb0804303c3976'
    '020407b40e31dbcd10c320444c3d002072642000203038682000656e64')

def fswap_disk(tag):
    """a 1.44 MB image: the boot sector named "Disk <tag>", sector 2 = "SEC2-<tag>" """
    b = bytearray(1474560); b[:len(FSWAP_BS)] = FSWAP_BS
    name = b'Disk ' + tag.encode(); b[0x1A0:0x1A0 + len(name) + 1] = name + b'\0'; b[510:512] = b'\x55\xaa'
    s2 = b'SEC2-' + tag.encode(); b[512:512 + len(s2) + 1] = s2 + b'\0'
    return bytes(b)

def v074_case(img, ref):
    print('0.7.4: Swap Floppy Drives')
    SW = 0x08
    def cmos(floppies, bub=0, drive=(1986, 16, 63)):
        c = make_cmos(drive=drive, floppies=floppies, extra={0x3E: bub, 0x3F: bub ^ 0xA5}); fix_cmos(c)
        return bytes(c)
    L = {}
    for line in open(os.path.join(ROOT, 'asm', 'step6b.map')):
        f = line.split()
        if len(f) == 3 and f[2] in ('fs_int', 'boot_seq'): L[f[2]] = int(f[0], 16)
    def boot(cm, a=None, b=None, cdisk=True):
        p = Post(img, cmos=cm); p.stop_at_int19 = False
        p.floppy, p.floppy_b = a, b
        if cdisk: p.ides[0].sectors[0] = bootcode(b'C: boot\r\n')
        st = {}
        def paint(uc, ad, sz, ud):           # INT 19h: paint the free POST stack (0300h up to SP)
            sp = uc.reg_read(UC_X86_REG_SP); ss = uc.reg_read(UC_X86_REG_SS)
            if ss == 0x30 and 'sp' not in st:
                st['sp'] = sp; uc.mem_write(0x300, b'\xa5' * sp)
        p.mu.hook_add(UC_HOOK_CODE, paint, begin=0xF8F80, end=0xF8F80)
        p.run(max_ms=40000)
        r = rows(p)
        t = next((norm(x) for x in r if 'Disk ' in x and ' DL=' in x), None) or \
            ('C: boot' if any('C: boot' in x for x in r) else '?')
        low = bytes(p.mu.mem_read(0x300, 0x100))
        depth = 0x100 - next((i for i in range(0x100) if low[i] != 0xA5), 0x100) if 'sp' in st else None
        v = lambda n: struct.unpack('<HH', bytes(p.mu.mem_read(n * 4, 4)))
        eq = p.mu.mem_read(0x410, 1)[0]
        p.nfd = ((eq >> 6) + 1) if eq & 1 else 0            # the drives POST counted (40:10)
        return p, t, v(0x40), v(0x13), sorted(set(u for u, *_ in getattr(p, 'fd_log', []))), depth, r
    EC59, FS = (0xEC59, 0xF000), (L['fs_int'], 0xF000)
    MK = '\x1d'
    # 1. Off: as 0.7.3
    p, t, v40, v13, units, depth, r = boot(cmos(0x04), b=fswap_disk('B'))
    check(t == 'C: boot' and v40 == EC59, 'Off, A: Not Installed, a boot disk on B:: C: boots, INT 40h = F000:EC59 (%s)' % t)
    check(MK not in r[9] and norm_sp(r[9]) == 'Floppy A: None Floppy B: 1.44 MB, 3½"', 'Off, POST row 9: %s' % norm_sp(r[9]))
    # 2. On, the board's case: only the B: connector
    p, t, v40, v13, units, depth, r = boot(cmos(0x04, SW), b=fswap_disk('B'))
    # (the emulated controller answers an empty drive with "no address mark", 02h; a real one times out, 80h)
    check(t == 'Disk B DL=00 rd 00 00 SEC2-B rd 01 02 - 08h 04 %02X end' % p.nfd,
          'On: the B: connector\'s disk boots as drive 00h; 00h reads it, 01h (the empty A: connector) fails; '
          'AH=08h: type 04 (1.44 MB), DL = %d drives as POST counted: "%s"' % (p.nfd, t))
    check(v40 == FS and v13 == (0xA15F, 0xF000), 'INT 40h = F000:%04X (fs_int), INT 13h still the hard disk code' % v40[0])
    check(units == [1], 'the controller read only the B: connector (units %s)' % units)
    check(depth is not None and depth <= 160 - 64, 'boot-path stack %s bytes (0.7.3: 82; budget 160)' % depth)
    check(norm_sp(r[9]) == 'Floppy A%sB: None Floppy B%sA: 1.44 MB, 3½"' % (MK, MK), 'On, POST row 9: %r' % norm_sp(r[9]))
    # 3. On, both connectors
    p, t, v40, v13, units, depth, r = boot(cmos(0x44, SW), a=fswap_disk('A'), b=fswap_disk('B'))
    check(t == 'Disk B DL=00 rd 00 00 SEC2-B rd 01 00 SEC2-A 08h 04 02 end', 'On, A:+B:: B: boots, 01h reads the A: connector: "%s"' % t)
    p, t, v40, v13, units, depth, r = boot(cmos(0x44), a=fswap_disk('A'), b=fswap_disk('B'))
    check(t == 'Disk A DL=00 rd 00 00 SEC2-A rd 01 00 SEC2-B 08h 04 02 end' and v40 == EC59, 'Off, A:+B:: as connected: "%s"' % t)
    # 4. On, no hard disk (and Auto-Detect Off, which would set up the emulated drive): A857 never
    #    ran, INT 13h is AMI's floppy entry itself
    p, t, v40, v13, units, depth, r = boot(cmos(0x04, SW | 4, drive=None), b=fswap_disk('B'), cdisk=False)
    check(t.startswith('Disk B DL=00 rd 00 00 SEC2-B') and v13 == FS and v40 != FS,
          'On, no hard disk: INT 13h = fs_int (%04X:%04X), B: boots: "%s"' % (v13[1], v13[0], t))
    # 5. On, C: then A:: C: boots, the swap is in place for DOS all the same
    p, t, v40, v13, units, depth, r = boot(cmos(0x04, SW | 1), b=fswap_disk('B'))
    check(t == 'C: boot' and v40 == FS, 'On, C: then A:: C: boots, INT 40h = fs_int (%s)' % t)
    # 6. INT 19h again (AMI's "press any key" path re-enters 8F80): fs_int is not taken twice
    p, t, v40, v13, units, depth, r = boot(cmos(0x04, SW), cdisk=False)
    check(v40 == FS, 'On, nothing boots: INT 19h again, INT 40h still F000:%04X' % v40[0])

def v074s_case(img, ref):
    print('0.7.4: Swap Floppy Drives in setup')
    MK = '\x1d'
    def cmos(floppies, bub=0):
        c = make_cmos(floppies=floppies, extra={0x3E: bub, 0x3F: bub ^ 0xA5}); fix_cmos(c)
        return bytes(c)
    # (two drives: up to 0.7.6 setup showed a drive set to Not Installed as 1.2 MB when it answered
    # POST's drive check, as every unit does in the emulator - fixed in 0.7.7, part v077)
    p = T.enter(img, cmos=cmos(0x44))
    T.our_goto(p, 'swp')
    check(T.our_value(p, 'swp') == 'Off', 'Advanced: Swap Floppy Drives Off')
    h = norm(T.row(p, 22) + ' ' + T.row(p, 23))
    check(h.startswith("On: the drive on the B: connector is A: (and boots)"), 'help: %s' % h[:60])
    T.press(p, [T.PGDN]); check(T.our_value(p, 'swp') == 'On', 'PgDn: On')
    T.press(p, [TAB] * 4); r = rows(p)
    check(norm_sp(r[4]).endswith('Floppy A%sB: 1.44 MB, 3½"' % MK) and norm_sp(r[5]).endswith('Floppy B%sA: 1.44 MB, 3½"' % MK),
          'Summary: %r / %r' % (norm_sp(r[4])[-26:], norm_sp(r[5])[-26:]))
    T.press(p, [TAB]); r = rows(p)
    check(norm_sp(r[7]) == 'Floppy drive A%sB: 1.44 MB, 3½"' % MK and norm_sp(r[8]) == 'Floppy drive B%sA: 1.44 MB, 3½"' % MK,
          'Standard: %r / %r' % (norm_sp(r[7]), norm_sp(r[8])))
    T.our_set(p, 'fda', '1.2 MB, 5¼"'); r = rows(p)
    check(norm_sp(r[7]) == 'Floppy drive A%sB: 1.2 MB, 5¼"' % MK, 'A: changed, the field redrawn: the label keeps its mark: %r' % norm_sp(r[7]))
    T.our_set(p, 'fda', '1.44 MB, 3½"')
    saved = T.our_save(p)
    check(saved is not None and saved[0x3E] == 0x08 and saved[0x3F] == 0x08 ^ 0xA5 and saved[0x10] == 0x44,
          'saved: CMOS 3Eh = %s, 3Fh check, 10h = %s' % (saved and '%02X' % saved[0x3E], saved and '%02X' % saved[0x10]))
    p = T.enter(img, cmos=cmos(0x44, 0x08 | 0x24))         # On with the other settings: only bit 3 changes
    T.our_set(p, 'swp', 'Off')
    T.press(p, [TAB] * 4); r = rows(p)
    check(MK not in r[4] + r[5] and norm_sp(r[4]).endswith('Floppy A: 1.44 MB, 3½"'), 'Off: Summary without the mark: %r' % norm_sp(r[4])[-24:])
    saved = T.our_save(p)
    check(saved is not None and saved[0x3E] == 0x24 and saved[0x3F] == 0x24 ^ 0xA5, 'Off again: 3Eh = %s' % (saved and '%02X' % saved[0x3E]))

def fpu_case(img, ref):
    print('the Standard page\'s memory / coprocessor line with a 287 fitted (branch v074-fpu-line)')
    for ext in (2048, 14336):          # 14336: five digits (the emulator maps up to 15 MB)
        p = T.enter(img, fpu=True, ext_kb=ext); T.press(p, [TAB])
        r = rows(p)
        check(T.frame(p)[0] == 1, 'Standard page (%d KB)' % ext)
        check(norm(r[19]) == 'Base memory 640 KB Extended memory %d KB Coprocessor 287 present' % ext,
              'row 19: %s' % norm(r[19]))
        check(len(r[19]) <= 78 and r[20] == '', 'fits in the row: ends at column %d, row 20 empty' % (len(r[19]) - 1))
        check(r[19].index('Extended') == 28,
              '"Extended memory" under the value column (28)')
        check(r[19].index('Extended memory %d KB' % ext) + len('Extended memory %d KB' % ext) < r[19].index('Coprocessor'),
              'a gap before "Coprocessor"')
    p = T.enter(img); T.press(p, [TAB])
    check(norm(rows(p)[19]) == 'Base memory 640 KB Extended memory 3072 KB Coprocessor None', 'no 287: %s' % norm(rows(p)[19]))

def v077_case(img, ref):
    print('0.7.7: setup shows the floppy types from CMOS, not from POST\'s step test')
    # The emulator's drive answers POST's step test (B383) on both connectors as an 80-track drive
    # (40:90/91 = 02h), as a connected Gotek or 3.5" drive does on the board. AMI's page code (BE6B)
    # turned that into "1.2 MB" for every drive whose CMOS type is not 720 KB / 1.44 MB.
    FD = {0: 'Not Installed', 1: '360 KB, 5¼"', 2: '1.2 MB, 5¼"', 3: '720 KB, 3½"', 4: '1.44 MB, 3½"'}
    def cmos(floppies, bub=0):
        c = make_cmos(floppies=floppies, extra={0x3E: bub, 0x3F: bub ^ 0xA5}); fix_cmos(c)
        return bytes(c)
    old = open(os.path.join(ROOT, 'binary', 'FOXII_BUBIOS_0_7_6.BIN'), 'rb').read()
    p = T.enter(old, cmos=cmos(0x40)); T.press(p, [TAB])
    check(norm_sp(rows(p)[8]) == 'Floppy drive B: ' + FD[2], '0.7.6 (the bug): B: Not Installed in CMOS shows %r' % norm_sp(rows(p)[8]))
    for fl in (0x40, 0x04, 0x14, 0x41, 0x34, 0x44, 0x00):
        a, b = fl >> 4, fl & 15
        p = T.enter(img, cmos=cmos(fl))
        r = rows(p)
        check(norm_sp(r[4]).endswith('Floppy A: ' + FD[a]) and norm_sp(r[5]).endswith('Floppy B: ' + FD[b]),
              'CMOS 10h = %02X: Summary %r / %r' % (fl, norm_sp(r[4])[-24:], norm_sp(r[5])[-24:]))
        T.press(p, [TAB]); r = rows(p)
        check(norm_sp(r[7]) == 'Floppy drive A: ' + FD[a] and norm_sp(r[8]) == 'Floppy drive B: ' + FD[b],
              'CMOS 10h = %02X: Standard %r / %r' % (fl, norm_sp(r[7]), norm_sp(r[8])))
        saved = T.our_save(p)
        two = 0x40 if (a and b) else 0x00
        check(saved is not None and saved[0x10] == fl and saved[0x14] & 0xC0 == two,
              'CMOS 10h = %02X: saved unchanged: 10h = %s, 14h bits 7-6 = %s' %
              (fl, saved and '%02X' % saved[0x10], saved and '%02X' % (saved[0x14] & 0xC0)))
    # with the swap On the drives are still shown as connected, the mark in the label
    p = T.enter(img, cmos=cmos(0x40, 0x08)); T.press(p, [TAB]); r = rows(p)
    check(norm_sp(r[7]) == 'Floppy drive A\x1dB: ' + FD[4] and norm_sp(r[8]) == 'Floppy drive B\x1dA: ' + FD[0],
          'swap On: %r / %r' % (norm_sp(r[7]), norm_sp(r[8])))
    # a type changed in setup is still what is saved
    p = T.enter(img, cmos=cmos(0x40)); T.press(p, [TAB])
    T.our_set(p, 'fdb', FD[3])
    saved = T.our_save(p)
    check(saved is not None and saved[0x10] == 0x43 and saved[0x14] & 0xC0 == 0x40,
          'B: set to 720 KB: saved 10h = %s, 14h bits 7-6 = %s' % (saved and '%02X' % saved[0x10], saved and '%02X' % (saved[0x14] & 0xC0)))

PARTS = {'umb': umb_case, 'bar': bar_case, 'screen': screen_case, 'info': info_case, 'part': part_case,
         'speed': speed_case, 'mem': mem_case, 'stack': stack_case, 'bootkey': bootkey_case, 'v073': v073_case,
         'v074': v074_case, 'v074s': v074s_case, 'fpu': fpu_case, 'v077': v077_case}

if __name__ == '__main__':
    img, ref = open(ROM, 'rb').read(), open(REF, 'rb').read()
    sel = sys.argv[1:] or list(PARTS)
    print('ROM %s  MD5 %s' % (os.path.basename(ROM), hashlib.md5(img).hexdigest()))
    for k in sel: PARTS[k](img, ref)
    print('\n%d checks failed' % len(fails) if fails else '\nall checks pass')
    for f in fails: print('  FAIL', f)
    sys.exit(1 if fails else 0)
