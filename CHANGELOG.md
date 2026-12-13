# Changelog

Notable changes to Metrolist Extractor are documented here, newest first.
Version numbers refer to the extractor, not the upstream Metrolist application.

This history follows the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format. Historical release dates are omitted because they have not been verified. The earliest documented release is 0.1.1.

## [Unreleased]

## [0.8.1] — Compact setup and storage diagnostics

### Added
- Alternate database discovery when the default database has no v14 catalog and the legacy scan returns no downloads. Only a unique matching catalog is selected; explicit database overrides are respected.
- Improved diagnostics for empty scans, selected database paths and alternate catalog candidates.
- `--verbose` for detailed scan warnings and per-track export output.

### Changed
- Scan and validate downloads before opening the export wizard; stop early if no complete downloads are found.
- Replace the lengthy wizard with compact prompts, metadata presets and optional advanced settings.
- Reduce progress output and summarize repeated warnings while retaining full details in JSON reports.

### Known limitations
- Alternate database recovery has been fixture-tested but not confirmed on a live installation.

## [0.8.0] — Interactive exports and artwork recovery

### Added
- Interactive export wizard with destination, existing-file policy, artwork requirements, metadata options, concurrency and preview settings.
- `--yes` / `--non-interactive` for unattended exports.
- `--repair-artwork` to repair matching exports without covers; verifies the embedded Metrolist song ID and preserves the original file if repair fails.
- `--video-artwork` to opt into song/video thumbnail fallbacks.
- Timestamped JSON export reports and a `--report` path override.
- `--fail-fast` to stop scheduling new exports after a track fails.
- Preflight checks for Waydroid access, required tools, destination write permissions and estimated disk space.

### Changed
- Improve artwork retrieval with alternate stored URLs, network retries, image validation and JPEG conversion for incompatible images.
- Disable genre lookups by default in the interactive wizard.
- Publish new files using atomic no-clobber hard links.
- Improve cancellation by stopping new work and allowing active jobs to finish safely.

### Known limitations
- Artwork repair matches generated filenames and song IDs; manually renamed or moved exports are not searched recursively.
- New-file publication requires a filesystem supporting hard links.

## [0.7.3] — Duplicate spans and metadata progress

### Fixed
- Collapse identical duplicate migrated spans, using SHA-256 verification when paths differ. Conflicting overlaps, gaps and incorrect lengths remain rejected.

### Changed
- Display progress during artist and catalog lookups.
- Cancel queued metadata requests on interruption; active requests may continue until their network timeout.

## [0.7.2] — Faster Waydroid scanning

### Added
- Scan-stage progress and counters, including migrated manifest reads.
- Waydroid command timeouts: 60 seconds for ordinary commands and 120 seconds for audio copies.

### Changed
- Index Android file sizes once instead of issuing individual size queries for every track.
- Batch-read up to 32 migrated manifests per Waydroid command, with individual-read fallback when necessary.

## [0.7.1] — Migrated manifest read fix

### Fixed
- Resolve the `fileno` error during migrated manifest reads by capturing subprocess output through a pipe and checking the returned length.

### Added
- Regression tests exercising actual subprocess reads.

## [0.7.0] — Metrolist v14 compatibility preview

### Added
- Storage adapters for the Metrolist v14 KMP download catalog and legacy Media3 cache layouts, selected automatically from database schemas.
- Support for migrated JSON span manifests matching the recognized format.
- Validation of legacy request completion, known lengths and copied audio sizes.

### Changed
- Respect v14 download ownership, catalog metadata, file sizes and custom metadata edits.
- Isolate damaged tracks rather than aborting the entire scan.
- Remove the unnecessary Media3 database requirement for v14 storage.
- Clarify the existing Python 3.11+ requirement.

### Known limitations
- Support for all historical Metrolist releases and real-world migration formats remains unverified.

## [0.6.0] — Terminal interface and album matching

### Added
- `help` and `help <command>` for complete and command-specific CLI help.
- Colour output in compatible terminals while keeping redirected output clean.
- Per-track export details including title, artist, album, genre, year, song ID and artwork status.
- Scored YouTube Music song-search fallback for missing album information.

### Changed
- Reorganize diagnostic, list, lookup, export and summary output into clearer sections.
- Require typed album relationships and strong title/artist agreement for album matching.

## [0.5.3] — Independent metadata controls

### Added
- Independent `--no-artist-lookup`, `--no-album-lookup` and `--no-genre-lookup` options.
- `--no-online-metadata` to disable all online metadata searches.

### Changed
- Preserve cached metadata fields when only selected lookup types are enabled.
- Retain compatibility with `--offline-artists` and `--offline-catalog`.

## [0.5.2] — YouTube Music album recovery

### Added
- Album recovery from YouTube Music using the exact Metrolist/YouTube video ID and typed album relationships.
- Artist and release-year recovery when available alongside album information.

### Fixed
- Treat placeholder values such as `Unknown Album` and `Unknown Genre` as missing metadata.
- Report album and genre counts that remain unresolved after lookups.

## [0.5.1] — Parallel exports

### Added
- Concurrent export workers, with four jobs by default and configurable `--jobs N`.
- Independent temporary files for concurrent workers before atomic completion.
- Shared artwork downloads for tracks using the same cover.

## [0.5.0] — Genre and catalog enrichment

### Added
- Genre tagging without audio re-encoding, including local recognition-history metadata when available.
- Scored Apple music catalog lookups for missing genres and albums, using title, artist and duration.
- Persistent catalog lookup cache with refresh, offline, worker and cache-path options.
- Genre information in `list` output.

## [0.4.1] — Album relationship recovery

### Fixed
- Resolve missing albums through Metrolist's `song_album_map` and `album` tables, with recognition-history and speed-dial fallbacks.
- Recover missing album year and artwork from the album catalog.

### Changed
- Display resolved album information in `list` output.

## [0.4.0] — Artist metadata recovery

### Fixed
- Improve artist coverage for downloads without persisted song-artist relationships.
- Add album-sibling, recognition-history and speed-dial metadata fallbacks.

### Added
- Public YouTube author metadata fallback for unresolved artists, removing generated `- Topic` suffixes.
- Concurrent artist lookups and persistent caching of successful matches.
- `--offline-artists`, `--refresh-artists`, `--artist-cache` and `--artist-workers`.

## [0.3.0] — Codec-aware audio exports

### Added
- Automatic codec detection and compatible output selection for Opus, Vorbis, AAC, ALAC, MP3 and FLAC, with Matroska audio fallback.
- Container-specific artwork embedding and verification for Ogg, MP4/M4A, MP3, FLAC and Matroska.
- Per-track reporting of detected codecs and selected extensions.

### Fixed
- Combine `sorted_song_artist_map` and `song_artist_map`, preserving artist order and removing duplicates.
- Fall back to `album_artist_map` when direct artist relationships are missing.

## [0.2.0] — Artwork and configurable storage discovery

### Added
- Automatic album artwork retrieval, embedding and verification.
- Discovery of standard, compatibility and multi-user Android app-data roots.
- Package, storage path and Waydroid executable overrides, plus persistent configuration commands.
- Resolved path diagnostics in `doctor` and artwork availability in `list`.
- `--no-artwork` and `--require-artwork` export policies.

## [0.1.1] — Waydroid command forwarding fix

### Fixed
- Forward Android shell commands after Waydroid's `--` option boundary so options such as `find -type` and `find -printf` are not interpreted as Waydroid arguments.
