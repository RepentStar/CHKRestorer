"""Packaging and Windows release helper checks."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tomllib
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _project_metadata() -> dict[str, object]:
    with (ROOT / "pyproject.toml").open("rb") as project_file:
        return tomllib.load(project_file)


def test_project_metadata_declares_src_layout_and_runtime_dependencies() -> None:
    project = _project_metadata()["project"]

    assert project["name"] == "chkrestorer"
    assert project["requires-python"] == ">=3.11"
    assert {"PySide6", "filetype", "rich"} <= {
        dependency.split("[", 1)[0].split(">", 1)[0].split("=", 1)[0]
        for dependency in project["dependencies"]
    }
    package_discovery = _project_metadata()["tool"]["setuptools"]["packages"]["find"]
    assert "src" in package_discovery["where"]
    assert "build_tools*" in package_discovery["include"]


def test_project_scripts_point_to_callable_entry_points() -> None:
    scripts = _project_metadata()["project"]["scripts"]

    assert scripts == {
        "chkrestorer": "chkrestorer.cli.app:main",
        "chkrestorer-gui": "chkrestorer.gui.app:main",
        "test": "pytest:main",
        "build-windows": "build_tools.build_windows:main",
    }


def test_dependency_groups_include_development_and_windows_build_tools() -> None:
    groups = _project_metadata()["dependency-groups"]

    assert any(item.startswith("pytest") for item in groups["dev"])
    assert any(item.lower().startswith("ruff") for item in groups["dev"])
    assert any(item.lower().startswith("nuitka") for item in groups["build"])
    assert any(item.lower().startswith("twine") for item in groups["build"])
    assert any(item.lower().startswith("babel") for item in groups["build"])


def test_project_packages_compiled_translation_catalogs() -> None:
    package_data = _project_metadata()["tool"]["setuptools"]["package-data"]

    assert "i18n/locales/*/LC_MESSAGES/*.mo" in package_data["chkrestorer"]
    assert (
        ROOT / "src" / "chkrestorer" / "i18n" / "locales" / "zh_CN" / "LC_MESSAGES" / "chkrestorer.mo"
    ).exists()


def test_git_info_handles_missing_or_unreadable_git_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from build_tools import build_windows

    monkeypatch.setattr(
        build_windows.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0, stdout=None, stderr=None
        ),
    )

    assert build_windows._git_value(ROOT, "log", "-5", "--oneline") == "unknown"


def test_nuitka_command_is_standalone_gui_and_does_not_use_checked_in_venv() -> None:
    from build_tools import build_windows

    command = build_windows.build_command(
        root=ROOT,
        output_dir=ROOT / "build" / "test-output",
        version="1.0.0",
    )
    command_text = " ".join(command)

    assert command[0] == sys.executable
    assert command[1:3] == ["-m", "nuitka"]
    assert "--standalone" in command
    assert "--windows-console-mode=disable" in command
    assert "--enable-plugin=pyside6" in command
    assert "--include-qt-plugins=platforms,styles" in command
    assert "--include-package-data=chkrestorer" in command
    assert "--include-package=chkrestorer" not in command
    assert not any(
        argument.startswith(
            (
                "--include-package=PySide6",
                "--include-package=shiboken6",
                "--include-package-data=PySide6",
            )
        )
        for argument in command
    )
    assert "src/chkrestorer/gui/app.py" in command
    assert str(ROOT / "Scripts") not in command_text
    assert str(ROOT / "Lib" / "site-packages") not in command_text


def test_nuitka_target_is_a_guarded_gui_launcher() -> None:
    from build_tools import build_windows

    command = build_windows.build_command(
        root=ROOT,
        output_dir=ROOT / "build" / "test-output",
        version="1.0.0",
    )
    target = Path(command[-1])
    assert target == Path("src/chkrestorer/gui/app.py")

    module = ast.parse((ROOT / target).read_text(encoding="utf-8"))
    assert not any(
        isinstance(node, ast.ImportFrom) and node.level > 0
        for node in ast.walk(module)
    )
    assert any(
        isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "__name__"
        and any(
            isinstance(operator, ast.Eq) for operator in node.test.ops
        )
        and any(
            isinstance(comparator, ast.Constant)
            and comparator.value == "__main__"
            for comparator in node.test.comparators
        )
        and any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "main"
            for statement in node.body
            for call in ast.walk(statement)
        )
        for node in module.body
    )


def test_build_environment_adds_src_without_hard_coding_a_virtualenv() -> None:
    from build_tools import build_windows

    environment = build_windows.build_environment(ROOT)

    assert environment["PYTHONPATH"].split(os.pathsep)[0] == str(ROOT / "src")
    assert "Scripts" not in environment["PYTHONPATH"]


def test_dry_run_writes_release_metadata_and_instructions(tmp_path: Path) -> None:
    output_dir = tmp_path / "release"
    environment = os.environ.copy()
    environment.pop("VIRTUAL_ENV", None)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "build_tools.build_windows",
            "--dry-run",
            "--output-dir",
            str(output_dir),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "DRY RUN" in result.stdout
    metadata_path = output_dir / "release-metadata.json"
    instructions_path = output_dir / "README.txt"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

    assert metadata["dry_run"] is True
    assert metadata["version"] == "1.0.0"
    assert metadata["build_mode"] == "standalone"
    assert metadata["executable"] == "app.dist/CHKRestorer.exe"
    assert metadata["application_directory"] == "app.dist"
    assert metadata["usage"]
    assert metadata["changes"]
    built_at = datetime.fromisoformat(metadata["built_at"])
    assert built_at.tzinfo == UTC
    assert instructions_path.exists()
    instructions = instructions_path.read_text(encoding="utf-8")
    assert "CHKRestorer.exe" in instructions
    assert f"Built at: {metadata['built_at']}" in instructions


@pytest.mark.parametrize(
    "unsafe_output",
    [
        ROOT,
        ROOT / "src",
        ROOT / "src" / "nested-release",
        ROOT / "tests" / "nested-release",
        ROOT / ".git" / "nested-release",
        ROOT / ".venv" / "nested-release",
        ROOT / "Lib" / "nested-release",
        ROOT / "Scripts" / "nested-release",
        ROOT / "build_tools" / "nested-release",
    ],
)
def test_dry_run_rejects_unsafe_output_directories(unsafe_output: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "build_tools.build_windows",
            "--dry-run",
            "--output-dir",
            str(unsafe_output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "unsafe" in result.stderr.lower()


@pytest.mark.parametrize(
    "output_dir",
    [ROOT / "build" / "windows", ROOT / "build" / "release"],
)
def test_release_output_directories_are_allowed(output_dir: Path) -> None:
    from build_tools import build_windows

    build_windows._validate_output_dir(ROOT, output_dir.resolve())


@pytest.mark.parametrize("missing", ["app.dist/CHKRestorer.exe", "app.dist"])
def test_zero_exit_nuitka_requires_both_release_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    missing: str,
) -> None:
    from build_tools import build_windows

    output_dir = tmp_path / "release"

    def fake_run(
        command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        del kwargs
        if command[0] == "git":
            output = {
                "status": "",
                "log": "abc123 release",
                "branch": "feature/test",
                "rev-parse": "abc123",
            }
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=output.get(command[1], ""),
                stderr="",
            )
        if command[0] == "uv":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        output_dir.mkdir(parents=True, exist_ok=True)
        app_dir = output_dir / "app.dist"
        if missing != "app.dist":
            app_dir.mkdir()
            if missing != "app.dist/CHKRestorer.exe":
                (app_dir / "CHKRestorer.exe").write_text("")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_windows.platform, "system", lambda: "Windows")
    monkeypatch.setattr(build_windows.subprocess, "run", fake_run)

    assert build_windows.main(["--output-dir", str(output_dir)]) != 0

    captured = capsys.readouterr()
    metadata = json.loads(
        (output_dir / "release-metadata.json").read_text(encoding="utf-8")
    )
    assert metadata["build_result"] == "incomplete"
    assert "missing" in captured.err.lower()
    assert "Build complete" not in captured.out


def test_real_build_syncs_uv_before_nuitka_and_writes_archive_metadata(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from build_tools import build_windows

    output_dir = tmp_path / "release"
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        del kwargs
        calls.append(command)
        if command[0] == "git":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        if command[0] == "uv":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "app.dist").mkdir(parents=True)
        (output_dir / "app.dist" / "CHKRestorer.exe").write_text("exe", encoding="utf-8")
        (output_dir / "app.dist" / "runtime.dll").write_text(
            "runtime", encoding="utf-8"
        )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_windows.platform, "system", lambda: "Windows")
    monkeypatch.setattr(build_windows.subprocess, "run", fake_run)

    assert build_windows.main(["--output-dir", str(output_dir)]) == 0

    assert [call[0] for call in calls].index("uv") < [call[0] for call in calls].index(
        sys.executable
    )
    metadata = json.loads((output_dir / "release-metadata.json").read_text(encoding="utf-8"))
    archive = Path(metadata["archive_path"])
    assert metadata["archive_result"] == "success"
    assert archive.exists()
    assert archive.suffix == ".zip"
    with zipfile.ZipFile(archive) as package:
        names = set(package.namelist())
    assert {
        "app.dist/CHKRestorer.exe",
        "app.dist/runtime.dll",
        "release-metadata.json",
        "README.txt",
    } <= names


def test_real_build_reports_uv_sync_failure_without_running_nuitka(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from build_tools import build_windows

    output_dir = tmp_path / "release"
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        del kwargs
        calls.append(command)
        if command[0] == "git":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(command, 7, stdout="", stderr="uv failed")

    monkeypatch.setattr(build_windows.platform, "system", lambda: "Windows")
    monkeypatch.setattr(build_windows.subprocess, "run", fake_run)

    assert build_windows.main(["--output-dir", str(output_dir)]) != 0

    captured = capsys.readouterr()
    assert "uv sync" in captured.err
    assert not any(command[0] == sys.executable for command in calls)
    metadata = json.loads((output_dir / "release-metadata.json").read_text(encoding="utf-8"))
    assert metadata["build_result"] == "environment-sync-failed"
    assert metadata["archive_result"] == "not-run"


def test_real_build_reports_missing_uv_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from build_tools import build_windows

    output_dir = tmp_path / "release"
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        del kwargs
        calls.append(command)
        if command[0] == "git":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        if command[0] == "uv":
            raise FileNotFoundError(2, "The system cannot find the file specified", "uv")
        raise AssertionError(f"Nuitka must not run: {command}")

    monkeypatch.setattr(build_windows.platform, "system", lambda: "Windows")
    monkeypatch.setattr(build_windows.subprocess, "run", fake_run)

    assert build_windows.main(["--output-dir", str(output_dir)]) != 0

    captured = capsys.readouterr()
    assert "uv" in captured.err.lower()
    assert "not found" in captured.err.lower() or "cannot find" in captured.err.lower()
    assert not any(command[0] == sys.executable for command in calls)
    metadata = json.loads((output_dir / "release-metadata.json").read_text(encoding="utf-8"))
    assert metadata["build_result"] == "environment-sync-failed"
    assert metadata["archive_result"] == "not-run"
    assert (output_dir / "README.txt").exists()
