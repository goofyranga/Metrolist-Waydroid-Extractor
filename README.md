# Metrolist Extractor

![Version](https://img.shields.io/badge/version-0.8.1-blue)
![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Platform](https://img.shields.io/badge/platform-Linux%20%2F%20Waydroid-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

A command-line utility for exporting offline audio downloads from [Metrolist](https://github.com/MetrolistGroup/Metrolist) running in [Waydroid](https://waydro.id/) to standalone music files on Linux, with original audio quality, metadata and embedded cover artwork.

Metrolist Extractor reads existing downloads rather than downloading audio again. It uses FFmpeg stream copy to preserve the original encoded audio without additional quality loss.

> **Compatibility preview:** v0.8.1 supports the Metrolist v14 catalog and compatible legacy Media3 storage layouts. Coverage of every historical release and migration format is not yet guaranteed.

## Contents

- [Features](#features)
- [Compatibility](#compatibility)
- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
- [Command reference](#command-reference)
- [Audio formats and metadata](#audio-formats-and-metadata)
- [Configuration](#configuration)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)
- [Development and contributing](#development-and-contributing)
- [Release history](#release-history)
- [License and disclaimer](#license-and-disclaimer)

## Features

- **No audio re-encoding:** automatically detects the source codec and exports into a compatible container using FFmpeg.
- **Automatic storage detection:** supports the v14 download catalog, compatible legacy Media3 cache layouts and supported migrated span manifests.
- **Interactive setup:** choose the destination, existing-file policy, artwork requirements and metadata options, with advanced settings available on demand.
- **Artwork recovery:** tries alternate stored cover URLs, retries temporary network errors, converts incompatible images and verifies embedding. Optional video-thumbnail fallback is available.
- **Cover repair:** safely replace matching exports that lack artwork without overwriting files that already have covers.
- **Metadata enrichment:** prefers stored titles, artists, albums, years and genres, with optional online lookups and persistent metadata caches.
- **Parallel exports:** four concurrent jobs by default, with configurable concurrency and progress reporting.
- **Fail-safes:** checks dependencies, Waydroid access, output write permissions and estimated disk space; validates audio fragments and avoids publishing incomplete files.
- **Detailed diagnostics:** concise terminal output, optional verbose mode and timestamped JSON export reports.
- **Read-only source handling:** does not modify Metrolist's library or audio downloads.

## Compatibility

| Metrolist version / layout | Status |
| --- | --- |
| 14.1.0 | Catalog schema verified against upstream; fixture-tested; partial live Waydroid validation |
| 14.0.0–14.0.1 | Catalog schema verified against upstream; fixture-tested; live compatibility unverified |
| 13.7.0 and compatible 13.x | Legacy Media3 backend retained; per-release live testing incomplete |
| 12.x, 11.x and earlier | Best effort when the legacy schema and storage layout match; not individually verified |
| v13 → v14 migrated downloads | Whole-file and supported JSON span layouts; some conflicting or unknown manifests may be rejected |
| Native desktop, iOS or physical Android devices | Not supported by the current Waydroid-focused implementation |

The supported v14 schemas and historical compatibility information are based on upstream research documented for v0.8.1 in December 2026. See [Metrolist releases](https://github.com/MetrolistGroup/Metrolist/releases) for upstream version history.

Detection is based on storage schema rather than hardcoded version numbers. If an empty legacy scan suggests a stale database, the extractor can look for a unique alternate v14 catalog. It will not silently override an explicitly selected database or choose between multiple possible catalogs.

A previous live scan using v0.7.2 validated 721 of 745 offline catalog entries, including a library containing migrated downloads. This is evidence of partial live compatibility, not a guarantee of complete export coverage. The exact format of all upstream migration manifests and live behaviour of the v0.8.1 alternate-database fallback remain unverified.

## Requirements

- Linux with a working Waydroid installation and Metrolist installed inside it.
- Python 3.11 or newer.
- FFmpeg and FFprobe available on the host system's `PATH`.
- SQLite (`sqlite3`) available inside Waydroid for database snapshots.
- Permission to access the Android app's private data through `waydroid shell` (normally via `sudo`).
- Sufficient free disk space and an output filesystem that supports hard links, such as ext4.
- Internet access only for optional online metadata and artwork retrieval.

For Ubuntu, Zorin OS, Linux Mint and compatible Debian-based distributions:

```bash
sudo apt update
sudo apt install ffmpeg python3 python3-venv pipx
python3 --version
```

If the distribution provides Python older than 3.11, install a supported Python version before continuing. Install Waydroid separately using its [official documentation](https://docs.waydro.id/).

## Installation

Download or clone this repository, then open a terminal in its root directory (the directory containing `pyproject.toml` and `metrolist-extract`).

### Run directly (no package installation)

```bash
chmod +x metrolist-extract
./metrolist-extract --version
./metrolist-extract doctor
```

### Install globally for your user with pipx

```bash
pipx install .
pipx ensurepath
```

Restart your terminal if needed. You can now run `metrolist-extract` from any directory. To upgrade an existing installation from a newer project checkout:

```bash
pipx install . --force
```

To uninstall the pipx installation:

```bash
pipx uninstall metrolist-extractor
```

The Python package has no third-party runtime Python dependencies. Waydroid and FFmpeg are still required external tools.

## Usage

### 1. Prepare Metrolist

Start Waydroid, open Metrolist and ensure the tracks you intend to export have finished downloading for offline use. Streamed playback caches are not the intended input.

### 2. Check your setup

```bash
metrolist-extract doctor
```

If running from source instead, prefix the command with `./` (for example, `./metrolist-extract doctor`). The diagnostic command checks availability and prints the resolved storage paths. A sudo password prompt is normal when accessing private Android app files.

### 3. Start the interactive exporter

```bash
metrolist-extract
```

Or use `metrolist-extract export`. In an interactive terminal the extractor checks the setup and scans for complete downloads before opening its configuration wizard.

```text
Export setup (Enter = default)
Folder [~/Music/Metrolist]:
Existing files (1=skip / 2=repair covers / 3=overwrite) [1]:
Artwork (1=optional / 2=required / 3=off) [1]:
Allow video thumbnails as fallback [y/N]:
Online metadata (1=artist + album / 2=include genre (slow) / 3=off / 4=custom) [1]:
Advanced settings [y/N]:
Start export [Y/n]:
```

This is an illustrative wizard; prompts vary with selected options. Press Enter to accept the displayed default. The default interactive metadata preset omits genre searches because they can be slow on large libraries. Advanced settings expose parallel jobs, fail-fast behaviour, preview mode and verbose logging.

By default, exported files appear in a flat directory:

```text
~/Music/Metrolist/
├── Artist - Song Title.opus
├── Artist - Another Song.m4a
└── metrolist-report-YYYYMMDD-HHMMSS-ffffff.json
```

### Common tasks

```bash
# List complete downloads without online metadata lookups
metrolist-extract list --no-online-metadata

# Preview an export without writing audio
metrolist-extract export --yes --dry-run --no-online-metadata

# Export without the wizard (skip existing files, omit genre searches)
metrolist-extract export --yes --no-genre-lookup

# Export into a different folder
metrolist-extract export --yes --output ~/Music/Metrolist-New --no-genre-lookup

# Repair missing artwork; allow video thumbnails when album covers fail
metrolist-extract export --yes --repair-artwork --video-artwork --no-genre-lookup

# Require artwork for every exported track
metrolist-extract export --yes --require-artwork --no-genre-lookup

# Export with no online metadata or artwork requests
metrolist-extract export --yes --no-online-metadata --no-artwork

# Sequential export with detailed terminal output
metrolist-extract export --yes --jobs 1 --verbose --no-genre-lookup
```

Use `--yes` to bypass interactive questions and honour command-line flags directly. When stdin or stdout is not a terminal, explicit `export` commands also use noninteractive mode. Unlike the interactive default, unattended exports may perform genre lookups unless disabled.

### Repairing missing artwork

Repair mode checks for the expected filename and verifies the embedded Metrolist song ID before replacing an existing file. Files with a cover are skipped; files with no matching ID are not repaired. If artwork retrieval or embedding fails, the original file is preserved. New tracks can also be exported in repair mode.

Use the same destination and artist lookup options as your original export. Renamed or moved files are not searched recursively. Repair reconstructs the audio from Metrolist's offline cache and rewrites tags from current metadata; it is not an in-place tag editor. It cannot be combined with `--overwrite` or `--no-artwork`.

## Command reference

| Command | Description |
| --- | --- |
| `metrolist-extract` | Open the interactive export wizard in a terminal |
| `metrolist-extract doctor` | Diagnose tools and app storage locations |
| `metrolist-extract list` | List complete downloads and available metadata |
| `metrolist-extract export` | Export complete offline downloads |
| `metrolist-extract config show` | Display saved settings |
| `metrolist-extract config set KEY VALUE` | Save a setting |
| `metrolist-extract config unset KEY` | Restore a setting to its default |
| `metrolist-extract help` | Show the full command reference |
| `metrolist-extract help export` | Show export-specific options |
| `metrolist-extract --version` | Show the extractor version |

### Export options

| Option | Description |
| --- | --- |
| `-o`, `--output PATH` | Destination directory |
| `-j`, `--jobs N` | Concurrent export jobs (default: 4) |
| `--overwrite` | Replace existing matching filenames |
| `--repair-artwork` | Repair matching files that lack artwork |
| `--dry-run` | Preview filenames without writing audio |
| `--no-artwork` | Disable artwork retrieval and embedding |
| `--require-artwork` | Fail tracks if artwork cannot be embedded |
| `--video-artwork` | Allow video thumbnails as fallback covers |
| `--yes`, `--non-interactive` | Skip the wizard |
| `--verbose` | Show full scan and per-track details |
| `--fail-fast` | Stop scheduling new work after a track fails |
| `--report PATH` | Write a report to a new, specified JSON file |

### Metadata options (`list` and `export`)

| Option | Description |
| --- | --- |
| `--no-online-metadata` | Disable online artist, album and genre lookups |
| `--no-artist-lookup`, `--offline-artists` | Disable online artist lookup |
| `--no-album-lookup` | Disable online album lookup |
| `--no-genre-lookup` | Disable online genre lookup |
| `--offline-catalog` | Disable online album and genre lookups |
| `--refresh-artists` | Refresh unresolved artist lookups |
| `--refresh-catalog` | Refresh album and genre matches |
| `--artist-cache PATH`, `--catalog-cache PATH` | Override metadata cache locations |
| `--artist-workers N`, `--catalog-workers N` | Configure metadata lookup concurrency (defaults: 8 and 4) |

Disabling online metadata does not disable artwork retrieval. Combine it with `--no-artwork` for a local-only export of the cached audio and available stored tags.

## Audio formats and metadata

The extractor probes the actual codec and chooses the output extension automatically.

| Source codec | Output extension |
| --- | --- |
| Opus | `.opus` |
| Vorbis | `.ogg` |
| AAC / ALAC | `.m4a` |
| MP3 | `.mp3` |
| FLAC | `.flac` |
| Other stream-copy-compatible codecs | `.mka` |

FFmpeg uses audio stream copy (`-c:a copy`). Container bytes and tags may change, but the encoded audio is not re-encoded. This preserves the original downloaded quality; it does not convert lossy source audio into lossless audio.

Available title, artist, album, year, genre, Metrolist song ID and front-cover artwork are written using the appropriate container metadata mechanism. Missing values are not guaranteed to be recoverable. Stored Metrolist metadata and custom edits are preferred; optional public YouTube/YouTube Music and Apple catalog lookups fill gaps using exact IDs or scored title, artist and duration matching where available. Successful metadata lookups are cached between runs.

Artwork is optional by default. The extractor tries stored cover URLs and alternatives, retries transient failures, converts incompatible formats to JPEG when needed and checks embedding. Video-thumbnail fallback is opt-in because thumbnails may not be official covers. Internet access and remote-service availability affect artwork and online metadata results; locally embedded/source artwork is not separately extracted by this version.

## Configuration

Global options must appear **before** the subcommand. The default Android package is `com.metrolist.music`. Automatic discovery checks standard Android app-data roots and user profiles.

```bash
metrolist-extract --no-sudo doctor
metrolist-extract --waydroid /custom/bin/waydroid doctor
metrolist-extract --package example.metrolist.fork doctor
metrolist-extract --app-root /data/user/10/com.metrolist.music doctor
metrolist-extract --song-db /absolute/android/path/song.db list --no-online-metadata
```

Use `--no-sudo` only if your account already has the required access. Other global path options are `--database-dir`, `--download-dir`, `--exoplayer-db` and `--config-file`.

Save commonly used settings instead of repeating flags:

```bash
metrolist-extract config set output_dir "$HOME/Music/Metrolist"
metrolist-extract config set app_root /data/user/10/com.metrolist.music
metrolist-extract config show
metrolist-extract config unset app_root
```

Supported settings are `package`, `waydroid`, `use_sudo` (true/false), `app_root`, `database_dir`, `download_dir`, `song_db`, `exoplayer_db` and `output_dir`.

| Local data | Default location |
| --- | --- |
| Configuration | `~/.config/metrolist-extractor/config.toml` (respects `XDG_CONFIG_HOME`) |
| Artist lookup cache | `~/.cache/metrolist-extractor/artists.json` |
| Catalog lookup cache | `~/.cache/metrolist-extractor/catalog.json` |
| Export folder | `~/Music/Metrolist/` |
| Reports | `metrolist-report-*.json` in the export folder |

## How it works

1. Checks Waydroid access and required tools; discovers Metrolist's app-data paths.
2. Takes consistent SQLite snapshots using the Android-side SQLite backup command, including data in write-ahead logs where applicable.
3. Detects the storage backend: v14 `cached_audio` catalog entries marked `DOWNLOAD`, or legacy Media3 cache indexes and `.v3.exo` fragments.
4. Validates downloaded file sizes and contiguous fragment ranges; collapses duplicates only when the supported migrated layout and identical contents justify it. Rejects gaps, conflicting overlaps, missing data and incompatible layouts rather than guessing.
5. Resolves available metadata and, when enabled, retrieves and validates artwork.
6. Reconstructs audio when necessary, probes the codec, stream-copies it into a temporary output and verifies the required artwork representation.
7. Publishes completed files safely using atomic no-clobber hard links for new files or replacement for permitted existing files; records results and removes its own temporary files.

Legacy indexes without reliable length information use contiguous spans as a best-effort completeness check. This alone cannot prove that every byte is present. The extractor does not alter the source music library. Keep source downloads available during export, and avoid deleting or changing them while a scan is in progress.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| Waydroid not installed or unreachable | Run `waydroid status`, start Waydroid, open Metrolist and run `metrolist-extract doctor`. |
| Permission or sudo failure | Check `sudo waydroid shell -- true`; use the normal user account with sudo access. |
| No complete downloads found | Confirm Metrolist has finished offline downloads, run `doctor` and `list --no-online-metadata`, inspect database and layout diagnostics. An explicit stale `--song-db` override can prevent alternate catalog selection. |
| Cache span overlap, gap or size mismatch | The extractor rejected ambiguous or incomplete source data. Check the affected song's offline download; if necessary, redownload it within Metrolist and retry. |
| Slow scan or metadata lookup | Try `list --no-online-metadata` to isolate the scan; disable genre lookups or all online metadata as needed. |
| Missing cover artwork | Check internet access and the report; try `--repair-artwork --video-artwork` with `--yes`. Some covers may be unavailable. |
| Unknown artist or missing album | Enable online metadata, or use `--refresh-artists` / `--refresh-catalog`. A match is not always available. |
| FFmpeg or FFprobe missing | Install the distribution's FFmpeg package and rerun `doctor`. |
| Hard-link, disk-space or output permission error | Use a writable directory on a filesystem supporting hard links (e.g. ext4) with adequate free space. |
| Too many errors at once | Use `export --yes --jobs 1 --verbose --no-genre-lookup` to troubleshoot sequentially. |

### Reports and cancellation

Completed export runs produce a timestamped JSON report, including scan warnings, per-track outcomes, missing metadata, artwork failures, paths and counts. Zero-download scans also write a report unless in dry-run mode. Preview runs, early failures and hard kills may not produce reports. A preview does not test remuxing or artwork embedding, and may still perform metadata lookups unless disabled.

`Ctrl+C` stops scheduling new exports; active jobs may take time to finish safely. `--fail-fast` also stops scheduling after a failure rather than forcibly terminating active jobs. Waydroid command timeouts help identify unresponsive operations.

When reporting a bug, include the extractor version, Metrolist version, Linux distribution, Waydroid version, relevant `doctor` output, command used and a redacted report or error excerpt. Reports may contain music titles, song IDs and private local paths. Do not upload credentials, full private app databases or music files just to diagnose an issue. Schema-only database definitions are useful for unsupported layouts.

## Development and contributing

Contributions are welcome, particularly compatibility fixtures from older Metrolist releases, migration-layout fixes, artwork reliability improvements and regression tests.

```text
metrolist-extractor/
├── metrolist-extract           # Source launcher
├── pyproject.toml               # Package metadata and CLI entry point
├── src/metrolist_extractor/
│   ├── cli.py                   # CLI, wizard, diagnostics and reports
│   ├── config.py                # Persistent settings
│   ├── core.py                  # Bridge, metadata and export logic
│   └── storage.py               # Storage compatibility adapters
├── tests/                      # Regression and compatibility tests
├── README.md
└── LICENSE
```

Run the test suite locally:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests -v
```

The v0.8.1 release was reported with 61 passing automated tests. The suite covers synthetic database/audio fixtures, compatibility, artwork recovery and failure handling; it is not a substitute for testing a real Waydroid installation. Known SQLite connection-cleanup warnings may appear.

When adding a storage layout, keep source reads non-destructive, prefer validated fixtures and avoid weakening integrity checks. Submit focused changes with tests and document any compatibility limitations.

### Upstream references

- [Metrolist source and releases](https://github.com/MetrolistGroup/Metrolist)
- [v14.1.0 audio cache design](https://github.com/MetrolistGroup/Metrolist/blob/v14.1.0/docs/audio-cache.md)
- [v14.1.0 cached audio entity](https://github.com/MetrolistGroup/Metrolist/blob/v14.1.0/shared/src/commonMain/kotlin/com/metrolist/shared/db/entities/CachedAudioEntity.kt)
- [v14.0.1 cached audio entity](https://github.com/MetrolistGroup/Metrolist/blob/v14.0.1/shared/src/commonMain/kotlin/com/metrolist/shared/db/entities/CachedAudioEntity.kt)
- [v14.0.0 cached audio entity](https://github.com/MetrolistGroup/Metrolist/blob/v14.0.0/shared/src/commonMain/kotlin/com/metrolist/shared/db/entities/CachedAudioEntity.kt)
- [Waydroid documentation](https://docs.waydro.id/)
- [FFmpeg documentation](https://ffmpeg.org/documentation.html)

## Release history

| Extractor version | Highlights |
| --- | --- |
| 0.8.1 | Compact wizard, scan-before-setup, alternate catalog detection and concise diagnostics |
| 0.8.0 | Interactive exports, artwork recovery and repair, dependency checks and JSON reports |
| 0.7.3 | Identical duplicate-span handling, metadata progress and cancellation improvements |
| 0.7.2 | Batched manifest reads, file indexing, scan progress and command timeouts |
| 0.7.1 | Fixed migrated-manifest subprocess `fileno` error |
| 0.7.0 | v14 catalog adapter with legacy compatibility and stronger integrity checks |
| 0.6.0 | Improved terminal interface and online album matching |
| 0.5.x | Genre/album lookups, metadata caches, parallel export and independent lookup flags |
| 0.4.x | Artist and album relationship recovery and online artist fallback |
| 0.3.0 | Codec-aware export and container-specific artwork embedding |
| 0.2.0 | Artwork support, configurable paths and diagnostics |
| 0.1.x | Initial legacy offline-cache extraction and Waydroid command fixes |

## License and disclaimer

Copyright (c) 2026 Cooper Shaw. Distributed under the [MIT License](LICENSE).

Metrolist Extractor is an independent, unofficial project and is not affiliated with Metrolist, Waydroid, YouTube or Apple. Those projects and services retain their respective licenses and terms.

Only export audio you are legally entitled to copy. Respect copyright law, applicable service terms and the rights of artists and other copyright holders. The extractor does not download audio from streaming URLs and is intended for existing offline files; permission to listen offline does not necessarily grant permission to export or redistribute them. The software is provided as is, without warranty. Back up valuable files before using overwrite or repair modes.
