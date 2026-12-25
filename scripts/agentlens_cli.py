"""Run a checkout by absolute path without changing the caller's working directory."""

import runpy
import sys
from pathlib import Path


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    runpy.run_module("agentlens", run_name="__main__")
