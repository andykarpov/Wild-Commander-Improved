# Linux build of Wild Commander Improved: the steps of build.ps1.
#
#   make            boot.$C, FILEX and the plugins into exe/, the hash audit
#   make test       the machine tests (z80 module) of build.ps1
#   make check      build, then exe/ and the shipped plugin WMFs must equal git
#   make tools      the tools found and their versions
#   make clean      Build/ and the build/ directories of the plugins
#
# Like build.ps1 the build writes the runtime tree into the committed exe/;
# a build that reproduces the release leaves `git status exe` clean.
# The stages are in tools/linux/wcbuild.py; each is a target here.

# sjasmplus 1.21.0 (the version of build.ps1).
SJASMPLUS ?= sjasmplus-1.21
# MHMT of 2009 (pentevo tools/mhmt, the same as the mhmt.exe of build.ps1):
# the 2016 version packs the same streams, but its unpacker also reads a
# stream that the 2009 one refuses, and the extension split of boot.$C
# (tools/split_extension.py checks the unpack) then falls one byte apart.
MHMT ?= mhmt-2009
# Python with z80 1.0b3 (the tests test the 1.0b3 event bits), Pillow,
# fonttools, intelhex. Setup of every tool: tools/linux/README.md.
VENV ?= $(HOME)/.venvs/wci
PYTHON ?= $(VENV)/bin/python
# exe/ of the original WC, the reference of the hash audit: tslabs/zx-evo
# pentevo/soft/WC/exe at 4fc7860 (the base of Improved).
REFERENCE ?= $(HOME)/.local/share/wc-reference/pentevo/soft/WC/exe
# SDCC 4.3.0 for FTVIEW (sdcc, sdasz80, sdldz80).
SDCC_BIN ?= $(HOME)/.local/opt/sdcc-4.3.0/bin

export SJASMPLUS MHMT PYTHON REFERENCE
export PATH := $(SDCC_BIN):$(PATH)

WCBUILD = $(PYTHON) -B tools/linux/wcbuild.py

# The stages share Build/ and run in order.
.NOTPARALLEL:

.PHONY: all build boot textcheck drivers resources core extension filex \
        plugins ftview exe audit test test-ftview check tools clean

all: build audit

build: exe

textcheck:
	$(WCBUILD) textcheck
drivers: textcheck
	$(WCBUILD) drivers
resources: drivers
	$(WCBUILD) resources
core: resources
	$(WCBUILD) core
extension: core
	$(WCBUILD) extension
filex: extension
	$(WCBUILD) filex
boot: filex
	$(WCBUILD) boot
plugins: boot
	$(WCBUILD) plugins
ftview: boot
	$(WCBUILD) ftview
exe: boot plugins ftview
	$(WCBUILD) exe

audit:
	$(WCBUILD) audit

test:
	$(WCBUILD) test
	$(WCBUILD) test-ftview

test-ftview:
	$(WCBUILD) test-ftview

# Reproducibility: everything build.ps1 writes into the tree must equal git
# (FTVIEW: its build id may differ, see tools/linux/wcbuild.py).
check: all
	$(WCBUILD) check

tools:
	@command -v $(SJASMPLUS) >/dev/null && $(SJASMPLUS) --version | head -1
	@command -v $(MHMT) >/dev/null && { $(MHMT) 2>&1 | head -1; }
	@$(PYTHON) -c 'import sys, z80, PIL, fontTools, intelhex; print("python", sys.version.split()[0], "z80 PIL fontTools intelhex ok")'
	@command -v sdcc >/dev/null && sdcc --version | head -1
	@test -d '$(REFERENCE)' && echo 'reference $(REFERENCE)'

clean:
	rm -rf Build
	rm -rf source/plugins/FDI2FDD/build source/plugins/format/build \
	       source/plugins/find/build source/plugins/menu/build \
	       source/plugins/file_cr/build source/plugins/unzip.wmf/build \
	       source/plugins/txthex_viewer_VDAC2/build
