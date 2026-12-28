from pathlib import Path
import subprocess
import sys

subprocess.run([sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "build.py"), "--tests"],check=True)
