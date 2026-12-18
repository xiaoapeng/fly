"""Create an MCUboot ECDSA-P256 signing key pair with official imgtool 2.5.0."""

import argparse
import errno
import os
from pathlib import Path
import shutil
import shlex
import stat
import subprocess
import sys

from mcuboot_image import (IMGTOOL_REQUIREMENT, IMGTOOL_VERSION, ImgtoolError, _check_imgtool_version,
                            _imgtool, export_public_key, sdk_imgtool)


def prepare_project(sdk_dir, destination):
    """Install the pinned tool if needed and bind the new project to its signing key."""
    from build_environment import prepare_python
    from file_lock import file_lock

    if (not os.environ.get("FLY_MCUBOOT_IMGTOOL") and not sdk_imgtool().is_file()
            and not shutil.which("imgtool") and os.environ.get("FLY_AUTO_SETUP_PY", "1") == "1"):
        prepare_python(sdk_dir)
        venv = sdk_dir / ".venv"
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        with file_lock(sdk_dir / ".cache/python-venv.lock"):
            if not sdk_imgtool().is_file():
                if not (venv / "pyvenv.cfg").is_file() or not python.is_file():
                    raise ValueError(f"SDK virtual environment unavailable. Install {IMGTOOL_REQUIREMENT} "
                                     "or set FLY_MCUBOOT_IMGTOOL.")
                print(f"MCUboot: installing {IMGTOOL_REQUIREMENT} in the SDK virtual environment.", flush=True)
                subprocess.run([str(python), "-I", "-m", "pip", "install",
                                "--disable-pip-version-check", IMGTOOL_REQUIREMENT], check=True)

    try:
        _check_imgtool_version()
    except ImgtoolError as error:
        command = ("py -m venv fly-imgtool && fly-imgtool\\Scripts\\activate.bat" if os.name == "nt"
                   else "python3 -m venv fly-imgtool && . fly-imgtool/bin/activate")
        raise ValueError(f"{error}. Run {command} && python -m pip install {IMGTOOL_REQUIREMENT} "
                         "then retry in the same terminal.") from error
    private = os.environ.get("FLY_MCUBOOT_SIGNING_KEY")
    public = destination / "mcuboot/public.pem"
    if private is not None:
        if not Path(private).is_absolute() or not Path(private).is_file():
            raise ValueError("Restore FLY_MCUBOOT_SIGNING_KEY from backup and specify its absolute path.")
        public.write_text(export_public_key(private), encoding="ascii")
    else:
        keys = destination / ".fly-dev-keys"
        generate(keys)
        shutil.copyfile(keys / "public.pem", public)
        with (destination / ".gitignore").open("a", encoding="utf-8") as ignore:
            ignore.write("\n/.fly-dev-keys/\n")


def destination(path):
    try:
        parent = path.parent.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError("Choose an existing, secure parent directory for --output") from None
    if not parent.is_dir():
        raise ValueError("The parent of --output must be a directory")
    output = parent / path.name
    if os.path.lexists(output):
        raise ValueError("Output already exists. Use the original keys or choose a new directory")
    return output


def protect_directory(directory):
    if os.name != "nt":
        if stat.S_IMODE(directory.stat().st_mode) != 0o700:
            raise ValueError("Choose a filesystem that supports private directory permissions (0700)")
        return

    # Older Windows Python releases ignore 0700. Protect the directory and
    # both child files before generating a key, even on those releases.
    script = """
$ErrorActionPreference = 'Stop'
$dir = $env:FLY_KEY_DIRECTORY
$acl = New-Object System.Security.AccessControl.DirectorySecurity
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$sddl = "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;$user)"
$acl.SetSecurityDescriptorSddlForm($sddl, [System.Security.AccessControl.AccessControlSections]::Access)
[IO.Directory]::SetAccessControl($dir, $acl)
$actual = [IO.Directory]::GetAccessControl($dir)
$rules = $actual.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
if (!$actual.AreAccessRulesProtected -or $rules.Count -ne 3) { exit 1 }
$allowed = $rules | Where-Object { $_.AccessControlType -eq 'Allow' } |
    ForEach-Object { $_.IdentityReference.Value }
foreach ($sid in $user, 'S-1-5-18', 'S-1-5-32-544') {
    if ($sid -notin $allowed) { exit 1 }
}
"""
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", script],
                       env=dict(os.environ, FLY_KEY_DIRECTORY=str(directory)), capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Cannot protect the key directory. Use a local NTFS directory with ACL support") from None


def create_file(path, created, data=b""):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        created[path] = os.fstat(fd)
        if os.name != "nt" and stat.S_IMODE(created[path].st_mode) != 0o600:
            raise ValueError("Cannot protect private key files (0600)")
        stream.write(data)


def generate(output):
    _check_imgtool_version()
    output.mkdir(mode=0o700)
    original_dir = output.lstat()
    created = {}
    try:
        protect_directory(output)
        # imgtool writes in place. Reserve the file privately before calling it.
        private = output / "private.pem"
        create_file(private, created)
        _imgtool("keygen", "-t", "ecdsa-p256", "-k", private)
        try:
            public = export_public_key(private)
        except ImgtoolError:
            raise
        except ValueError:
            raise ValueError(f"Could not verify the new key pair. Check imgtool {IMGTOOL_VERSION} and retry") from None
        create_file(output / "public.pem", created, public.encode("ascii"))
    except BaseException:
        # Never recursively remove the destination or another creator's files.
        for path, original in created.items():
            try:
                if os.path.samestat(path.lstat(), original):
                    path.unlink()
            except FileNotFoundError:
                pass
        try:
            if os.path.samestat(output.lstat(), original_dir):
                output.rmdir()
        except OSError as error:
            if error.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                raise
        raise


def guidance(output):
    private, public = output / "private.pem", output / "public.pem"
    print("IMPORTANT: Keep a secure offline backup of private.pem now. It is unencrypted.")
    print("Check staged files and releases so you do not accidentally commit, publish or share the private key.")
    print("If lost, you cannot sign updates for devices trusting only this key. A new key cannot restore trust.")
    print("If leaked, others can sign firmware. Replace the trusted key according to your device policy.")
    print("Existing signing keys can still be reused. This command does not change your signing configuration.")
    print(f"Private signing key: {private}")
    print(f"Shareable public key: {public}")
    print("To sign with this pair, run in your shell:")
    if os.name == "nt":
        print("Command Prompt (cmd):")
        print(f'  set "FLY_MCUBOOT_SIGNING_KEY={private}"')
        print(f'  BOOT option: --public-key "{public}"')
        print("PowerShell:")
        quoted_private = str(private).replace("'", "''")
        quoted_public = str(public).replace("'", "''")
        print(f"  $env:FLY_MCUBOOT_SIGNING_KEY = '{quoted_private}'")
        print(f"  BOOT option: --public-key '{quoted_public}'")
    else:
        print(f"  export FLY_MCUBOOT_SIGNING_KEY={shlex.quote(str(private))}")
        print(f"For BOOT, trust the public key with --public-key {shlex.quote(str(public))}")


def main(argv):
    if os.name == "nt" and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        prog="fly keygen", description=__doc__,
        epilog="Already have a signing key? Reuse it. Back up private.pem offline and never share it.",
    )
    parser.add_argument("--output", required=True, type=Path, metavar="NEW_DIRECTORY",
                        help="Create private.pem and public.pem in a new directory. Project and Git paths are allowed.")
    args = parser.parse_args(argv)
    try:
        output = destination(args.output)
        generate(output)
    except (ValueError, OSError) as error:
        print(f"Cannot generate MCUboot keys: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Key generation cancelled.", file=sys.stderr)
        return 130
    guidance(output)
    return 0
