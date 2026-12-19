"""Build the initial standalone Windows GUI release with Nuitka.

The helper keeps command construction separate from execution so a dry run can
be used on any platform.  It writes release metadata and user instructions to
the same output directory as the standalone application.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from chkrestorer.i18n import SUPPORTED_LANGUAGES, set_language
from chkrestorer.i18n import gettext as _

APPLICATION_NAME = "CHKRestorer"
EXECUTABLE_NAME = "CHKRestorer.exe"
APP_DIRECTORY_NAME = "app.dist"
EXECUTABLE_PATH = f"{APP_DIRECTORY_NAME}/{EXECUTABLE_NAME}"
DEFAULT_OUTPUT_DIR = Path("build") / "windows"
PROTECTED_OUTPUT_DIR_NAMES = (
    "src",
    "tests",
    "build_tools",
    ".git",
    ".venv",
    "Lib",
    "Scripts",
)


def _project_version(root: Path) -> str:
    project_file = root / "pyproject.toml"
    import tomllib

    with project_file.open("rb") as file:
        project = tomllib.load(file)
    return str(project["project"]["version"])


def _git_value(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=root,
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        return "unknown"
    return (result.stdout or "").strip() or "unknown"


def git_info(root: Path) -> dict[str, Any]:
    """Collect version and worktree information without requiring a clean tree."""
    status = _git_value(root, "status", "--short")
    changes = _git_value(root, "log", "-5", "--oneline")
    return {
        "branch": _git_value(root, "branch", "--show-current"),
        "commit": _git_value(root, "rev-parse", "--short", "HEAD"),
        "dirty": bool(status and status != "unknown"),
        "status": status,
        "recent_changes": changes.splitlines() if changes != "unknown" else [],
    }


def build_command(root: Path, output_dir: Path, version: str) -> list[str]:
    """Return the safe argument-list command for the standalone GUI build."""
    del root  # The command is run with the repository root as its working directory.
    return [
        str(sys.executable),
        "-m",
        "nuitka",
        "--standalone",
        "--assume-yes-for-downloads",
        "--windows-console-mode=disable",
        "--enable-plugin=pyside6",
        "--include-qt-plugins=platforms,styles",
        "--include-package=chkrestorer",
        "--include-package-data=chkrestorer",
        "--include-package=PySide6",
        "--include-package=shiboken6",
        "--include-package-data=PySide6",
        f"--output-dir={output_dir}",
        f"--output-filename={EXECUTABLE_NAME}",
        f"--product-version={version}",
        f"--file-version={version}.0",
        f"--file-description={APPLICATION_NAME} standalone GUI",
        f"--product-name={APPLICATION_NAME}",
        "src/chkrestorer/gui/app.py",
    ]


def build_environment(root: Path) -> dict[str, str]:
    """Return an environment that makes the ``src`` package layout importable."""
    environment = os.environ.copy()
    source_path = str(root / "src")
    existing_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        source_path
        if not existing_path
        else os.pathsep.join((source_path, existing_path))
    )
    return environment


def _validate_output_dir(root: Path, output_dir: Path) -> None:
    """Reject output paths that can overwrite project or environment files."""
    if output_dir == root:
        raise ValueError(_("Unsafe output directory: the repository root is not allowed"))

    protected_directories = [root / name for name in PROTECTED_OUTPUT_DIR_NAMES]
    if any(
        output_dir == protected or protected in output_dir.parents
        for protected in protected_directories
    ):
        raise ValueError(
            _(
                "Unsafe output directory: release files cannot be written inside "
                "src, tests, build_tools, .git, .venv, Lib, or Scripts"
            )
        )


def _instructions(metadata: dict[str, Any]) -> str:
    return f"""{APPLICATION_NAME} {metadata['version']} {_('Windows release')}

{_('Build mode')}: {metadata['build_mode']}
{_('Executable')}: {metadata['executable']}
{_('Application directory')}: {metadata['application_directory']}
{_('Built at')}: {metadata['built_at']}

{_('Usage')}
-----
{_('Run {executable} to open the GUI. Select a source directory, review detected files, choose an output directory, and restore recognized files.').format(executable=metadata['executable'])}
{_('The source directory is preserved; reports and logs are written by the application according to the selected operation.')}

{_('Archive')}: {metadata.get('archive_path', _('not created'))}
{_('Archive result')}: {metadata.get('archive_result', _('not-run'))}

{_('This release uses Nuitka standalone mode and includes the PySide6 Qt runtime.')}
{_('Keep the executable in its generated application directory.')}

{_('Changes')}
-------
{metadata['changes']}
"""


def write_release_files(output_dir: Path, metadata: dict[str, Any]) -> tuple[Path, Path]:
    """Write machine-readable metadata and human-readable release notes."""
    output_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = output_dir / "release-metadata.json"
    instructions_path = output_dir / "README.txt"
    metadata_path.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    instructions_path.write_text(_instructions(metadata), encoding="utf-8")
    return metadata_path, instructions_path


def _archive_path(output_dir: Path, version: str) -> Path:
    return output_dir.parent / f"{APPLICATION_NAME}-{version}-windows.zip"


def create_release_archive(output_dir: Path, archive_path: Path) -> Path:
    """Create a compressed archive containing the standalone release files."""
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{archive_path.stem}-", suffix=".tmp", dir=archive_path.parent
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in (APP_DIRECTORY_NAME, "release-metadata.json", "README.txt"):
                path = output_dir / name
                if path.is_dir():
                    for child in path.rglob("*"):
                        if child.is_file():
                            archive.write(child, child.relative_to(output_dir))
                elif path.is_file():
                    archive.write(path, path.relative_to(output_dir))
                else:
                    raise FileNotFoundError(
                        _("Release artifact is missing: {path}").format(path=path)
                    )
        os.replace(temporary, archive_path)
        return archive_path
    finally:
        temporary.unlink(missing_ok=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=_("Build the CHKRestorer standalone Windows GUI release with Nuitka.")
    )
    parser.add_argument(
        "--language",
        choices=SUPPORTED_LANGUAGES,
        default=None,
        help=_("release notes language (default: system language)"),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=_("validate and print the Nuitka command without building"),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=_("directory for the standalone application and release files"),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    raw_arguments = list(argv) if argv is not None else sys.argv[1:]
    set_language(_language_argument(raw_arguments))
    arguments = _parser().parse_args(argv)
    set_language(arguments.language)
    root = Path(__file__).resolve().parents[1]
    output_dir = arguments.output_dir
    if not output_dir.is_absolute():
        output_dir = root / output_dir
    output_dir = output_dir.resolve()
    try:
        _validate_output_dir(root, output_dir)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2

    version = _project_version(root)
    command = build_command(root, output_dir, version)
    repository = git_info(root)
    changes = "\n".join(repository["recent_changes"]) or _("No changelog entries found.")
    metadata: dict[str, Any] = {
        "application": APPLICATION_NAME,
        "version": version,
        "build_mode": "standalone",
        "dry_run": bool(arguments.dry_run),
        "executable": EXECUTABLE_PATH,
        "application_directory": APP_DIRECTORY_NAME,
        "output_directory": str(output_dir),
        "built_at": datetime.now(UTC).isoformat(),
        "usage": [
            _("Run {executable} to open the GUI.").format(
                executable=EXECUTABLE_PATH
            ),
            _("Choose a source and separate output directory in the GUI."),
            _("Review detected files before restoring them."),
        ],
        "changes": changes,
        "git": repository,
        "command": command,
        "build_result": "dry-run" if arguments.dry_run else "pending",
        "archive_path": str(_archive_path(output_dir, version)),
        "archive_result": "not-run",
    }

    if arguments.dry_run:
        metadata_path, instructions_path = write_release_files(output_dir, metadata)
        print(_("DRY RUN: Nuitka command"))
        print(subprocess.list2cmdline(command))
        print(_("Release metadata: {path}").format(path=metadata_path))
        print(_("Release instructions: {path}").format(path=instructions_path))
        return 0

    if platform.system() != "Windows":
        metadata["build_result"] = "unsupported-platform"
        write_release_files(output_dir, metadata)
        print(_("Windows standalone builds must run on Windows."), file=sys.stderr)
        return 2

    sync_command = ["uv", "sync", "--group", "build"]
    try:
        sync_result = subprocess.run(
            sync_command,
            cwd=root,
            capture_output=True,
            check=False,
            text=True,
        )
    except FileNotFoundError as error:
        metadata["build_result"] = "environment-sync-failed"
        metadata_path, instructions_path = write_release_files(output_dir, metadata)
        details = error.strerror or str(error)
        print(
            _("Could not start uv sync --group build: uv executable was not found ({details})").format(
                details=details
            ),
            file=sys.stderr,
        )
        print(_("Release metadata: {path}").format(path=metadata_path))
        print(_("Release instructions: {path}").format(path=instructions_path))
        return 2
    if sync_result.returncode != 0:
        metadata["build_result"] = "environment-sync-failed"
        write_release_files(output_dir, metadata)
        details = sync_result.stderr.strip() or sync_result.stdout.strip()
        print(
            _("uv sync --group build failed with exit code {code}{details}").format(
                code=sync_result.returncode,
                details=f": {details}" if details else "",
            ),
            file=sys.stderr,
        )
        return sync_result.returncode or 2

    print(_("Building standalone Windows GUI with Nuitka..."))
    result = subprocess.run(
        command,
        cwd=root,
        env=build_environment(root),
        check=False,
    )
    missing_artifacts: list[str] = []
    if result.returncode == 0:
        expected_artifacts = (
            (output_dir / APP_DIRECTORY_NAME, "directory"),
            (output_dir / EXECUTABLE_PATH, "file"),
        )
        missing_artifacts = [
            str(path)
            for path, artifact_type in expected_artifacts
            if not (path.is_file() if artifact_type == "file" else path.is_dir())
        ]
    if result.returncode != 0:
        metadata["build_result"] = "failed"
    elif missing_artifacts:
        metadata["build_result"] = "incomplete"
    else:
        metadata["build_result"] = "success"
    metadata_path, instructions_path = write_release_files(output_dir, metadata)
    print(_("Release metadata: {path}").format(path=metadata_path))
    print(_("Release instructions: {path}").format(path=instructions_path))
    if result.returncode == 0 and not missing_artifacts:
        archive_path = Path(metadata["archive_path"])
        metadata["archive_result"] = "success"
        write_release_files(output_dir, metadata)
        try:
            create_release_archive(output_dir, archive_path)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            metadata["archive_result"] = "failed"
            metadata["build_result"] = "archive-failed"
            write_release_files(output_dir, metadata)
            print(
                _("Release archive failed: {error}").format(
                    error=f"{type(error).__name__}: {error}"
                ),
                file=sys.stderr,
            )
            return 4
        print(_("Build complete: {path}").format(path=output_dir / EXECUTABLE_PATH))
        print(_("Release archive: {path}").format(path=archive_path))
    elif missing_artifacts:
        print(
            _("Build incomplete; expected release artifacts are missing: {paths}").format(
                paths=", ".join(missing_artifacts)
            ),
            file=sys.stderr,
        )
        return 3
    else:
        print(_("Build failed with exit code {code}.").format(code=result.returncode), file=sys.stderr)
    return result.returncode


def _language_argument(arguments: Sequence[str]) -> str | None:
    for index, argument in enumerate(arguments):
        if argument == "--language" and index + 1 < len(arguments):
            return arguments[index + 1]
        if argument.startswith("--language="):
            return argument.partition("=")[2]
    return None


if __name__ == "__main__":
    raise SystemExit(main())
