#!/usr/bin/env python3
"""Resolve a local source directory or cache sources from a ZIP or 7z archive."""

import argparse
import hashlib
import http.client
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import BadZipFile, ZipFile

from file_lock import file_lock


_SHA256 = re.compile(r"[0-9a-fA-F]{64}")
_WINDOWS_DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])", re.I)
_SEVEN_ZIP_SIGNATURE = b"7z\xbc\xaf'\x1c"
_CACHE_MISS_HELP = "Run the application build script in a terminal or prefill the SDK cache from a matching local archive."


def _require_https(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        raise ValueError("Archive URLs must use HTTPS without embedded credentials.")


class _HTTPSRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _require_https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url, archive):
    with build_opener(_HTTPSRedirects()).open(url, timeout=60) as response:
        if response.headers.get_content_type() in ("text/html", "application/xhtml+xml"):
            raise ValueError(
                "The HTTPS URL returned a web page. Download the archive in a browser and use its local path."
            )
        with archive.open("xb") as output:
            shutil.copyfileobj(response, output)


def _checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_checksum(actual, expected):
    if actual != expected:
        raise ValueError(f"Archive SHA-256 mismatch (expected {expected}, received {actual}).")


def _is_cached(destination):
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise ValueError(f"Invalid source archive cache entry: {destination}.")
    return destination.is_dir()


def _safe_path(name, archive_format):
    path = PurePosixPath(name)
    if (path.is_absolute() or any(char in name for char in "\\:\0")
            or any(part in (".", "..") or part.endswith((" ", "."))
                   or _WINDOWS_DEVICE.fullmatch(part.split(".", 1)[0].rstrip())
                   for part in path.parts)):
        raise ValueError(f"Unsafe path in {archive_format} archive: {name!r}.")
    return path


def _extract_zip(archive_path, directory):
    with ZipFile(archive_path) as archive:
        for entry in archive.infolist():
            name = entry.orig_filename
            path = _safe_path(name, "ZIP")

            mode = stat.S_IFMT(entry.external_attr >> 16)
            if mode not in (0, stat.S_IFDIR, stat.S_IFREG):
                raise ValueError(f"Unsupported file type in ZIP archive: {name!r}.")

            target = directory.joinpath(*path.parts)
            if entry.is_dir() or mode == stat.S_IFDIR:
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)


def _cmake_tar(cmake, operation, archive_path, directory):
    result = subprocess.run(
        [cmake, "-E", "tar", operation, str(archive_path)], cwd=directory,
        capture_output=True, encoding="utf-8", errors="surrogateescape",
    )
    if result.returncode:
        detail = result.stderr.strip()
        raise ValueError(f"CMake could not read the 7z archive. {detail}")
    return result.stdout.splitlines()


def _extract_7z(archive_path, directory, cmake):
    cmake = cmake or shutil.which("cmake")
    if cmake is None:
        raise ValueError("Extracting a 7z archive requires CMake on PATH.")
    # Older supported CMake releases rely on the caller to check destination paths.
    paths = _cmake_tar(cmake, "tf", archive_path, directory)
    details = _cmake_tar(cmake, "tvf", archive_path, directory)
    if len(paths) != len(details) or any(
        entry[:1] not in ("-", "d") or " link to " in entry for entry in details
    ):
        raise ValueError("Only regular files and directories are supported in 7z archives.")
    for name in paths:
        _safe_path(name, "7z")

    _cmake_tar(cmake, "xf", archive_path, directory)
    for path in directory.rglob("*"):
        _safe_path(path.relative_to(directory).as_posix(), "7z")
        info = path.lstat()
        if not (stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
            raise ValueError(f"Unsupported file type in 7z archive: {path.relative_to(directory)}.")


def _extract(archive_path, directory, cmake):
    directory.mkdir()
    with archive_path.open("rb") as stream:
        is_7z = stream.read(len(_SEVEN_ZIP_SIGNATURE)) == _SEVEN_ZIP_SIGNATURE
    if is_7z:
        _extract_7z(archive_path, directory, cmake)
    else:
        _extract_zip(archive_path, directory)


def resolve_source(source, sha256, cache_dir, *, cached_only=False, before_download=None, on_download=None, cmake=None):
    source_path = Path(source).expanduser()
    remote = not source_path.drive and ("://" in source or source.lower().startswith("https:"))
    if remote:
        _require_https(source)
        if not sha256:
            raise ValueError("An HTTPS archive requires a SHA-256 checksum.")
    elif source_path.is_dir():
        if sha256:
            raise ValueError("A SHA-256 checksum identifies an archive. Clear the checksum for a source directory.")
        return source_path.resolve()
    elif not source_path.is_file():
        raise ValueError(f"Source archive or directory not found: {source_path}.")

    if sha256 and not _SHA256.fullmatch(sha256):
        raise ValueError("Archive SHA-256 must contain 64 hexadecimal characters.")
    expected = sha256.lower()
    cache_dir = Path(cache_dir).expanduser().resolve()
    if remote:
        destination = cache_dir / expected
        if _is_cached(destination):
            return destination
        if cached_only:
            raise ValueError(f"Archive with SHA-256 {expected} is not cached. {_CACHE_MISS_HELP}")
        # Let other builds use or fill the cache while a user considers the terms.
        if before_download is not None:
            before_download()

    cache_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".source-", dir=cache_dir) as staging_dir:
        staging = Path(staging_dir)
        archive = staging / "source.archive"
        digest = expected
        if not remote:
            # Hash the staged copy so the extracted bytes are the bytes we verified.
            shutil.copyfile(source_path, archive)
            digest = _checksum(archive)
            if expected:
                _verify_checksum(digest, expected)

        destination = cache_dir / digest
        with file_lock(cache_dir / "locks" / f"{digest}.lock"):
            if not _is_cached(destination):
                if remote:
                    if on_download is not None:
                        on_download()
                    _download(source, archive)
                    _verify_checksum(_checksum(archive), expected)
                extracted = staging / "sources"
                _extract(archive, extracted, cmake)
                extracted.rename(destination)
    return destination


def prefetch_licensed_archive(label, url, sha256, license_url, *, cache_dir, guided=False):
    if not all((label, url, sha256, license_url)):
        raise ValueError("A licensed archive requires a label, HTTPS download URL, SHA-256 and HTTPS license URL.")
    _require_https(url)
    _require_https(license_url)
    downloading = False

    def confirm_license():
        if sys.stdin is None or not sys.stdin.isatty() or os.environ.get("CI"):
            raise ValueError(f"{label} requires license confirmation before download. {_CACHE_MISS_HELP}")
        print(f"Review the license for {label} at {license_url}.", file=sys.stderr)
        print("Type 'accept' to accept the terms and download the archive: ", end="", flush=True, file=sys.stderr)
        if sys.stdin.readline().strip() != "accept":
            raise ValueError(f"Download cancelled because the license for {label} was not accepted.")

    def announce_download():
        nonlocal downloading
        print(f"Dependency · {label} · downloading", file=sys.stderr, flush=True)
        downloading = True

    try:
        source = resolve_source(url, sha256, cache_dir, before_download=confirm_license,
                                on_download=announce_download if guided else None)
    except (BadZipFile, RuntimeError, http.client.HTTPException) as error:
        raise ValueError(f"The archive for {label} could not be imported. {error}") from error
    if guided:
        state = "ready" if downloading else "cached"
        print(f"Dependency · {label} · {state}", file=sys.stderr, flush=True)
    return source


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Local source directory, local archive, or direct HTTPS archive URL")
    parser.add_argument("--sha256", default="", help="Expected archive SHA-256 (required for HTTPS)")
    parser.add_argument("--cache-dir", type=Path, required=True, help="Shared source archive cache directory")
    parser.add_argument("--cmake", help="CMake executable used to extract 7z archives")
    parser.add_argument("--cached-only", action="store_true", help="Use only a cached copy for HTTPS sources")
    args = parser.parse_args(argv)
    try:
        if not args.source:
            raise ValueError("A source directory, archive path, or HTTPS URL is required.")
        print(resolve_source(args.source, args.sha256, args.cache_dir,
                             cached_only=args.cached_only, cmake=args.cmake).as_posix())
    except BadZipFile:
        print("Source archive: Expected a readable ZIP or 7z archive. Download it in a browser "
              "or use its extracted directory.",
              file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error:
        print(f"Source archive: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
