import json
import os
import subprocess
import sys
from pathlib import Path

from chkrestorer.cli.app import build_parser, main
from chkrestorer.domain import DetectionResult
from chkrestorer.services.detector import Detector
from chkrestorer.services.report import ReportService


def _set_detections(monkeypatch) -> None:
    def detect(_detector, candidate):
        if candidate.file_name == "known.chk":
            return DetectionResult(
                candidate,
                extension="jpg",
                mime_type="image/jpeg",
                recognizer="test",
                confidence=1.0,
                explanation="recognized by test",
            )
        return DetectionResult(
            candidate,
            recognizer="test",
            explanation="unknown by test",
        )

    monkeypatch.setattr(Detector, "detect", detect)


def test_build_parser_parses_conflict_strategy() -> None:
    args = build_parser().parse_args(
        ["restore", "source", "--output", "out", "--conflict", "rename"]
    )

    assert args.conflict == "rename"


def test_build_parser_exposes_explicit_overwrite_confirmation() -> None:
    args = build_parser().parse_args(
        ["restore", "source", "--output", "out", "--conflict", "overwrite", "--yes"]
    )

    assert args.confirm_overwrite is True


def test_cli_localizes_help_and_scan_output_without_localizing_json_keys(
    tmp_path: Path, capsys
) -> None:
    source = tmp_path / "source"
    source.mkdir()

    help_result = main(["--language", "zh_CN", "--help"])
    help_text = capsys.readouterr().out
    assert help_result == 0
    assert "扫描源目录" in help_text

    result = main(["--language", "zh_CN", "scan", str(source)])
    scan_text = capsys.readouterr().out
    assert result == 0
    assert "已扫描:" in scan_text

    json_result = main(["--language", "zh_CN", "scan", str(source), "--json"])
    json_text = capsys.readouterr().out
    payload = json.loads(json_text)
    assert json_result == 0
    assert set(payload) == {
        "source_dir",
        "count",
        "recognized_count",
        "unrecognized_count",
        "candidates",
    }
    assert "source_dir" in json_text


def test_scan_json_contains_detection_results_only_on_stdout(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _set_detections(monkeypatch)
    source = tmp_path / "source"
    source.mkdir()
    (source / "known.chk").write_bytes(b"known")
    (source / "unknown.chk").write_bytes(b"unknown")

    result = main(["scan", str(source), "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert captured.err == ""
    assert payload["source_dir"] == source.resolve().as_posix()
    assert payload["count"] == 2
    assert payload["recognized_count"] == 1
    assert payload["unrecognized_count"] == 1
    assert [item["candidate"]["file_name"] for item in payload["candidates"]] == [
        "known.chk",
        "unknown.chk",
    ]
    assert payload["candidates"][0]["extension"] == "jpg"
    assert payload["candidates"][1]["status"] == "unrecognized"


def test_restore_json_uses_shared_restorer_and_leaves_unknown_source_unrestored(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _set_detections(monkeypatch)
    source = tmp_path / "source"
    nested = source / "nested"
    nested.mkdir(parents=True)
    known = nested / "known.chk"
    unknown = nested / "unknown.chk"
    known.write_bytes(b"known bytes")
    unknown.write_bytes(b"unknown bytes")
    output = tmp_path / "output"

    result = main(
        [
            "restore",
            str(source),
            "--output",
            str(output),
            "--conflict",
            "skip",
            "--json",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert captured.err == ""
    assert payload["counts"] == {
        "total": 2,
        "success": 1,
        "skipped": 0,
        "failed": 0,
        "cancelled": 0,
        "pending": 0,
    }
    assert payload["items"][1]["status"] == "unrecognized"
    assert (output / "nested" / "known.jpg").read_bytes() == b"known bytes"
    assert not (output / "nested" / "unknown.chk").exists()
    assert known.read_bytes() == b"known bytes"
    assert unknown.read_bytes() == b"unknown bytes"


def test_restore_human_output_uses_shared_report_renderer(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _set_detections(monkeypatch)
    source = tmp_path / "source"
    source.mkdir()
    (source / "known.chk").write_bytes(b"known bytes")
    output = tmp_path / "output"
    monkeypatch.setattr(
        ReportService,
        "render_text",
        lambda _service, _report: "service rendered\n",
        raising=False,
    )

    result = main(["restore", str(source), "--output", str(output)])

    captured = capsys.readouterr()
    assert result == 0
    assert captured.out == "service rendered\n"
    assert captured.err == ""


def test_restore_human_output_includes_per_item_details(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _set_detections(monkeypatch)
    source = tmp_path / "source"
    source.mkdir()
    (source / "known.chk").write_bytes(b"known bytes")
    output = tmp_path / "output"

    result = main(["restore", str(source), "--output", str(output)])

    captured = capsys.readouterr()
    assert result == 0
    assert "items:" in captured.out
    assert "source:" in captured.out
    assert "known.chk" in captured.out


def test_restore_overwrite_requires_explicit_confirmation(
    tmp_path: Path, capsys
) -> None:
    result = main(
        [
            "restore",
            str(tmp_path),
            "--output",
            str(tmp_path / "out"),
            "--conflict",
            "overwrite",
        ]
    )

    captured = capsys.readouterr()
    assert result != 0
    assert captured.out == ""
    assert "--yes" in captured.err


def test_missing_source_returns_nonzero_and_readable_stderr(
    tmp_path: Path, capsys
) -> None:
    missing = tmp_path / "missing"

    result = main(["scan", str(missing)])

    captured = capsys.readouterr()
    assert result != 0
    assert captured.out == ""
    assert "source" in captured.err.lower()
    assert str(missing) in captured.err


def test_restore_failure_returns_nonzero_and_keeps_json_valid(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _set_detections(monkeypatch)
    source = tmp_path / "source"
    source.mkdir()
    known = source / "known.chk"
    known.write_bytes(b"known bytes")

    result = main(
        ["restore", str(source), "--output", str(source), "--json"]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result != 0
    assert payload["counts"]["failed"] == 1
    assert "failed" in captured.err.lower()
    assert known.read_bytes() == b"known bytes"


def test_invalid_conflict_returns_nonzero_with_argparse_error(
    tmp_path: Path, capsys
) -> None:
    result = main(
        [
            "restore",
            str(tmp_path),
            "--output",
            str(tmp_path / "out"),
            "--conflict",
            "invalid",
        ]
    )

    captured = capsys.readouterr()
    assert result != 0
    assert captured.out == ""
    assert "invalid choice" in captured.err


def test_main_module_remains_importable() -> None:
    import main as compatibility_entry

    assert callable(compatibility_entry.main)


def test_root_compatibility_entry_point_runs_without_source_path_bootstrap() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(repository_root / "Lib" / "site-packages")

    result = subprocess.run(
        [sys.executable, "main.py", "--version"],
        cwd=repository_root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "chkrestorer 1.0.0"
    assert result.stderr == ""
