# Metrolist Extractor

![Version](https://img.shields.io/badge/version-0.8.1-blue)
![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Platform](https://img.shields.io/badge/platform-Linux%20%2F%20Waydroid-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

A command-line utility for exporting existing offline audio downloads from [Metrolist](https://github.com/MetrolistGroup/Metrolist) running in [Waydroid](https://waydro.id/) to standalone music files on Linux, preserving original audio quality with metadata and embedded cover artwork.

> **Legal disclaimer:** use of Metrolist Extractor may constitute copyright infringement depending on your jurisdiction. Use at your own risk and remember to only extract music you own or have the rights to. I am not responsible for how this software is used or the damages it could cause.

## Features

- **Stream-copy export:** preserves the original encoded audio without re-encoding or downloading it again.
- **Automatic storage detection:** supports the v14 catalog, compatible legacy Media3 caches and supported migrated downloads.
- **Interactive setup:** choose export options with sensible defaults and optional advanced settings.
- **Artwork and metadata:** recover missing covers, repair existing exports and optionally look up missing tags online.
- **Parallel exports:** configurable concurrency and progress reporting.
- **Fail-safes:** dependency and storage checks, audio validation and safe output handling without modifying the source library.
- **Diagnostics:** concise terminal output, verbose mode and JSON export reports.

## Compatibility

| Metrolist version / layout | Status |
| --- | --- |
| 14.1.0 | Schema and fixture-tested; partial live validation |
| 14.0.0–14.0.1 | Schema and fixture-tested; live compatibility unverified |
| 13.7.0 and compatible 13.x | Legacy backend retained; per-release testing incomplete |
| 12.x and earlier | Best effort; not individually verified |
| v13 → v14 migrated downloads | Supported layouts only; conflicting fragments may be rejected |
| Native desktop, iOS, physical Android | Not supported |

**Compatibility preview:** detection is schema-based, not version-based. Full historical compatibility and live operation of the v0.8.1 alternate-database fallback remain unverified.

## Requirements

- Linux with Waydroid and Metrolist installed.
- Python 3.11 or newer.
- FFmpeg and FFprobe on the host; SQLite (`sqlite3`) inside Waydroid.
- Access to Android app data through `waydroid shell` (normally via `sudo`).
- A writable output filesystem supporting hard links (e.g. ext4) with sufficient free space.
- Internet access for optional online metadata and artwork retrieval.

On Ubuntu, Zorin OS, Linux Mint and compatible distributions:

```bash
sudo apt update
sudo apt install ffmpeg python3 python3-venv pipx
python3 --version
```

If necessary, install Python 3.11+ and follow the [Waydroid installation guide](https://docs.waydro.id/).

## Installation

Download or clone the repository and open a terminal in its root directory.

**Run directly:**

```bash
chmod +x metrolist-extract
./metrolist-extract doctor
./metrolist-extract
```

**Or install with pipx:**

```bash
pipx install .
pipx ensurepath
```

Restart your terminal if necessary. Upgrade with `pipx install . --force` or uninstall with `pipx uninstall metrolist-extractor`.

## Usage

Start Waydroid and make sure the songs you intend to export are fully downloaded in Metrolist. Run:

```bash
metrolist-extract
```

The interactive wizard checks your setup and lets you choose the destination, existing-file policy, artwork requirements and metadata options. Press Enter to accept defaults. Advanced settings include concurrency, dry runs and error handling.

Files are saved to `~/Music/Metrolist/` by default. A sudo password prompt is normal.

If running directly from the repository, prefix commands with `./`.

### Common commands

```bash
# Check tools and storage paths
metrolist-extract doctor

# List complete downloads
metrolist-extract list --no-online-metadata

# Preview an export
metrolist-extract export --yes --dry-run --no-online-metadata

# Export without the wizard or slow genre lookups
metrolist-extract export --yes --no-genre-lookup

# Repair missing artwork, allowing video thumbnails as fallback
metrolist-extract export --yes --repair-artwork --video-artwork --no-genre-lookup

# Export without online metadata or artwork requests
metrolist-extract export --yes --no-online-metadata --no-artwork
```

Use `--yes` to bypass the wizard. Unattended exports may perform genre lookups unless disabled.

For all commands and options:

```bash
metrolist-extract help
metrolist-extract help export
```

## Audio, metadata and artwork

The extractor probes the actual source codec and selects a compatible output container.

| Codec | Extension |
| --- | --- |
| Opus | `.opus` |
| Vorbis | `.ogg` |
| AAC / ALAC | `.m4a` |
| MP3 | `.mp3` |
| FLAC | `.flac` |
| Other compatible codecs | `.mka` |

FFmpeg uses `-c:a copy`: container data and tags may change, but encoded audio is not re-encoded. Lossy source audio does not become lossless.

Stored tags and custom edits are preferred, with optional cached online lookups to fill missing values. Artwork recovery tries alternative stored URLs, retries temporary failures, converts incompatible images and verifies embedding. Video thumbnails are opt-in because they may not be official covers. Missing tags and artwork cannot always be recovered.

**Cover repair:** `--repair-artwork` checks the expected filename and embedded Metrolist song ID before replacing a matching file without artwork. It preserves the original if repair fails and can export new tracks. Use the original destination and artist lookup settings. Renamed files are not searched recursively; repairs reconstruct the audio from the source cache and rewrite tags. This mode cannot be combined with `--overwrite` or `--no-artwork`.

## Configuration

Save frequently used settings:

```bash
metrolist-extract config set output_dir "$HOME/Music/Metrolist"
metrolist-extract config show
metrolist-extract config unset output_dir
```

Global options must precede the subcommand. For example:

```bash
metrolist-extract --app-root /data/user/10/com.metrolist.music doctor
```

Settings are stored in `~/.config/metrolist-extractor/config.toml` (or the XDG configuration directory). Metadata caches are stored under `~/.cache/metrolist-extractor/` by default. See `metrolist-extract help` for additional path and access overrides.

## Troubleshooting

| Problem | Solution |
| --- | --- |
| Waydroid unavailable or permission denied | Check `waydroid status` and `sudo waydroid shell -- true`. Run `doctor`. |
| No downloads found | Confirm offline downloads are complete; run `doctor` and `list --no-online-metadata`. Check for a stale explicit database override. |
| Cache overlap, gap or size mismatch | Affected source fragments could not be safely reconstructed. Check the download in Metrolist. |
| Slow metadata lookups | Use `--no-genre-lookup` or `--no-online-metadata`. |
| Missing artwork | Check internet access and try `--repair-artwork`; optionally enable `--video-artwork`. |
| Missing artists or albums | Enable online metadata or try `--refresh-artists` / `--refresh-catalog`. |
| Output or disk-space errors | Use a writable filesystem supporting hard links with enough free space. |
| Unclear or repeated errors | Run `export --yes --jobs 1 --verbose --no-genre-lookup`. |

Completed exports write a timestamped `metrolist-report-*.json` in the destination folder. Reports contain scan warnings, track failures and reasons. Early failures, dry runs and forced termination may not produce reports. Dry runs do not test audio remuxing or artwork embedding.

`Ctrl+C` and `--fail-fast` stop scheduling new work; active jobs may take time to finish safely. Keep source downloads available throughout export.

When reporting bugs, include extractor, Metrolist and Waydroid versions, Linux distribution, the command used and relevant `doctor` output or a redacted report. Do not share credentials, private app databases or music files.

## Contributing

Compatibility fixtures, bug fixes and regression tests are welcome. Run the tests with:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests -v
```

The v0.8.1 release was reported with 61 passing automated tests. Synthetic fixtures do not guarantee live Waydroid compatibility; SQLite cleanup warnings may appear. Keep source reads non-destructive and preserve integrity checks.

Upstream resources: [Metrolist releases](https://github.com/MetrolistGroup/Metrolist/releases), [Waydroid documentation](https://docs.waydro.id/) and [FFmpeg documentation](https://ffmpeg.org/documentation.html).

## Documentation

- [Architecture](docs/ARCHITECTURE.md) — Technical implementation, storage backends and internal design.
- [Contributing](CONTRIBUTING.md) — How to correctly contribute to the project.
- [Compatibility](docs/COMPATIBILITY.md) — Compatibility between Extractor and upstream Metrolist versions.
- [Changelog](CHANGELOG.md) — Version history & changes.

## License and disclaimer

Distributed under the [MIT License](LICENSE). This is an independent, unofficial project, not affiliated with Metrolist, Waydroid, YouTube or Apple.

Only export audio you have the legal right to copy. Offline listening permission does not necessarily permit extraction or redistribution. Respect applicable copyright law and service terms. This software is provided without warranty; back up valuable files before using overwrite or repair modes.

**This project stands with Palestine 🇵🇸**

**Made with <3**