"""Vendored engine code from swapagrawal14/video-director-skill (MIT, (c) 2026 Swapnil Agrawal).

motion2d/motion.py, doodle.py, handdrawn.py and cartoon.py are copied unchanged so Rigpop Director can
render motion-doodle, hand-drawn and cartoon-style-pack scenes without cloning the full repo.
They import each other as top-level modules, so their folder is put on sys.path here.
"""
import os
import sys

MOTION2D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "motion2d")
if MOTION2D not in sys.path:
    sys.path.insert(0, MOTION2D)

import motion  # noqa: E402,F401
import doodle  # noqa: E402,F401
import handdrawn  # noqa: E402,F401
import cartoon  # noqa: E402,F401
