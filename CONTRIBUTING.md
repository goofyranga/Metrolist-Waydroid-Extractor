# Contributing to Metrolist Extractor

Contributions are welcome, especially storage compatibility fixes, artwork and metadata improvements, regression tests, and clearer diagnostics.

Before making substantial changes, open an issue to discuss the proposed approach. For smaller fixes, a focused pull request is fine.

## Development setup

Fork the repository, clone your fork and open a terminal in its root directory. Use Python 3.11 or newer on Linux, with FFmpeg and FFprobe available on your `PATH`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
metrolist-extract --version
```

There are no third-party Python runtime dependencies. A working Waydroid installation with Metrolist is needed for live integration testing, but not for the synthetic test suite. See the [README](README.md) for host and Waydroid requirements.

## Testing

Run the regression suite before submitting changes:

```bash
python -m unittest discover -s tests -v
```

The suite uses Python's standard `unittest` framework. Some audio and artwork tests are skipped if FFmpeg or FFprobe is unavailable. Include a regression test for each bug fix where practical, and report any skipped or failing tests.

Relevant test files:

- [`test_core.py`](tests/test_core.py) — audio export, metadata, artwork and legacy cache handling.
- [`test_storage.py`](tests/test_storage.py) — storage layouts, migrated manifests and compatibility.
- [`test_reliability.py`](tests/test_reliability.py) — preflight checks, interactive setup, repair and reporting.

For changes affecting Waydroid or storage discovery, also test with a real installation when possible:

```bash
metrolist-extract doctor
metrolist-extract list --no-online-metadata
metrolist-extract export --yes --dry-run --no-online-metadata
```

A dry run does not test remuxing or artwork embedding. Use a separate output directory and audio you have the right to copy when testing actual exports. Record the exact Metrolist version, storage layout and observed results; distinguish synthetic tests from live validation.

## Development guidelines

- Follow the existing Python style and keep changes compatible with Python 3.11+.
- Keep source app data read-only and preserve the original encoded audio through stream copy.
- Validate storage layouts and fragment ranges. Do not bypass integrity checks to make incomplete or conflicting downloads appear successful.
- Preserve existing storage backends and CLI behaviour unless a breaking change is intentional and documented.
- Keep terminal output concise and actionable; put detailed diagnostics in reports or verbose output.
- Preserve existing output files on failed repairs and clean up temporary files safely.
- Prefer small, deterministic fixtures over live network requests or private app data in automated tests.
- Avoid unnecessary dependencies and unrelated refactoring.

Read [Architecture](docs/ARCHITECTURE.md) before changing the extraction pipeline and [Compatibility](docs/COMPATIBILITY.md) before adding or modifying a storage adapter.

## Reporting bugs

Search existing GitHub issues before opening a new one. Include:

- Extractor, Metrolist and Waydroid versions, and your Linux distribution.
- The command used, steps to reproduce, expected behaviour and actual result.
- Relevant `doctor` output, error messages or a redacted JSON export report.
- For storage compatibility issues, the relevant schema-only SQL definitions or a sanitised manifest preserving offsets, lengths and structure.

Remove credentials, private paths, personal metadata and other identifying information from attachments. Do not upload full private app databases, copyrighted audio or account data. Synthetic reproductions are preferred.

## Submitting changes

1. Create a branch from the current default branch.
2. Make a focused change and add or update relevant tests.
3. Run the test suite and document any remaining limitations.
4. Update the README, architecture or compatibility notes if behaviour changes, and add a brief entry under `Unreleased` in [CHANGELOG.md](CHANGELOG.md) where appropriate.
5. Open a pull request describing the problem, the solution, testing performed and any unresolved issues.

Contributions are expected to be compatible with the project's [MIT License](LICENSE). Only submit material you have the right to contribute.
