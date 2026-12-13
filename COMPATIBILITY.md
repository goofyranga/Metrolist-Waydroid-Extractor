# Storage compatibility — 0.8.1 preview

Research date: 13 December 2026 (Australia). Latest stable upstream release: v14.1.0.

| Metrolist family | Backend | Evidence / status |
|---|---|---|
| 14.1.0 | Room `cached_audio`, download records | Exact entity definition verified; synthetic tests pass; live device testing partial |
| 14.0.1, 14.0.0 | Same catalog | Exact entity definitions verified; same synthetic fixtures; live device untested |
| 13.7.0 and compatible 13.x | Media3 SQLite index and v3 spans | v13.7.0 layout documented upstream; original tests pass; no per-release live tests |
| 12.x, 11.x, older versions | Media3 adapter if schema/layout compatible | Best effort only; not individually verified; no claim of full coverage |
| Upgraded v13 → v14 | KMP catalog with whole files or supported JSON span manifests | Whole-file path and synthetic JSON manifests tested; exact upstream manifest encoding not independently verified |
| Desktop / iOS | Not implemented | Original project scope is Android in Waydroid |

## Detection and safety

A `cached_audio` table selects the KMP adapter, even if a stale Media3 database survives an upgrade. The official v14 catalog uses `kind=DOWNLOAD` for deliberate downloads and `CACHE` for playback caches. Only download entries are eligible. Catalog file sizes must match on-disk lengths. Whole-file sources must resolve unambiguously inside the app root or an explicitly configured download directory; Android content URIs are not resolved. Legacy manifests must describe contiguous byte ranges from zero and a known total size. Empty, unknown, missing or malformed manifests are skipped with a warning. The JSON manifest aliases are exploratory and may need revision against actual files. Legacy Media3 indexes use completed requests when present, and check known content length or downloaded byte count; older indexes without length data retain the prior contiguous-span behavior (which cannot establish completeness by itself). No change is made to the source library or its audio. Only export media you have permission to copy.

The original metadata lookups, artwork fetching, FFmpeg stream copy, output naming and CLI/config are retained. The catalog supplies missing artist/album/artwork metadata. Existing Android song custom edits take priority. Existing embedded/local artwork is not separately extracted by this version; the original online artwork workflow remains in use.

## Live scan report (user, 13 December 2026)

v0.7.2 detected 745 offline entries, 644 migrated manifests, and validated 721 downloads on a real Waydroid installation. 24 entries were rejected, with overlapping ranges reported. This verifies scanning on that installation, not successful audio exports or all release versions. v0.7.3 accepts only identical same-range duplicates with a matching declared total length; conflicting data still requires diagnosis. No real rejected manifest has yet been examined.

## v0.8.1 alternate catalog detection

If the selected database has no `cached_audio` table and no legacy tracks validate, the extractor can inspect sibling SQLite databases and use a unique v14 catalog. It does not override explicitly selected databases or choose between multiple catalogs. This fallback has been tested with synthetic stale-database fixtures only.

## Verify locally

Run `./metrolist-extract doctor`, then `./metrolist-extract list --no-online-metadata` and compare the count with Metrolist's Downloads collection. Use `./metrolist-extract export --dry-run --no-online-metadata` before an export. Test on both old and new app installations before replacing any working installation. For a user-selected shared directory, use `--download-dir /absolute/android/path` before the command; SAF/content-provider URIs are unsupported.

For any unknown layout, share the doctor output and schema-only SQL for `song` and `cached_audio` (no personal rows). The upstream manifest format and per-major historical coverage still require real fixtures. Do not share your full database, credentials, or music files just for schema debugging.

## Upstream references

- https://github.com/MetrolistGroup/Metrolist/releases
- https://github.com/MetrolistGroup/Metrolist/blob/v14.1.0/docs/audio-cache.md
- https://github.com/MetrolistGroup/Metrolist/blob/v14.1.0/shared/src/commonMain/kotlin/com/metrolist/shared/db/entities/CachedAudioEntity.kt
- https://github.com/MetrolistGroup/Metrolist/blob/v14.0.1/shared/src/commonMain/kotlin/com/metrolist/shared/db/entities/CachedAudioEntity.kt
- https://github.com/MetrolistGroup/Metrolist/blob/v14.0.0/shared/src/commonMain/kotlin/com/metrolist/shared/db/entities/CachedAudioEntity.kt
