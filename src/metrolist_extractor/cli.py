from __future__ import annotations

import argparse
import json
import re
import warnings
from datetime import datetime, timezone
import sqlite3
import os
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import __version__
from .config import (
    Settings,
    apply_cli_overrides,
    default_config_path,
    display_settings,
    load_settings,
    update_setting,
)
from .core import (
    AndroidBridge,
    Extractor,
    ExtractorError,
    MetrolistPaths,
    human_size,
    output_name,
    resolve_catalog_metadata,
    resolve_online_artists,
    resolve_paths,
)


def color(text: str, code: str, stream=None) -> str:
    stream = stream or sys.stdout
    enabled = (
        hasattr(stream, "isatty")
        and stream.isatty()
        and not os.environ.get("NO_COLOR")
        and os.environ.get("TERM") != "dumb"
    )
    return f"\033[{code}m{text}\033[0m" if enabled else text


def heading(title: str, subtitle: str | None = None) -> None:
    print()
    print(color(title, "1;36"))
    print(color("─" * max(24, len(title)), "36"))
    if subtitle:
        print(color(subtitle, "2"))


def status_line(okay: bool, detail: str) -> None:
    marker = color("✓", "1;32") if okay else color("✗", "1;31", sys.stderr)
    label = color("OK", "1;32") if okay else color("FAIL", "1;31", sys.stderr)
    print(f"{marker} {label:<4} {detail}")


def metadata_badges(track, artwork_embedded: bool) -> str:
    entries = [
        ("title", True),
        ("artist", bool(track.artists)),
        ("album", bool(track.album)),
        ("genre", bool(track.genre)),
        ("year", bool(track.year)),
        ("song ID", True),
        ("artwork", artwork_embedded),
    ]
    badges = []
    for name, embedded in entries:
        if embedded:
            badges.append(color(f"[{name} embedded]", "32"))
        else:
            badges.append(color(f"[{name} unavailable]", "33"))
    return " ".join(badges)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="metrolist-extract",
        description="Export Metrolist offline downloads from Waydroid without re-encoding.",
        epilog=(
            "Run 'metrolist-extract help' to see every command and option, or "
            "'metrolist-extract help export' for one command."
        ),
    )
    root.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    root.add_argument(
        "--config-file", type=Path, default=default_config_path(),
        help="configuration file (default: ~/.config/metrolist-extractor/config.toml)",
    )
    root.add_argument(
        "--no-sudo", action="store_true", default=None,
        help="run `waydroid shell` directly (overrides saved configuration)",
    )
    root.add_argument("--waydroid", help="Waydroid executable name or path")
    root.add_argument("--package", help="Android package name (default: com.metrolist.music)")
    root.add_argument("--app-root", help="Android app-data root; otherwise discovered automatically")
    root.add_argument("--database-dir", help="Android directory containing Metrolist databases")
    root.add_argument("--download-dir", help="Android Media3 offline-download cache directory")
    root.add_argument("--song-db", help="exact Android path to song.db")
    root.add_argument("--exoplayer-db", help="exact Android path to exoplayer_internal.db")
    commands = root.add_subparsers(dest="command", required=True)

    help_command = commands.add_parser("help", help="show all options or help for one command")
    help_command.add_argument(
        "topic", nargs="?", choices=("all", "doctor", "list", "export", "config"),
        help="command to explain (default: all)",
    )
    commands.add_parser("doctor", help="check Waydroid and ffmpeg availability")
    list_command = commands.add_parser("list", help="list complete downloaded tracks")
    config = commands.add_parser("config", help="show or persist alternate paths/settings")
    config_commands = config.add_subparsers(dest="config_command", required=True)
    config_commands.add_parser("show", help="show effective saved settings")
    set_command = config_commands.add_parser("set", help="save a setting")
    set_command.add_argument("key")
    set_command.add_argument("value")
    unset_command = config_commands.add_parser("unset", help="restore a setting to automatic/default")
    unset_command.add_argument("key")
    export = commands.add_parser("export", help="export all complete downloaded tracks")
    export.add_argument(
        "-o", "--output", type=Path,
        help="destination directory (default: saved output_dir or ~/Music/Metrolist)",
    )
    export.add_argument("--overwrite", action="store_true", help="replace existing matching files")
    export.add_argument("--dry-run", action="store_true", help="show what would be exported")
    export.add_argument(
        "-j", "--jobs", type=int, default=4,
        help="tracks to export concurrently (default: 4; use 1 for sequential export)",
    )
    for command in (list_command, export):
        command.add_argument(
            "--offline-artists", "--no-artist-lookup", dest="offline_artists",
            action="store_true",
            help="do not use YouTube uploader metadata when Metrolist lacks an artist relation",
        )
        command.add_argument(
            "--no-album-lookup", action="store_true",
            help="do not search online for missing album metadata",
        )
        command.add_argument(
            "--no-genre-lookup", action="store_true",
            help="do not search online for missing genre metadata",
        )
        command.add_argument(
            "--no-online-metadata", action="store_true",
            help="disable online artist, album, and genre lookups",
        )
        command.add_argument(
            "--refresh-artists", action="store_true",
            help="refresh unresolved artist names instead of reusing the local lookup cache",
        )
        command.add_argument(
            "--artist-cache", type=Path,
            help="artist lookup cache (default: ~/.cache/metrolist-extractor/artists.json)",
        )
        command.add_argument(
            "--artist-workers", type=int, default=8,
            help="parallel YouTube artist lookups (default: 8)",
        )
        command.add_argument(
            "--offline-catalog", action="store_true",
            help="do not use the online music catalogue for missing genres/albums",
        )
        command.add_argument(
            "--refresh-catalog", action="store_true",
            help="refresh genre/album matches instead of reusing the local catalogue cache",
        )
        command.add_argument(
            "--catalog-cache", type=Path,
            help="catalogue cache (default: ~/.cache/metrolist-extractor/catalog.json)",
        )
        command.add_argument(
            "--catalog-workers", type=int, default=4,
            help="parallel catalogue lookups (default: 4)",
        )
    export.add_argument("--verbose", action="store_true", help="show per-track results and full scan progress")
    export.add_argument("--yes", "--non-interactive", action="store_true", help="skip the export wizard and use flags/defaults")
    export.add_argument("--video-artwork", action="store_true", help="allow matching video thumbnails when stored covers fail (not necessarily album art)")
    export.add_argument("--repair-artwork", action="store_true", help="replace matching existing exports only if artwork is missing; preserve them if repair fails")
    export.add_argument("--report", type=Path, help="JSON report path (default: a timestamped file in the output directory)")
    export.add_argument("--fail-fast", action="store_true", help="stop scheduling new exports after a track fails")
    artwork = export.add_mutually_exclusive_group()
    artwork.add_argument(
        "--no-artwork", action="store_true", help="do not download or embed album artwork"
    )
    artwork.add_argument(
        "--require-artwork", action="store_true",
        help="fail a track instead of exporting it when artwork cannot be embedded",
    )
    return root


def effective_settings(args: argparse.Namespace) -> Settings:
    return apply_cli_overrides(load_settings(args.config_file), args)


def make_bridge(settings: Settings) -> AndroidBridge:
    return AndroidBridge(use_sudo=settings.use_sudo, waydroid=settings.waydroid)


def configured_paths(bridge: AndroidBridge, settings: Settings) -> MetrolistPaths:
    return resolve_paths(
        bridge,
        package=settings.package,
        app_root=settings.app_root,
        database_dir=settings.database_dir,
        download_dir=settings.download_dir,
        song_db=settings.song_db,
        exoplayer_db=settings.exoplayer_db,
    )


def progress(message: str, *, verbose=False) -> None:
    # Keep useful stage changes, but collapse repetitive scan counters.
    if not verbose:
        match = re.match(r"(?:Locating audio|Validating audio) (\d+)/", message)
        if match and (int(match[1]) - 1) % 100:
            return
        match = re.match(r"Reading migrated manifests (\d+)–", message)
        if match and (int(match[1]) - 1) % 128:
            return
    print(f"  • {message}", flush=True)


def scan(bridge: AndroidBridge, paths: MetrolistPaths, *, verbose=False):
    with tempfile.TemporaryDirectory(prefix="metrolist-scan-") as temporary:
        return Extractor(bridge, paths).scan(Path(temporary), progress=lambda msg: progress(msg, verbose=verbose))


def command_doctor(bridge: AndroidBridge, settings: Settings) -> int:
    heading("Metrolist Extractor · Doctor", "Checking required tools and resolved paths")
    okay = True
    progress("Connecting to Waydroid (sudo may request your password)…")
    reachable, detail = bridge.is_available()
    status_line(reachable, detail)
    okay &= reachable
    ffmpeg = shutil.which("ffmpeg")
    status_line(bool(ffmpeg), f"ffmpeg: {ffmpeg or 'not found'}")
    okay &= bool(ffmpeg)
    ffprobe = shutil.which("ffprobe")
    status_line(bool(ffprobe), f"ffprobe: {ffprobe or 'not found'}")
    okay &= bool(ffprobe)
    if reachable:
        try:
            paths = configured_paths(bridge, settings)
            status_line(True, f"app root: {paths.app_root}")
            status_line(True, f"song database: {paths.song_db}")
            status_line(True, f"ExoPlayer database: {paths.exoplayer_db or 'not required for KMP'}")
            status_line(True, f"download cache: {paths.download_dir}")
            tracks = scan(bridge, paths)
            status_line(bool(tracks), f"found {len(tracks)} complete downloaded track(s)")
            okay &= bool(tracks)
        except ExtractorError as error:
            status_line(False, f"scan: {error}")
            okay = False
    return 0 if okay else 1


def complete_artist_lookup(tracks, args: argparse.Namespace) -> None:
    missing = sum(not track.artists for track in tracks)
    if not missing or args.offline_artists or args.no_online_metadata:
        return
    print(color(f"  • Resolving {missing} missing artist name(s)…", "36"))
    resolved, unresolved = resolve_online_artists(
        tracks,
        cache_path=args.artist_cache,
        refresh=args.refresh_artists,
        workers=args.artist_workers,
        progress=progress,
    )
    print(f"    Artist lookup: {resolved} resolved · {unresolved} unavailable")


def complete_catalog_lookup(tracks, args: argparse.Namespace) -> None:
    lookup_genres = not (
        args.offline_catalog or args.no_genre_lookup or args.no_online_metadata
    )
    lookup_albums = not (
        args.offline_catalog or args.no_album_lookup or args.no_online_metadata
    )
    missing_genres = sum(not track.genre for track in tracks) if lookup_genres else 0
    missing_albums = sum(not track.album for track in tracks) if lookup_albums else 0
    if not missing_genres and not missing_albums:
        return
    print(color(
        f"  • Resolving {missing_albums} missing album(s) and "
        f"{missing_genres} missing genre(s)…", "36"
    ))
    genres, albums, unresolved_genres, unresolved_albums = resolve_catalog_metadata(
        tracks,
        cache_path=args.catalog_cache,
        refresh=args.refresh_catalog,
        workers=args.catalog_workers,
        lookup_album=lookup_albums,
        lookup_genre=lookup_genres,
        progress=progress,
    )
    print(
        f"    Catalogue lookup: {albums} album(s) + {genres} genre(s) resolved · "
        f"{unresolved_albums} album(s) + {unresolved_genres} genre(s) unavailable"
    )


def command_list(bridge: AndroidBridge, settings: Settings, args: argparse.Namespace) -> int:
    heading("Metrolist Downloads", "Scanning Waydroid's completed offline-download cache")
    progress("Connecting to Waydroid and locating Metrolist data (sudo may request your password)…")
    preflight(bridge, settings)
    paths = configured_paths(bridge, settings)
    tracks = scan(bridge, paths)
    if not tracks:
        print("No complete Metrolist offline downloads were found.")
        return 0
    complete_artist_lookup(tracks, args)
    complete_catalog_lookup(tracks, args)
    print()
    for number, track in enumerate(tracks, 1):
        album = track.album or "Unknown Album"
        genre = track.genre or "Unknown Genre"
        print(color(f"{number:>3}. {track.artist} — {track.title}", "1"))
        print(
            f"     Album: {album} · Genre: {genre}\n"
            f"     {human_size(track.complete_size)} · {len(track.spans)} span(s) · "
            f"Artwork: {'yes' if track.thumbnail_url else 'no'} · ID: {track.song_id}"
        )
    print()
    print(color(f"Found {len(tracks)} complete downloaded track(s).", "1;32"))
    return 0


def preflight(bridge, settings, *, export=False):
    if export:
        missing = [name for name in ("ffmpeg", "ffprobe") if not shutil.which(name)]
        if missing:
            raise ExtractorError("Missing required tools: " + ", ".join(missing) + ". On Ubuntu/Zorin: sudo apt install ffmpeg")
    reachable, detail = bridge.is_available()
    if not reachable:
        raise ExtractorError(f"Waydroid preflight failed: {detail}\nCheck 'waydroid status', start Waydroid and open Metrolist, then run 'metrolist-extract doctor'. No extraction started.")
    status_line(True, detail)


def choice(question, options, default):
    labels = " / ".join(f"{key}={description}" for key, description in options.items())
    while True:
        answer = input(f"{question} ({labels}) [{default}]: ").strip().lower() or default
        if answer in options:
            return answer
        print("Choose: " + ", ".join(options))


def yes_no(question, default=True):
    while True:
        answer = input(f"{question} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
        if answer in {"", "y", "yes", "n", "no"}:
            return default if not answer else answer in {"y", "yes"}
        print("Enter y or n.")


def default_destination(settings, args):
    return (args.output or (Path(settings.output_dir) if settings.output_dir else Path.home() / "Music" / "Metrolist")).expanduser().absolute()


def export_wizard(settings, args):
    print("\nExport setup (Enter = default)")
    destination = default_destination(settings, args)
    args.output = Path(input(f"Folder [{destination}]: ").strip() or destination).expanduser()
    handling = choice("Existing files", {"1": "skip", "2": "repair covers", "3": "overwrite"}, "3" if args.overwrite else "2" if args.repair_artwork else "1")
    args.overwrite, args.repair_artwork = handling == "3", handling == "2"
    covers = {"1": "optional", "2": "required"}
    if not args.repair_artwork:
        covers["3"] = "off"
    cover = choice("Artwork", covers, "3" if args.no_artwork and not args.repair_artwork else "2" if args.require_artwork else "1")
    args.no_artwork, args.require_artwork = cover == "3", cover == "2"
    if not args.no_artwork:
        args.video_artwork = yes_no("Allow video thumbnails as fallback", args.video_artwork)
    default_metadata = "3" if args.no_online_metadata else "4" if (args.offline_artists or args.no_album_lookup or args.offline_catalog) else "1"
    mode = choice("Online metadata", {"1": "artist + album", "2": "include genre (slow)", "3": "off", "4": "custom"}, default_metadata)
    args.no_online_metadata = mode == "3"
    if mode in {"1", "2"}:
        args.offline_artists = args.no_album_lookup = args.offline_catalog = False
        args.no_genre_lookup = mode == "1"
    elif mode == "4":
        args.offline_artists = not yes_no("Artists", not args.offline_artists)
        args.no_album_lookup = not yes_no("Albums", not (args.no_album_lookup or args.offline_catalog))
        args.no_genre_lookup = not yes_no("Genres", False)
        args.offline_catalog = False
    if yes_no("Advanced settings", False):
        jobs = choice("Parallel jobs", {str(n): str(n) for n in (1, 2, 4, 8)}, str(args.jobs) if args.jobs in {1,2,4,8} else "4")
        args.jobs = int(jobs)
        args.fail_fast = yes_no("Stop on first failure", args.fail_fast)
        args.dry_run = yes_no("Preview only", args.dry_run)
        args.verbose = yes_no("Detailed terminal output", args.verbose)
    return yes_no("Start preview" if args.dry_run else "Start export", True)


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation avoids overwriting previous reports or music files.
    with path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")


def command_export(bridge: AndroidBridge, settings: Settings, args: argparse.Namespace) -> int:
    heading(f"Metrolist Export {__version__}")
    progress("Checking Waydroid and tools…")
    preflight(bridge, settings, export=True)
    interactive = not args.yes and sys.stdin.isatty() and sys.stdout.isatty()
    destination = default_destination(settings, args)
    paths = configured_paths(bridge, settings)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        tracks = scan(bridge, paths, verbose=True) if args.verbose else scan(bridge, paths)
    scan_issues = [str(w.message) for w in caught if issubclass(w.category, UserWarning)]
    for issue in (scan_issues if args.verbose else scan_issues[:3]):
        print(f"  Scan: {issue}", file=sys.stderr)
    if len(scan_issues) > 3 and not args.verbose:
        print(f"  {len(scan_issues)-3} more scan warnings (see report).", file=sys.stderr)
    if not tracks:
        print("No complete downloads found. Check the database/layout diagnostics above and run doctor.")
        if not args.dry_run:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
            path = (args.report or destination / f"metrolist-report-{stamp}.json").expanduser()
            write_report(path, {"version": __version__, "validated": 0, "scan_warnings": scan_issues, "tracks": [], "reason": "No complete offline downloads", "configured_song_db": paths.song_db, "configured_download_dir": paths.download_dir})
            print(f"Detailed report: {path}")
        return 1
    print(f"{len(tracks)} downloads ready" + (f" · {len(scan_issues)} scan warnings" if scan_issues else "") + ".")
    if interactive and not export_wizard(settings, args):
        print("Cancelled.")
        return 0
    if args.repair_artwork and (args.overwrite or args.no_artwork):
        raise ExtractorError("--repair-artwork cannot be combined with --overwrite or --no-artwork")
    destination = default_destination(settings, args)
    if not args.dry_run:
        destination.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination, prefix=".metrolist-write-test-"):
            pass
        free = shutil.disk_usage(destination).free
        needed = sum(t.complete_size for t in tracks)
        progress(f"Destination: {destination} · {human_size(free)} free · {human_size(needed)} source audio (before skips)")
        if free < needed:
            print("  WARNING: free space is less than the total source audio size; existing files may be skipped.")
            if interactive and not yes_no("Continue despite the disk-space warning?", False):
                return 0
    complete_artist_lookup(tracks, args)
    complete_catalog_lookup(tracks, args)
    if args.dry_run:
        for track in tracks:
            artwork = "stored artwork URL" if track.thumbnail_url else "no stored artwork URL"
            print(f"  → {destination / output_name(track, 'detected-format')} · {artwork}")
        print("Preview only. Artwork downloads, existing-file verification and remuxing have not been attempted.")
        return 0
    extractor = Extractor(bridge, paths)
    extractor.video_artwork = args.video_artwork
    extractor.repair_artwork = args.repair_artwork
    exported = skipped = failed = missing_artwork = 0
    records = []
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    report_path = (args.report or destination / f"metrolist-report-{stamp}.json").expanduser()
    if report_path.exists():
        raise ExtractorError(f"Report already exists: {report_path}. Choose a new --report path.")
    # Check the report destination before doing expensive work.
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=report_path.parent, prefix=".metrolist-report-test-"):
        pass

    def export_one(track):
        return extractor.export_track(track, destination, overwrite=args.overwrite,
                                      embed_artwork=not args.no_artwork, require_artwork=args.require_artwork)

    jobs = max(1, args.jobs)
    progress(f"Exporting {len(tracks)} tracks with {jobs} concurrent job(s) to {destination}")
    stopped = False
    interrupted = False
    from concurrent.futures import wait, FIRST_COMPLETED
    pool = ThreadPoolExecutor(max_workers=jobs)
    pending = {}
    remaining = iter(tracks)
    def schedule():
        track = next(remaining, None)
        if track is not None:
            pending[pool.submit(export_one, track)] = track
    try:
        for _ in range(min(jobs, len(tracks))):
            schedule()
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                track = pending.pop(future)
                record = {"song_id": track.song_id, "title": track.title, "artist": track.artist,
                          "missing_metadata": [name for name, value in (("artist",track.artists),("album",track.album),("genre",track.genre),("year",track.year)) if not value]}
                try:
                    result = future.result()
                    record.update(status="exported", path=str(result.path), codec=result.codec, artwork_embedded=result.artwork_embedded, artwork_warning=result.artwork_warning, artwork_source=result.artwork_source)
                    if not result.artwork_embedded and not args.no_artwork:
                        missing_artwork += 1
                    exported += 1
                    if args.verbose:
                        print(f"EXPORTED {result.path.name} · {metadata_badges(track, result.artwork_embedded)}")
                    if result.artwork_warning and (args.verbose or missing_artwork <= 3):
                        print(f"Cover missing: {track.title} — {result.artwork_warning}")
                    elif result.artwork_warning and missing_artwork == 4:
                        print("Further missing covers will be recorded in the report.")
                except FileExistsError as error:
                    skipped += 1
                    record.update(status="skipped", path=str(error.args[0]), reason="Existing file kept (already has artwork in repair mode)" if args.repair_artwork else "Existing file kept; use --repair-artwork or --overwrite")
                    if args.verbose:
                        print(f"SKIPPED {error.args[0]}")
                except Exception as error:
                    failed += 1
                    record.update(status="failed", error_type=type(error).__name__, reason=str(error))
                    if args.verbose or failed <= 3 or args.fail_fast:
                        print(f"FAILED {track.artist} — {track.title} ({track.song_id}): {type(error).__name__}: {error}", file=sys.stderr)
                    elif failed == 4:
                        print("Further failures will be recorded in the report.", file=sys.stderr)
                    if args.fail_fast:
                        stopped = True
                records.append(record)
                if args.verbose or len(records) == 1 or len(records) % 25 == 0 or len(records) == len(tracks):
                    progress(f"{len(records)}/{len(tracks)} · {exported} exported · {skipped} skipped · {failed} failed · {missing_artwork} missing covers")
                if not stopped:
                    schedule()
    except KeyboardInterrupt:
        interrupted = True
        stopped = True
        print("\nCancelled; waiting for already-running jobs to finish safely.", file=sys.stderr)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        # Record jobs that completed while cancellation was being handled.
        for future, track in pending.items():
            record = {"song_id":track.song_id, "title":track.title,"artist":track.artist}
            if future.cancelled():
                record.update(status="cancelled")
            else:
                try:
                    result = future.result()
                    exported += 1
                    missing_artwork += int(not result.artwork_embedded and not args.no_artwork)
                    record.update(status="exported", path=str(result.path), artwork_embedded=result.artwork_embedded, artwork_warning=result.artwork_warning, artwork_source=result.artwork_source, codec=result.codec)
                except FileExistsError as error:
                    skipped += 1
                    record.update(status="skipped", reason=str(error))
                except Exception as error:
                    failed += 1
                    record.update(status="failed", error_type=type(error).__name__, reason=str(error))
            records.append(record)
        report = {"version":__version__, "started_utc":stamp,"destination":str(destination),"validated":len(tracks),"scan_warnings":scan_issues,"exported":exported,"skipped":skipped,"failed":failed,"missing_requested_artwork":missing_artwork,"unprocessed":len(tracks)-exported-skipped-failed,"interrupted":interrupted,"tracks":records}
        write_report(report_path, report)
        print(f"\nDetailed report: {report_path}")
    print(f"Export {'stopped' if stopped else 'complete'}: {exported} exported · {skipped} skipped · {failed} failed · {missing_artwork} without requested artwork · {report['unprocessed']} unprocessed")
    if scan_issues:
        print(f"  {len(scan_issues)} scan warnings; inspect report for rejected IDs and causes.")
    return 130 if interrupted else 1 if failed else 0


def command_config(args: argparse.Namespace) -> int:
    heading("Metrolist Extractor · Configuration")
    if args.config_command == "show":
        print(display_settings(load_settings(args.config_file), args.config_file))
        return 0
    if args.config_command == "set":
        settings = update_setting(args.config_file, args.key, args.value)
        print(f"Saved {args.key}={getattr(settings, args.key)!r} in {args.config_file}")
        return 0
    if args.config_command == "unset":
        update_setting(args.config_file, args.key, None)
        print(f"Restored {args.key} to automatic/default in {args.config_file}")
        return 0
    return 2


def command_help(args: argparse.Namespace) -> int:
    root = parser()
    subparsers = next(
        action for action in root._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    topic = args.topic or "all"
    if topic != "all":
        subparsers.choices[topic].print_help()
        return 0
    root.print_help()
    for name in ("doctor", "list", "export", "config"):
        print("\n" + "═" * 72 + "\n")
        subparsers.choices[name].print_help()
    return 0


def main(argv: list[str] | None = None) -> int:
    if argv is None and len(sys.argv) == 1 and sys.stdin.isatty() and sys.stdout.isatty():
        argv = ["export"]
    args = parser().parse_args(argv)
    try:
        if args.command == "help":
            return command_help(args)
        if args.command == "config":
            return command_config(args)
        settings = effective_settings(args)
        bridge = make_bridge(settings)
        if args.command == "doctor":
            return command_doctor(bridge, settings)
        if args.command == "list":
            return command_list(bridge, settings, args)
        if args.command == "export":
            return command_export(bridge, settings, args)
    except KeyboardInterrupt:
        print("\nCancelled by user.", file=sys.stderr)
        return 130
    except (ExtractorError, sqlite3.Error, OSError, EOFError) as error:
        print(f"metrolist-extract: {error}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
