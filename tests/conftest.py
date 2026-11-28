import os
import sys
import tempfile

_T = tempfile.mkdtemp(prefix="rigpop-test-")
os.environ.setdefault("RIGPOP_CACHE", os.path.join(_T, "cache"))
os.environ.setdefault("RIGPOP_HOME", os.path.join(_T, "home"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
