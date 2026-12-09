# Linux build

`make` in the project root runs the steps of `build.ps1` on Linux
(`tools/linux/wcbuild.py`, one stage per make target). Like `build.ps1` it
writes the runtime tree into the committed `exe/`; `make check` proves that
the build reproduces the release (everything written equals git).

| Target | What |
|---|---|
| `make` | boot.$C, FILEX and the plugins into `exe/`, the hash audit against the original WC |
| `make check` | `make`, then `exe/` and the shipped plugin WMFs must equal git |
| `make test` | the machine tests of `build.ps1` (z80 module), FTView with them |
| `make tools` | the tools found |
| `make clean` | `Build/` and the `build/` directories of the plugins |
| `make boot`, `plugins`, `ftview`, `exe`, `audit` | one stage and the ones before it |

The FDI2FDD tests need disk images that are not in git; without them they
are skipped, as in `build.ps1` (`WC_SKIP_FDI2FDD_TESTS=1` skips them always).

## Tools

The variables of the Makefile, with their defaults:

| Variable | Default | What |
|---|---|---|
| `SJASMPLUS` | `sjasmplus-1.21` | sjasmplus **1.21.0** |
| `MHMT` | `mhmt-2009` | MHMT **of 2009** |
| `PYTHON` | `~/.venvs/wci/bin/python` | Python with **z80 1.0b3**, Pillow, fonttools, intelhex |
| `SDCC_BIN` | `~/.local/opt/sdcc-4.3.0/bin` | SDCC **4.3.0** (FTView) |
| `REFERENCE` | `~/.local/share/wc-reference/pentevo/soft/WC/exe` | `exe/` of the original WC |

The versions matter; each one below was checked against the release:

- **sjasmplus 1.21.0**: `git clone --branch v1.21.0 --recursive
  https://github.com/z00m128/sjasmplus`, `make`, install the binary as
  `sjasmplus-1.21`.
- **MHMT of 2009**: the 32-bit binary `tools/mhmt/mhmt` of the pentevo SVN
  (`svn://svn.nedopc.com/pentevo`), the same program as the `mhmt.exe` of
  `build.ps1` (needs the i386 libc). The 2016 version (github lvd2/mhmt)
  packs the same streams, but its unpacker also reads one stream that the
  2009 unpacker refuses; `tools/split_extension.py` checks the unpack, so the
  split of the CORE32 extension in boot.$C moves by one byte and boot.$C
  differs.
- **z80 1.0b3** (`tests/core32_unreal` test `event & (1 << 1)`; in z80 1.2.0
  the breakpoint event is 1 and every machine test fails). Its `setup.py`
  finds its directory through `inspect.getsource`, which fails under pip on
  Python 3.12: download the sdist, replace line 10 by
  `here = os.path.abspath(os.path.dirname(__file__))`, `pip install` the
  directory. Then `pip install Pillow==12.2.0 fonttools==4.63.0 intelhex`.
- **Pillow**: the Windows wheel has no raqm, the Linux wheel has it and
  shapes 700 glyphs of the TXTVIEW2 font differently;
  `tools/linux/gen_assets_basic.py` runs the font generator with the BASIC
  layout, which gives the font of the release byte for byte.
- **SDCC 4.3.0**: the source tarball of sourceforge, `./configure
  --prefix=$HOME/.local/opt/sdcc-4.3.0` (the z80 port is enough), `make`,
  `make install`.
- **Reference**: `pentevo/soft/WC/exe` of github tslabs/zx-evo at commit
  4fc7860 (2026-01-09; `git archive 4fc7860 pentevo/soft/WC/exe`), the WC
  Improved started from. The later commits of KOSHI change most files.

## Known difference

FTVIEW.WMF carries `Build xxxx`, the first four hex digits of a hash of
`source/plugins/ftview/src`. In the release the string is `dad1`, but the
`src/` of the same commit (46b5be4) gives `e202`: that binary was built from
a working tree that was never committed. The code is the same; `make check`
accepts these four bytes and nothing else.
