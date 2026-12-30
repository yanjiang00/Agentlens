"""Prevent source builds from silently producing a CLI with a broken dashboard."""

from pathlib import Path

from setuptools import setup


static = Path(__file__).parent / "agentlens" / "static"
for pattern in ("index.html", "assets/*.js", "assets/*.css", "assets/*.woff2", "assets/licenses.txt"):
    if not any(path.is_file() and path.stat().st_size for path in static.glob(pattern)):
        raise SystemExit(
            f"Missing dashboard file {pattern}. From a checkout, run "
            "'npm --prefix web ci --ignore-scripts' and 'npm --prefix web run build' before packaging. "
            "For a prebuilt dashboard, install the AgentLens wheel."
        )

setup()
