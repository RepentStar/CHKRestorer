# CHKRestorer

CHKRestorer scans recovered `.CHK` fragments, identifies known file types, and
copies recognized files to a separate output directory. Source files are read
only and are never renamed or deleted. If the output directory is inside the
source directory, it is excluded from the scan.

## Setup

Use [uv](https://docs.astral.sh/uv/) for the project environment and lockfile:

```text
uv sync
uv run chkrestorer --help
uv run chkrestorer --language zh_CN --help
uv run test
```

The runtime dependencies are PySide6, filetype, and rich. PySide6 is required
for the desktop GUI; the CLI and services remain usable in headless setups.

English and Simplified Chinese are supported. The CLI accepts `--language en`
or `--language zh_CN`; `CHKRESTORER_LANG` can set the default language. The GUI
language selector saves the selected language for the next launch. JSON field
names, enum values, and paths remain stable across languages.

## CLI

Scan a directory recursively (both `.CHK` and `.chk` are accepted):

```text
uv run chkrestorer scan FOUND.000
uv run chkrestorer scan FOUND.000 --json
```

Restore recognized files into a separate directory:

```text
uv run chkrestorer restore FOUND.000 --output recovered
uv run chkrestorer restore FOUND.000 --output recovered --conflict rename
uv run chkrestorer restore FOUND.000 --output recovered --conflict overwrite --yes
```

The default conflict policy is `skip`. Use `overwrite` only when replacing an
existing target is intended; `--conflict overwrite` requires the explicit
`--yes` confirmation flag. Use `rename` to choose an automatic target name.
Unrecognized files stay in the source and are reported. Add `--json` for
machine-readable scan or restore output. Restore text output includes the full
per-file report; errors go to stderr.

## GUI

```text
uv run chkrestorer-gui
```

The GUI uses the same scanner, detector, and restoration services as the CLI.
Review detected files before restoring them, choose an independent output
directory, and use the HEX preview for manual review. The review panel has
filename, status, and detected type filters, plus a text-labelled type
distribution. Overwrite restores require an explicit confirmation dialog.
After each completed restore, the GUI saves nonclobbering JSON and text
reports in the platform application-data directory and shows their location.
Use the visible controls to open the output directory, report, or log, or to
export the text report.

## Windows release build

The initial release mode is a Nuitka standalone GUI build. Install the build
group and validate the command without starting a long compilation:

```text
uv sync --group build
uv run build-windows --dry-run
uv run build-windows
```

The output directory is `build/windows`. It contains the Nuitka standalone
`app.dist` directory (including `CHKRestorer.exe`), `release-metadata.json`, and
`README.txt` usage and changes information. A successful real build also
creates `CHKRestorer-<version>-windows.zip` beside that directory containing
the standalone directory, metadata, and instructions. The build
synchronizes `uv sync --group build` before invoking Nuitka; `--dry-run` only
prints the command and writes metadata, without syncing, compiling, or
archiving. Run `app.dist/CHKRestorer.exe` and keep the complete standalone
directory when distributing it.
