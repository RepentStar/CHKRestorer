import importlib.util
import sys
from pathlib import Path

from chkrestorer.domain import DetectionResult, FileStatus


def _load_adapter():
    path = Path(__file__).parents[1] / "chkrestorer" / "CHKRestorer.py"
    spec = importlib.util.spec_from_file_location("legacy_chkrestorer", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_legacy_adapter_excludes_recovered_subtree_and_preserves_sources(
    tmp_path: Path,
) -> None:
    adapter = _load_adapter()
    source = tmp_path / "fragment.chk"
    source.write_bytes(b"source")
    recovered = tmp_path / "recovered"
    recovered.mkdir()
    prior = recovered / "prior.chk"
    prior.write_bytes(b"prior")
    restorer = adapter.CHKRestorer(tmp_path)

    def recognize(candidate):
        return DetectionResult(candidate, extension="jpg", mime_type="image/jpeg")

    restorer.detector.detect = recognize
    report = restorer.execute()

    assert report.success_count == 1
    assert (recovered / "fragment.jpg").read_bytes() == b"source"
    assert source.read_bytes() == b"source"
    assert prior.read_bytes() == b"prior"
    assert not (recovered / "recovered" / "prior.jpg").exists()


def test_legacy_adapter_uses_command_line_source_directory(tmp_path: Path, monkeypatch) -> None:
    adapter = _load_adapter()
    source_dir = tmp_path / "argument-source"
    source_dir.mkdir()
    (source_dir / "fragment.chk").write_bytes(b"source")
    cwd = tmp_path / "working-directory"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(sys, "argv", ["main.py", str(source_dir)])
    restorer = adapter.CHKRestorer()
    restorer.detector.detect = lambda candidate: DetectionResult(
        candidate, extension="jpg", mime_type="image/jpeg"
    )

    report = restorer.execute()

    assert report.source_dir == source_dir.resolve()
    assert (source_dir / "recovered" / "fragment.jpg").read_bytes() == b"source"
    assert not (cwd / "recovered").exists()


def test_legacy_adapter_reports_unrecognized_items_and_root(tmp_path: Path) -> None:
    adapter = _load_adapter()
    nested_source = tmp_path / "nested" / "unknown.chk"
    nested_source.parent.mkdir()
    nested_source.write_bytes(b"unknown")
    restorer = adapter.CHKRestorer(tmp_path)
    restorer.detector.detect = lambda candidate: DetectionResult(
        candidate, explanation="no supported signature"
    )

    report = restorer.execute()

    assert report.source_dir == tmp_path.resolve()
    assert report.total_count == 1
    assert report.items[0].status is FileStatus.UNRECOGNIZED
    assert report.items[0].source_path == nested_source
    assert "no supported signature" in report.items[0].error


def test_legacy_adapter_reports_mixed_recognized_and_unrecognized_candidates(
    tmp_path: Path,
) -> None:
    adapter = _load_adapter()
    recognized = tmp_path / "recognized.chk"
    unrecognized = tmp_path / "unrecognized.chk"
    recognized.write_bytes(b"recognized bytes")
    unrecognized.write_bytes(b"unknown bytes")
    restorer = adapter.CHKRestorer(tmp_path)

    def detect(candidate):
        if candidate.source_path == recognized:
            return DetectionResult(candidate, extension="jpg", mime_type="image/jpeg")
        return DetectionResult(candidate, explanation="no supported signature")

    restorer.detector.detect = detect

    report = restorer.execute()

    assert report.total_count == 2
    assert [item.source_path for item in report.items] == [recognized, unrecognized]
    assert report.items[0].status is FileStatus.SUCCESS
    assert report.items[0].error is None
    assert report.items[1].status is FileStatus.UNRECOGNIZED
    assert report.items[1].error == "no supported signature"
    assert report.count(FileStatus.UNRECOGNIZED) == 1
    assert (tmp_path / "recovered" / "recognized.jpg").read_bytes() == b"recognized bytes"
    assert recognized.read_bytes() == b"recognized bytes"
    assert unrecognized.read_bytes() == b"unknown bytes"


def test_legacy_adapter_preserves_root_for_nested_recognized_item(tmp_path: Path) -> None:
    adapter = _load_adapter()
    nested_source = tmp_path / "nested" / "known.chk"
    nested_source.parent.mkdir()
    nested_source.write_bytes(b"recognized")
    restorer = adapter.CHKRestorer(tmp_path)
    restorer.detector.detect = lambda candidate: DetectionResult(
        candidate, extension="jpg", mime_type="image/jpeg"
    )

    report = restorer.execute()

    assert report.source_dir == tmp_path.resolve()
    assert report.items[0].status is FileStatus.SUCCESS
    assert (tmp_path / "recovered" / "nested" / "known.jpg").read_bytes() == b"recognized"


def test_legacy_adapter_reports_selected_root_for_empty_scan(tmp_path: Path) -> None:
    adapter = _load_adapter()
    report = adapter.CHKRestorer(tmp_path).execute()
    assert report.source_dir == tmp_path.resolve()
    assert report.total_count == 0


def test_legacy_adapter_reports_all_unrecognized_candidates(tmp_path: Path) -> None:
    adapter = _load_adapter()
    for name in ("one.chk", "two.chk"):
        (tmp_path / name).write_bytes(b"unknown")
    restorer = adapter.CHKRestorer(tmp_path)
    restorer.detector.detect = lambda candidate: DetectionResult(
        candidate, explanation="unknown data"
    )

    report = restorer.execute()

    assert report.total_count == 2
    assert report.count(FileStatus.UNRECOGNIZED) == 2
