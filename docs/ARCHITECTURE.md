# Architecture

Technical design of Metrolist Extractor **v0.8.1**. This document describes the current implementation, its invariants and its limitations. For installation and everyday usage, see the [README](../README.md).

## 1. Design goals

Metrolist Extractor is a Python command-line application that exports existing offline audio from Metrolist inside Waydroid. It uses the Python standard library, Android-side command-line utilities, FFmpeg and FFprobe; there are no third-party Python runtime dependencies.

The design separates storage discovery and validation from metadata enrichment and file export. Both supported storage backends produce the same internal track representation, allowing them to share the export pipeline.

Core principles:

- Preserve the encoded audio through stream copy, rather than transcoding it.
- Read existing offline downloads without changing Metrolist's library.
- Select a storage backend from the database schema, not an assumed app version.
- Reject ambiguous, incomplete or conflicting audio fragments instead of guessing.
- Keep online metadata and artwork optional and isolate recoverable per-track failures.
- Publish completed files without accidentally overwriting existing files.

## 2. Project structure

```text
metrolist-extractor/
├── metrolist-extract
├── pyproject.toml
├── src/metrolist_extractor/
│   ├── __init__.py
│   ├── cli.py
│   ├── config.py
│   ├── core.py
│   └── storage.py
└── tests/
    ├── test_core.py
    ├── test_storage.py
    └── test_reliability.py
```

| Component | Responsibility |
| --- | --- |
| [`metrolist-extract`](../metrolist-extract) | Source-tree launcher. |
| [`pyproject.toml`](../pyproject.toml) | Package metadata, Python requirement and installed CLI entry point. |
| [`cli.py`](../src/metrolist_extractor/cli.py) | Argument parsing, preflight, interactive setup, scheduling, progress and reports. |
| [`config.py`](../src/metrolist_extractor/config.py) | TOML settings, defaults and CLI overrides. |
| [`core.py`](../src/metrolist_extractor/core.py) | Android bridge, data models, scan orchestration, metadata, artwork and audio export. |
| [`storage.py`](../src/metrolist_extractor/storage.py) | Schema detection, legacy indexes, v14 catalog, manifest parsing and span validation. |

The installed command and source launcher both enter `cli.main()`. The storage module imports shared models and helpers from `core.py`; the core imports storage functions locally where needed. This is a functional adapter boundary, not a formal plug-in interface.

## 3. Execution pipeline

```mermaid
flowchart TD
    A[CLI and configuration] --> B[Preflight and path discovery]
    B --> C[SQLite snapshot]
    C --> D{cached_audio table?}
    D -->|Yes| E[v14 catalog adapter]
    D -->|No| F[Legacy Media3 adapter]
    F -->|Empty and auto-discovered DB| G[Inspect alternate databases]
    G -->|Unique v14 catalog| E
    E --> H[Validated tracks]
    F -->|Valid tracks| H
    H --> I[Interactive setup or CLI options]
    I --> J[Optional metadata enrichment]
    J --> K{Dry run?}
    K -->|Yes| L[Preview]
    K -->|No| M[Parallel per-track export]
    M --> N[Reconstruct and probe audio]
    N --> O[Existing-file policy and artwork]
    O --> P[FFmpeg stream copy to partial file]
    P --> Q[Verify requested artwork and publish]
    Q --> R[Results and JSON report]
```

This diagram shows the export path; discovery failures, empty results and per-track errors have separate exits. `doctor` diagnoses the environment and paths, while `list` scans and optionally enriches tracks without exporting audio.

The CLI scans before opening the wizard, so an empty library or unusable environment does not lead to unnecessary setup questions. Interactive selections update the same argument namespace used for unattended exports.

## 4. Shared data model

| Model | Purpose |
| --- | --- |
| `MetrolistPaths` | Resolved Android app root, database paths and download directory; records whether the song database was auto-selected. |
| `CacheSpan` | Cache ID, byte offset, timestamp, byte count and remote file path. |
| `Track` | Song ID, title, artist list, album, year, duration, genre, cover URLs and ordered audio spans. Includes metadata provenance fields. |
| `AudioFormat` | Source codec, output extension, FFmpeg muxer and artwork representation. |
| `Artwork` | Image bytes, MIME type and source URL. |
| `ExportResult` | Published path, codec, container, artwork status and optional artwork warning/source. |

A single complete audio file is represented as one span starting at byte zero. Fragmented audio is represented as multiple spans, ordered by offset. `Track.complete_size` sums their sizes. The stable external identity is `song_id`; a cache ID is a storage-local identifier (synthetic for v14 rows), not a durable song identity.

## 5. Waydroid bridge and database access

`AndroidBridge` centralises host-to-Android command execution. It normally uses `sudo waydroid shell --`, omitting sudo when configured or already running as root. The `--` separator prevents Waydroid's CLI from interpreting Android command options.

Preflight verifies that Waydroid (and sudo when needed) exists and that an Android `true` command succeeds. Exports also require FFmpeg and FFprobe. The Android-side `sqlite3` utility is required for snapshots; a missing utility is surfaced during the snapshot operation rather than by the export preflight itself.

Path discovery checks the default package `com.metrolist.music` under `/data/user/0/`, `/data/data/` and discovered Android user profiles. Explicit app-root and database/download overrides are supported. The default song database is `databases/song.db`; legacy discovery also looks for `databases/exoplayer_internal.db` and `files/download`.

### Consistent snapshots

`AndroidBridge.snapshot_database()` uses SQLite's `.backup` command inside Android, copies the resulting database to a host workspace and removes the remote temporary backup in a `finally` block. This avoids relying on a raw copy of an active database with potentially uncheckpointed WAL data. All metadata queries operate on host snapshots.

Audio is copied through binary subprocess output, not decoded as text. Typical Waydroid command and manifest-read timeouts are 60 seconds; individual remote copies have a 120-second timeout. `BridgeTimeout` distinguishes stalled bridge operations from ordinary invalid-track errors.

The app library is not modified, but temporary backups are written under `/data/local/tmp/` and local temporary files are created. The database snapshot does not freeze the audio cache: changes during export remain possible.

## 6. Storage backends

`Extractor.scan()` coordinates discovery and normalises the result into `Track` objects. `storage.py` handles backend-specific interpretation of the snapshots and files.

### 6.1 Legacy Media3

The legacy backend reads Media3 cache files named:

```text
<cache_id>.<offset>.<timestamp>.v3.exo
```

The scanner obtains file sizes and paths, identifies the cache UID where available and resolves the corresponding SQLite content index. Index entries associate numeric cache IDs with cache keys. When the `ExoPlayerDownloads` table exists, the adapter requires a completed download request (`state = 3`) and uses its ID to associate audio with the song database.

`legacy_mapping()` groups files by cache ID and validates their byte ranges. Expected length is read from the Media3 `exo_len` content metadata when possible, otherwise from the request's content length or downloaded byte count. A known length must match the sum of spans.

The default download directory is checked first. When a download index exists, the scanner can also inspect `files/exoplayer`; that secondary cache requires a UID. Tracks from multiple scanned directories are deduplicated by song ID.

Older indexes may not contain download requests or reliable total lengths. In that case, contiguous spans are a best-effort completeness signal, not proof that the full audio was downloaded. Such layouts cannot provide the same download classification and completeness guarantees as the v14 backend.

### 6.2 Metrolist v14 catalog

The presence of `cached_audio` selects the Kotlin Multiplatform catalog adapter. `kmp_spans()` checks for recognised song identifier, file path and download classification columns, then enumerates offline rows. Official v14 schemas use `kind = DOWNLOAD`; playback `CACHE` rows are excluded. Normalised column aliases support additional compatible layouts, but do not imply that those layouts have all been verified.

A catalog path must resolve to one non-empty file under the app root or configured download directory, including the Android user-zero alias where applicable. Absolute and relative paths and local `file://` URLs are supported. External paths, ambiguous matches, traversal components and Android `content:` URIs are rejected. These are lexical path checks, not a symlink-proof filesystem sandbox.

Whole-file downloads must match a positive catalog size. Migrated manifest entries go through the validation described below. Only successfully validated song IDs enter the mapping; repeated valid IDs are skipped.

`load_tracks()` joins the mapping with stored song metadata, and `enrich_kmp_tracks()` fills gaps from the catalog. The shared loader currently requires a `song` table with `id` and `title` columns even when the catalog supplies additional metadata.

### 6.3 Migrated manifests

Supported migrated sources are treated as JSON manifests when identified by the recognised suffix or legacy-audio path. The reader accepts a list of span objects or an object containing a supported span-list field (`spans`, `segments` or `files`). Field aliases are normalised for compatible layouts.

Each span must resolve to a unique file with a matching declared length and non-negative byte offset. `deduplicate_manifest_spans()` collapses duplicate ranges only when they reference the same path or their copied bytes have matching SHA-256 digests. Conflicting same-range files are rejected.

`validate_spans()` sorts the remaining spans and enforces these invariants:

1. The first offset is zero and every span has a positive size.
2. Each subsequent offset equals the end of the preceding span.
3. No gaps or overlaps remain.
4. The catalog’s expected length, or the manifest’s declared total when the catalog length is unavailable, matches the reconstructed byte count.

The fourth check is performed by the manifest adapter, not the shared span validator. Partial overlaps are not trimmed, and conflicting duplicates are not resolved by timestamp or arbitrary choice. The manifest aliases are partly exploratory; not every upstream migration format has been verified.

### 6.4 Alternate catalog recovery

If the selected database has no `cached_audio` table and the legacy scan returns no valid tracks, the scanner may inspect sibling `.db`, `.sqlite` and `.sqlite3` databases. It takes snapshots and uses a candidate only if exactly one contains the catalog table. Explicitly selected song databases are never overridden. Multiple candidates are reported rather than guessed at.

This v0.8.1 fallback addresses stale databases left after migration. It does not run after a non-empty legacy scan or automatically recover from every invalid v14 schema.

### 6.5 Scan performance

`ScanBridge` maintains a per-scan inventory of file sizes instead of executing separate `test` and `stat` calls for every catalog path. Small manifests (up to 4 MiB each) are prefetched in batches of up to 32 using an Android tar stream. Only expected regular-file members of matching size are read; the archive is not extracted to disk. Individual binary reads remain a fallback if batching fails.

The inventory is not reused during export. Remote audio is read again, with actual copied sizes checked against the validated spans. This reduces scan latency but does not detect every possible same-size source modification.

## 7. Metadata enrichment

The local song database is the primary source for titles, artists, albums, dates and artwork URLs. The loader uses song/album relationships and auxiliary metadata tables, preferring custom title and artist edits when available. Catalog metadata fills missing values and can provide alternate artwork URLs.

After scanning, optional enrichment runs before audio export:

| Missing field | Lookup strategy |
| --- | --- |
| Artist | YouTube oEmbed by song ID. |
| Album | YouTube Music by song ID, then search, with Apple catalog fallback when appropriate. |
| Genre | Apple catalog search using available artist/title and matching information. |
| Year | Available stored year or YouTube Music album metadata. |

Catalog matching uses identifying information such as title, artist and duration; these are heuristic matches, not guaranteed identities. Missing artists display as `Unknown Artist`. Online enrichment is intended to fill gaps rather than replace useful local tags.

Artist and catalog results are cached locally in separate JSON files. Lookup stages use their own worker pools (defaults: eight artist workers and four catalog workers). Genre lookup is disabled in the default interactive preset because it can be expensive for large libraries. The explicit unattended mode has different defaults; CLI options control the requested lookups.

Remote metadata providers can change their response schemas, throttle requests or return incorrect matches. The application does not download audio from these services.

## 8. Artwork pipeline

`Extractor.get_artwork()` tries the primary stored cover URL, alternate stored URLs and, when enabled, YouTube video thumbnails for recognised video IDs. It attempts a larger thumbnail variant where the URL supports it, followed by the original.

Downloads are bounded to 1,500,000 bytes. The downloader retries selected transient failures once per candidate and recognises JPEG, PNG, GIF and WebP signatures. FFmpeg validates JPEG/PNG images and converts GIF/WebP to JPEG when required. This affects the cover image only, not the audio stream.

The shared extractor caches artwork and artwork-fetch errors by URL for the current run. A lock and per-URL event coordinate workers so that concurrent requests for the same URL can reuse a single result.

Cover embedding depends on the audio container:

| Codec | Extension | Artwork representation |
| --- | --- | --- |
| Opus | `.opus` | `METADATA_BLOCK_PICTURE` comment |
| Vorbis | `.ogg` | `METADATA_BLOCK_PICTURE` comment |
| AAC / ALAC | `.m4a` | Attached picture |
| MP3 | `.mp3` | Attached picture (ID3v2.3) |
| FLAC | `.flac` | Attached picture |
| Other compatible codecs | `.mka` | Matroska attachment |

The remuxer verifies the expected artwork representation before publishing. Verification checks the presence of the relevant comment or stream/attachment, not visual correctness in every player. If artwork is optional and embedding fails, it retries the audio export without the cover and records the warning. Required-artwork exports and existing-file repairs fail rather than publish a coverless replacement.

Video thumbnails are not necessarily official album art. Existing embedded/source-local covers are not separately recovered in this version. Disabling online metadata does not disable artwork downloads.

## 9. Audio reconstruction and publication

`Extractor.export_track()` performs the following operations per track:

1. Revalidate spans and copy them sequentially into a host temporary `source.media` file. Check the byte count of each copy.
2. Probe the audio codec with FFprobe and select the matching `AudioFormat`.
3. Construct a sanitised `Artist - Title.ext` filename and evaluate the existing-file policy.
4. Resolve artwork if requested, then invoke FFmpeg using `-map 0:a:0 -c:a copy` and the selected muxer.
5. Write tags for title, artist, available album/year/genre and a `Metrolist song ID: ...` comment. Verify artwork when included.
6. Publish the completed output and clean up temporary files.

Stream copy preserves the encoded audio, not the exact source container bytes. It does not convert lossy audio to lossless audio, and the exporter does not perform a full decoded-audio integrity or perceptual-quality test. FFmpeg remuxing has a 180-second timeout.

### Existing-file policies

| Policy | Behaviour |
| --- | --- |
| Skip | Keep a matching output filename; no replacement. |
| Overwrite | Replace a matching filename after a successful remux. |
| Repair artwork | Inspect the existing song ID and cover representation; rebuild only matching files missing a cover. New songs can still be exported. |

Repair reads the embedded song ID rather than relying on the filename alone. It requires successful artwork embedding and rechecks the existing file's inode, size and modification time before replacement. This is a guard against ordinary concurrent changes, not a transactional lock. Repair reconstructs audio and tags from the current Metrolist download, not an in-place tag edit. Renamed files are not discovered recursively.

### Safe publication

The muxer writes a uniquely named hidden `.partial` file in the output directory. New outputs are published with `os.link()` to prevent clobbering an existing filename, including collisions between workers. Permitted replacements use `os.replace()`. The partial path is removed in a `finally` block.

Hard-link support is required for new-file publication. Same-directory staging makes publication atomic at the filesystem namespace level, but no explicit `fsync` durability guarantee is implemented. A forced kill or power failure can leave temporary files. Filename collisions are skipped or replaced according to policy, not automatically disambiguated with song IDs.

## 10. Concurrency, failure handling and diagnostics

The CLI schedules exports through a bounded `ThreadPoolExecutor` (four jobs by default). Only a limited number of futures are outstanding; more work is submitted as jobs complete. Each job has its own reconstruction workspace, while the bridge and artwork cache are shared. Reports and progress are assembled by the coordinating thread.

Preflight failures abort before export. Invalid cache entries produce scan warnings, while per-track failures generally allow independent tracks to continue. `--fail-fast` stops scheduling new tracks after a failure is observed; Ctrl+C during export similarly stops scheduling, cancels queued futures where possible and waits for running jobs. Neither guarantees immediate termination of active subprocesses.

Before a normal export, the CLI checks destination writability, estimates free space against total source bytes before skips and tests the report directory. The space estimate is advisory and does not fully account for temporary reconstruction files or artwork.

The terminal limits repeated warnings and failure messages by default; verbose mode exposes additional detail. JSON reports use exclusive creation and record validated counts, scan warnings, per-track statuses, artwork warnings, missing metadata, failures and unprocessed counts. Entries recorded during cancellation may contain fewer fields. Zero-download scans also produce a report unless preview mode was selected. Early errors, previews and hard kills may not produce a report; reports are not continuously checkpointed.

Normal export exit codes are `0` for no per-track failures, `1` for failures and `130` for an interrupted export. A successful exit does not mean every catalog entry passed validation or every requested optional cover was available.

Reports may contain song titles, identifiers and local paths. Redact them before publishing diagnostic material. Do not share full private app databases or copyrighted audio for routine debugging.

## 11. Configuration boundary

`config.py` loads a `[metrolist]` TOML table into `Settings`. The default file is `~/.config/metrolist-extractor/config.toml`, respecting `XDG_CONFIG_HOME`. Explicit global CLI overrides take precedence over saved settings. The output directory is selected separately from the export argument, saved setting or `~/Music/Metrolist/`, in that order, and may be changed in the wizard.

Persistent settings cover bridge selection, sudo, Android package and storage paths, and the default destination. Export policies, lookup choices and concurrency are primarily per-run options. The interactive wizard is not a separate persistent profile system.

## 12. Testing and extension points

The regression suite uses synthetic SQLite databases, fake/mocked bridge operations, manifest fixtures and audio/artwork tests. It is intended to validate storage contracts, metadata handling, stream-copy output and safety behaviour without requiring a live Android container for every test.

Run from the repository root:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

When adding support for another storage layout, keep the `Track`/`CacheSpan` contract and shared export pipeline intact. Add a schema-specific fixture with positive and negative cases: missing files, ambiguous paths, partial downloads, gaps, duplicate ranges, conflicting fragments and wrong total sizes. Test real installations separately from synthetic fixtures. Do not weaken validation merely to improve the number of detected tracks.

For new metadata providers or container formats, keep enrichment optional, avoid replacing existing meaningful tags, and test the resulting cover representation and audio stream copy. Preserve existing-file and cancellation semantics when changing scheduling or publication.

### Current limitations

- Backward compatibility is schema-dependent; not every historical Metrolist release or migration format is verified.
- Alternate catalog recovery is deliberately conservative and is not a general database-discovery engine.
- Source audio and database snapshots are not captured in one atomic transaction.
- Missing total lengths in older Media3 indexes limit completeness checks.
- Artwork and metadata availability depend on external services; matching and cover verification have limits.
- Native desktop, iOS, physical Android devices and Android content-provider URIs are outside the current Waydroid backend.

These are current implementation boundaries, not promises of future support. For version-specific evidence and upstream schema references, see [COMPATIBILITY.md](../COMPATIBILITY.md).
