# Compatibility

Storage and platform compatibility for Metrolist Extractor **v0.8.1**. This document records supported layouts, verification evidence and outstanding compatibility work. See the [README](../README.md) for installation and usage, and [Architecture](ARCHITECTURE.md) for implementation details.

> Compatibility is determined by database schema and storage layout, not by the Metrolist version number alone. Support for all historical releases is not guaranteed.

## Metrolist releases

| Metrolist release / family | Storage backend | Verification status |
| --- | --- | --- |
| 14.1.0 | v14 `cached_audio` catalog | Upstream schema verification recorded; synthetic fixtures pass; partial live validation of the v14 storage family |
| 14.0.0–14.0.1 | v14 `cached_audio` catalog | Upstream schema verification recorded; synthetic fixtures pass; no release-specific live tests recorded |
| 13.7.0 | Legacy Media3 | Legacy layout documented in prior upstream research; regression tests pass; release-specific live testing incomplete |
| Other 13.x releases | Legacy Media3, where compatible | Best effort; not individually verified |
| 12.x, 11.x and earlier | Legacy Media3, where compatible | Best effort only; historical schemas and layouts have not been exhaustively audited |
| v13 → v14 migrated library | v14 catalog with whole files or supported span manifests | Synthetic fixtures and partial live scanning; conflicting or unsupported manifests may be rejected |

This matrix uses the upstream research recorded in the original v0.8.1 compatibility notes, dated 13 December 2026. Those notes identified v14.1.0 as the latest stable release at the time. Upstream links have not been independently rechecked for this documentation revision. No claim is made about later releases.

### Platform support

| Environment | Status |
| --- | --- |
| Linux with Android Metrolist running in Waydroid | Target environment |
| Native Linux or other desktop Metrolist clients | Not implemented |
| Physical Android devices / ADB | No supported transport backend |
| iOS | Not implemented |
| Windows / macOS hosts | Not supported by the current Waydroid-focused implementation |

A supported storage layout does not remove the host requirements: Python 3.11+, FFmpeg, FFprobe, Android-side SQLite, sufficient privileges and a writable output filesystem supporting hard links.

## Storage layouts

### v14 catalog

The presence of `cached_audio` in the selected song database selects the v14 adapter, even if older Media3 files remain after an upgrade.

- The recorded official v14 schema uses `kind=DOWNLOAD` for deliberate downloads; `CACHE` entries are excluded. The adapter also recognises some alternative column names and download indicators as best-effort compatibility measures.
- Whole-file entries require a positive declared length matching the actual file size.
- Audio paths must resolve unambiguously within the app-data root or explicitly configured download directory. Android `content:` URIs are not supported.
- Missing, ambiguous, empty or inconsistent sources are rejected. An unrecognised catalog schema is reported rather than treated as a legacy database.

These checks validate the expected file layout and length; they are not a cryptographic guarantee that every source file contains undamaged audio.

### Legacy Media3

The legacy adapter maps cache IDs to songs through the SQLite cache index and reconstructs ordered `.v3.exo` spans. Where an `ExoPlayerDownloads` table exists, requests must have completed state `3`. Known content length (`exo_len`) or request length / downloaded byte count is used to validate the reconstructed size when available.

Older layouts may lack reliable length or request-state information. In those cases, contiguous spans starting at zero are a best-effort check, not proof that a full offline download exists. Legacy cache folders and index schemas must match the adapter's expectations.

### Migrated downloads

The v14 adapter recognises JSON span manifests (including supported files under `legacy-audio`). It accepts a list of entries or supported object wrappers containing spans, with recognised path, offset and length fields.

Each referenced file must exist and match its declared length. The resulting ranges must be contiguous from byte zero and match a known total length from the catalog or manifest. Duplicate entries covering exactly the same range are collapsed only when they refer to the same file or their bytes match using SHA-256. Different-length overlaps, conflicting duplicate contents, gaps and unknown formats are rejected.

The manifest field aliases are exploratory compatibility support, not an exhaustive specification of upstream migration formats. The exact encoding of every migration variant remains unverified.

### Alternate catalog detection

Introduced in v0.8.1 to address empty legacy scans after upgrades. When the selected database was automatically discovered, lacks `cached_audio`, and yields no legacy tracks, the extractor can inspect sibling SQLite databases in the database directory.

A unique database containing `cached_audio` can be selected for a new scan. Multiple candidates require an explicit `--song-db` selection. Explicit database overrides are never silently replaced. The fallback does not run merely because a selected v14 catalog contains zero valid downloads, nor when the legacy scan already returns tracks.

This recovery mechanism has been tested with synthetic stale-database fixtures, not confirmed on the original affected installation.

## Verification evidence

### Automated tests

The v0.8.1 archive was retested for this document: **61 tests passed** using Python 3.13. The suite emitted SQLite connection-cleanup `ResourceWarning` messages but reported no test failures.

Relevant coverage in [`tests/test_storage.py`](../tests/test_storage.py) includes catalog field recognition and download filtering, legacy request states and lengths, valid and malformed span layouts, identical and conflicting duplicates, external-path rejection, batched reads, command timeouts and alternate catalog selection. These tests use synthetic fixtures and local subprocess substitutes; they do not constitute live tests of every Metrolist release.

Run the suite from the repository root:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

### Recorded live validation

A user-provided Waydroid scan on 13 December 2026 using extractor v0.7.2 reported:

| Measurement | Result |
| --- | ---: |
| Offline catalog entries | 745 |
| Migrated manifests | 644 |
| Validated downloads | 721 |
| Rejected entries | 24 |
| Validation rate | 96.8% |

The warnings included overlapping byte ranges. The scan establishes that the v14 adapter could locate and validate most entries on that installation. It does not establish successful export of all 721 tracks, the exact Metrolist patch version, or compatibility with all installations. v0.7.3 subsequently received a user report of working exports with some missing artwork; no complete export report or rejected manifest was supplied. A later v0.8.0 scan returned zero downloads using the legacy backend. The v0.8.1 recovery path remains unconfirmed live.

## Testing a new release or layout

With Waydroid running and offline downloads present, run from the repository root:

```bash
./metrolist-extract doctor
./metrolist-extract list --no-online-metadata
./metrolist-extract export --yes --dry-run --no-online-metadata
```

Compare the scan count with Metrolist's downloads collection and inspect rejected entries. A dry run does not exercise remuxing or artwork embedding. To validate actual export, use a separate writable destination and media you are entitled to copy:

```bash
./metrolist-extract export --yes --output "$HOME/Music/Metrolist-Compatibility-Test" --no-online-metadata --no-artwork
```

Inspect the resulting JSON report and verify representative files play correctly, have expected duration and retain the source audio codec. Test artwork separately when required. Keep source downloads unchanged during testing and avoid replacing a working installation solely to test an older version.

### Reporting unsupported layouts

Include the extractor version, exact Metrolist version, Waydroid version, host distribution, relevant `doctor` and scan output, and redacted report entries. For schema changes, provide schema-only SQL definitions of relevant tables (for example, `song`, `cached_audio` and the Media3 index). For manifest issues, provide a sanitised manifest structure with relative paths, lengths and offsets preserved. Synthetic reproductions are preferable to real audio or full private databases.

Do not publish credentials, personal database rows, private paths or copyrighted audio as bug-report attachments.

## Outstanding verification

- Live tests of the v0.8.1 alternate-catalog fallback and full export pipeline.
- Release-specific fixtures for older major versions, including 12.x, 11.x and earlier.
- Real, sanitised migration manifests, particularly for rejected overlapping spans.
- Fresh installations and upgraded libraries for each supported storage family.
- End-to-end playback, metadata and artwork checks for representative codecs and layouts.

Keep the compatibility matrix updated when new evidence is available. Distinguish schema inspection, synthetic regression tests, live scans and successful end-to-end exports; do not treat them as interchangeable evidence.

## Upstream references

References retained from the original compatibility notes:

- [Metrolist releases](https://github.com/MetrolistGroup/Metrolist/releases)
- [v14.1.0 audio cache design](https://github.com/MetrolistGroup/Metrolist/blob/v14.1.0/docs/audio-cache.md)
- Cached audio entity: [v14.0.0](https://github.com/MetrolistGroup/Metrolist/blob/v14.0.0/shared/src/commonMain/kotlin/com/metrolist/shared/db/entities/CachedAudioEntity.kt), [v14.0.1](https://github.com/MetrolistGroup/Metrolist/blob/v14.0.1/shared/src/commonMain/kotlin/com/metrolist/shared/db/entities/CachedAudioEntity.kt), [v14.1.0](https://github.com/MetrolistGroup/Metrolist/blob/v14.1.0/shared/src/commonMain/kotlin/com/metrolist/shared/db/entities/CachedAudioEntity.kt)
- [Waydroid documentation](https://docs.waydro.id/)
