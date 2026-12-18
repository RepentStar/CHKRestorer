import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from chkrestorer.domain import (
    ConflictStrategy,
    DetectionResult,
    FileStatus,
    RecoveryItem,
    RecoveryReport,
    ScanRequest,
)
from chkrestorer.services import Detector, ReportService, Restorer, Scanner

VERSION = "0.1.0"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="chkrestorer")
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {VERSION}",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    scan = commands.add_parser("scan", help="scan a source directory")
    scan.add_argument("source", help="source directory")
    scan.add_argument("--json", action="store_true", dest="json_output")

    restore = commands.add_parser("restore", help="restore recognized files")
    restore.add_argument("source", help="source directory")
    restore.add_argument("--output", required=True, help="output directory")
    restore.add_argument(
        "--conflict",
        choices=tuple(strategy.value for strategy in ConflictStrategy),
        default=ConflictStrategy.SKIP.value,
        help="how to handle an existing target (default: skip)",
    )
    restore.add_argument(
        "--yes",
        dest="confirm_overwrite",
        action="store_true",
        help="confirm overwrite of existing targets (required with --conflict overwrite)",
    )
    restore.add_argument("--json", action="store_true", dest="json_output")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        arguments = parser.parse_args(argv)
    except SystemExit as error:
        return int(error.code or 0)

    try:
        if arguments.command == "scan":
            return _scan(arguments)
        if arguments.command == "restore":
            return _restore(arguments)
        parser.error(f"unsupported command: {arguments.command}")
    except Exception as error:  # noqa: BLE001 - CLI must report operational failures
        _write_error(error)
        return 1

    return 1


def _scan(arguments: argparse.Namespace) -> int:
    source_dir = Path(arguments.source).expanduser().resolve()
    candidates = Scanner().scan(ScanRequest(source_dir))
    results = Detector().detect_many(candidates)
    recognized = sum(result.extension is not None for result in results)
    payload = {
        "source_dir": source_dir.as_posix(),
        "count": len(results),
        "recognized_count": recognized,
        "unrecognized_count": len(results) - recognized,
        "candidates": [result.to_dict() for result in results],
    }

    if arguments.json_output:
        _write_json(payload)
    else:
        print(f"Scanned: {source_dir}")
        print(f"Files: {len(results)}")
        print(f"Recognized: {recognized}")
        print(f"Unrecognized: {len(results) - recognized}")
    return 0


def _restore(arguments: argparse.Namespace) -> int:
    source_dir = Path(arguments.source).expanduser().resolve()
    output_dir = Path(arguments.output).expanduser().resolve()
    conflict = ConflictStrategy(arguments.conflict)
    if conflict is ConflictStrategy.OVERWRITE and not arguments.confirm_overwrite:
        raise ValueError(
            "--conflict overwrite requires explicit confirmation; add --yes to continue"
        )
    candidates = Scanner().scan(
        ScanRequest(source_dir, excluded_dir=output_dir)
    )
    results = Detector().detect_many(candidates)
    items = [_recovery_item(source_dir, output_dir, result, conflict) for result in results]
    report = Restorer().restore(
        items,
        output_dir,
        conflict,
        source_dir=source_dir,
    )

    service = ReportService()
    if arguments.json_output:
        _write_json_from_report(report, service)
    else:
        _write_human_report(report, service)

    if report.failed_count:
        print(
            f"Restore completed with {report.failed_count} failed item(s).",
            file=sys.stderr,
        )
        return 1
    return 0


def _recovery_item(
    source_dir: Path,
    output_dir: Path,
    result: DetectionResult,
    conflict: ConflictStrategy,
) -> RecoveryItem:
    relative_path = result.candidate.source_path.relative_to(source_dir)
    if result.extension:
        extension = result.extension.lstrip(".")
        target_path = output_dir / relative_path.with_name(
            f"{relative_path.stem}.{extension}"
        )
        return RecoveryItem(
            source_path=result.candidate.source_path,
            target_path=target_path,
            conflict_strategy=conflict,
        )

    return RecoveryItem(
        source_path=result.candidate.source_path,
        target_path=output_dir / relative_path,
        conflict_strategy=conflict,
        status=FileStatus.UNRECOGNIZED,
        error=result.explanation,
    )


def _write_json(payload: dict[str, object]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _write_json_from_report(report: RecoveryReport, service: ReportService) -> None:
    print(service.render_json(report), end="")


def _write_human_report(report: RecoveryReport, service: ReportService) -> None:
    print(service.render_text(report), end="")


def _write_error(error: Exception) -> None:
    print(f"error: {error}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
