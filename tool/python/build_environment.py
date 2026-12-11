"""Prepare the Python environment shared by one FLY SDK checkout."""

import os
from pathlib import Path
import subprocess
import sys

from file_lock import file_lock


DEPENDENCIES = ("kconfiglib", "requests")
TOOLS_DIR = Path(__file__).resolve().parent


def configure_cli_output():
    """Escape characters that the current output encoding cannot represent."""
    if hasattr(sys.stdout, "reconfigure") and sys.stdout.errors == "strict":
        sys.stdout.reconfigure(errors="backslashreplace")


def _check_python(python, *, dependencies=False, isolated=True):
    if not python.is_file():
        return False
    script = "import sys\nif sys.version_info < (3, 8): sys.exit(1)\n"
    if dependencies:
        script += f"import {', '.join(DEPENDENCIES)}"
    probe = [str(python), "-B", *(["-I"] if isolated else []), "-c", script]
    try:
        return subprocess.run(probe, cwd=TOOLS_DIR,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def prepare_python(sdk_dir, *, output=None):
    """Return the shared interpreter if the caller needs to switch to it."""
    venv = sdk_dir / ".venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    selected = None if Path(sys.prefix).resolve() == venv.resolve() else python

    if _check_python(python, dependencies=True):
        return selected
    if os.environ.get("FLY_AUTO_SETUP_PY", "1") != "1":
        if selected is not None and _check_python(Path(sys.executable), dependencies=True, isolated=False):
            return None
        packages = " ".join(DEPENDENCIES)
        raise ValueError(
            f"Python dependencies missing: {', '.join(DEPENDENCIES)}. "
            f'Enable automatic setup or install them with "{sys.executable}" -m pip install {packages}.'
        )

    try:
        with file_lock(sdk_dir / ".cache/python-venv.lock"):
            # Another application may have finished provisioning the environment while we waited.
            if _check_python(python, dependencies=True):
                return selected
            if not python.is_file():
                print(f"Creating Python virtual environment at {venv}", file=output, flush=True)
                subprocess.run([sys.executable, "-I", "-m", "venv", str(venv)], stdout=output, check=True)
            elif not _check_python(python):
                raise ValueError(f"The SDK environment at {venv} needs Python 3.8 or later. Move it aside and rerun FLY.")
            elif subprocess.run([str(python), "-I", "-m", "pip", "--version"], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL).returncode != 0:
                subprocess.run([str(python), "-I", "-m", "ensurepip", "--upgrade"], stdout=output, check=True)

            print(f"Installing Python dependencies in {venv}", file=output, flush=True)
            subprocess.run(
                [str(python), "-I", "-m", "pip", "install", "--disable-pip-version-check", *DEPENDENCIES],
                stdout=output, check=True,
            )
            if not _check_python(python, dependencies=True):
                raise ValueError(f"Could not load FLY Python dependencies from {venv}.")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        if selected is None or not _check_python(Path(sys.executable), dependencies=True, isolated=False):
            raise
        print(f"Could not prepare the SDK Python environment. Using {sys.executable}.\n{error}",
              file=sys.stderr, flush=True)
        return None
    return python
