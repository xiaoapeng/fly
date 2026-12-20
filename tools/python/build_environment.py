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


def _install_dependencies(python, output, guided):
    command = [str(python), "-I", "-m", "pip", "install", "--disable-pip-version-check", *DEPENDENCIES]
    if not guided:
        subprocess.run(command, stdout=output, check=True)
        return
    saw_tls = False
    saw_missing = False
    # Both streams go to the terminal in this mode. Inspect them in the
    # original order without intercepting either stream in redirected mode.
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace") as process:
        try:
            for line in process.stdout:
                print(line, end="", file=output or sys.stdout, flush=True)
                value = line.casefold()
                if any(word in value for word in ("sslerror", "ssleoferror", "certificate_verify_failed",
                                                  "certificate verify failed", "ssl certificate", "tls handshake")):
                    saw_tls = True
                if "no matching distribution found" in value:
                    saw_missing = True
        except KeyboardInterrupt:
            if process.poll() is None:
                process.terminate()
            raise
        status = process.wait()
    if status:
        if saw_tls:
            print("The Python package index could not be reached over TLS. Check the index, proxy and certificates.",
                  file=sys.stderr, flush=True)
        elif saw_missing:
            print("No compatible distribution was found. Check the Python version and configured package index.",
                  file=sys.stderr, flush=True)
        raise subprocess.CalledProcessError(status, command)


def prepare_python(sdk_dir, *, output=None, guided=False, project_name=None):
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
            if guided and project_name:
                print(f"Environment · {project_name} · preparing Python dependencies",
                      file=sys.stderr, flush=True)
            if not python.is_file():
                print(f"Creating Python virtual environment at {venv}", file=output, flush=True)
                subprocess.run([sys.executable, "-I", "-m", "venv", str(venv)], stdout=output, check=True)
            elif not _check_python(python):
                raise ValueError(f"The SDK environment at {venv} needs Python 3.8 or later. Move it aside and rerun FLY.")
            elif subprocess.run([str(python), "-I", "-m", "pip", "--version"], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL).returncode != 0:
                subprocess.run([str(python), "-I", "-m", "ensurepip", "--upgrade"], stdout=output, check=True)

            print(f"Installing Python dependencies in {venv}", file=output, flush=True)
            _install_dependencies(python, output, guided)
            if not _check_python(python, dependencies=True):
                raise ValueError(f"Could not load FLY Python dependencies from {venv}.")
            if guided and project_name:
                print(f"Environment · {project_name} · Python dependencies ready", file=sys.stderr, flush=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        if selected is None or not _check_python(Path(sys.executable), dependencies=True, isolated=False):
            raise
        print(f"Could not prepare the SDK Python environment. Using {sys.executable}.\n{error}",
              file=sys.stderr, flush=True)
        return None
    return python
