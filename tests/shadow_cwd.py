"""dev88: a folder a launcher can be started in, whose Python files must not be imported by it."""
import os
import subprocess
import tempfile
from pathlib import Path


def run_in_shadow(cmd, **env):
    """Runs cmd (a list, or a text for sh) with a temporary HOME in a folder with a random.py, a calendar.py and a
    redlite/ package. Returns the process and the names of those that were imported."""
    with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as project, tempfile.TemporaryDirectory() as seen:
        for name in ("random.py", "calendar.py", "redlite/__init__.py"):
            f = Path(project) / name
            f.parent.mkdir(exist_ok=True)
            f.write_text(f"open({str(Path(seen) / name.replace('/', '.'))!r}, 'w').close()\n")
        r = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=project, env={**os.environ, "HOME": home, **env},
                           capture_output=True, text=True, timeout=120)
        return r, sorted(os.listdir(seen))
