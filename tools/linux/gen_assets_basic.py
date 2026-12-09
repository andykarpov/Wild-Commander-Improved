#!/usr/bin/env python3
"""Run txthex_viewer_VDAC2/tools/gen_assets.py with Pillow's BASIC layout.

The Windows wheel of Pillow has no raqm, so the font of TXTVIEW2.WMF was
rendered with the basic layout. The Linux wheel ships raqm and shapes the
combining sequences differently (700 glyphs, the zlib stream 110390 bytes
instead of 115696, one page fewer). Forcing BASIC gives the font of the
release byte for byte. Run from the plugin directory, like gen_assets.py.
"""
import runpy
import sys
from pathlib import Path

from PIL import ImageFont

_truetype = ImageFont.truetype


def _basic(*args, **kwargs):
    kwargs.setdefault('layout_engine', ImageFont.Layout.BASIC)
    return _truetype(*args, **kwargs)


ImageFont.truetype = _basic
script = Path.cwd() / 'tools' / 'gen_assets.py'
sys.argv = [str(script)]
runpy.run_path(str(script), run_name='__main__')
