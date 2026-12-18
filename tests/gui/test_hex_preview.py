"""Pure tests for the bounded HEX preview helpers."""

from pathlib import Path

import pytest

from chkrestorer.gui.widgets.hex_preview import format_hex, read_preview


def test_read_preview_caps_reads_at_256_bytes(tmp_path: Path) -> None:
    source = tmp_path / "large.chk"
    source.write_bytes(bytes(range(256)) + b"extra data")

    preview = read_preview(source, limit=4096)

    assert len(preview) == 256
    assert preview == bytes(range(256))


def test_read_preview_honors_smaller_limit(tmp_path: Path) -> None:
    source = tmp_path / "sample.chk"
    source.write_bytes(b"0123456789")

    assert read_preview(source, limit=4) == b"0123"
    assert read_preview(source, limit=0) == b""


def test_read_preview_rejects_negative_limit(tmp_path: Path) -> None:
    source = tmp_path / "sample.chk"
    source.write_bytes(b"data")

    with pytest.raises(ValueError, match="must not be negative"):
        read_preview(source, limit=-1)


def test_format_hex_shows_offsets_bytes_and_printable_text() -> None:
    line = format_hex(b"A\x00!")

    assert line.startswith("00000000  41 00 21")
    assert line.endswith("A.!")
