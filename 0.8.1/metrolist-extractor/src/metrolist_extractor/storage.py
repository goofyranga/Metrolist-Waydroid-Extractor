"""Read-only storage adapters. Database structure, not app version, selects a backend."""
from __future__ import annotations

import json
import hashlib
import tempfile
import posixpath
import sqlite3
import struct
import warnings
from contextlib import closing
from pathlib import Path

from .core import CacheSpan, Track, ExtractorError, BridgeTimeout, discover_cache_table, quote_identifier, validate_spans, meaningful_metadata


def columns(db, table):
    return {''.join(c for c in row[1].lower() if c.isalnum()): row[1]
            for row in db.execute(f'PRAGMA table_info({quote_identifier(table)})')}


def pick(row, *names):
    normalized = {''.join(c for c in k.lower() if c.isalnum()): row[k] for k in row.keys()}
    for name in names:
        if name in normalized and normalized[name] is not None:
            return normalized[name]
    return None


def has_kmp_catalog(path):
    with closing(sqlite3.connect(path)) as db:
        return bool(columns(db, 'cached_audio'))


def positive_int(value):
    try:
        value = int(value)
        return value if value > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def content_length(blob):
    """Media3 DefaultContentMetadata: count, UTF key, int length, value bytes."""
    if not isinstance(blob, bytes) or len(blob) < 4:
        return None
    try:
        count, = struct.unpack_from('>i', blob)
        pos = 4
        for _ in range(min(max(count, 0), 10000)):
            n, = struct.unpack_from('>H', blob, pos); pos += 2
            key = blob[pos:pos+n]; pos += n
            n, = struct.unpack_from('>i', blob, pos); pos += 4
            if n < 0 or pos+n > len(blob):
                return None
            if key == b'exo_len' and n == 8:
                return positive_int(struct.unpack_from('>q', blob, pos)[0])
            pos += n
    except (struct.error, ValueError):
        pass
    return None


def requests(db):
    if not columns(db, 'ExoPlayerDownloads'):
        return None
    db.row_factory = sqlite3.Row
    rows = db.execute('SELECT * FROM ExoPlayerDownloads')
    out = {}
    for row in rows:
        ident = pick(row, 'id', 'requestid')
        key = pick(row, 'customcachekey') or ident
        if ident is not None and key is not None:
            out[str(key)] = row
            out.setdefault(str(ident), row)
    return out


def has_completed_request(path, song_id):
    if path is None:
        return False
    with closing(sqlite3.connect(path)) as db:
        row = (requests(db) or {}).get(song_id)
        return row is not None and str(pick(row, 'state')) == '3'


def legacy_mapping(path, uid, grouped):
    mapping, valid = {}, {}
    with closing(sqlite3.connect(path)) as db:
        table = discover_cache_table(db, uid)
        db.row_factory = sqlite3.Row
        index = list(db.execute(f'SELECT * FROM {quote_identifier(table)}'))
        download_requests = requests(db)
        for row in index:
            cid = int(row['id']); key = str(row['key'])
            if cid not in grouped:
                continue
            req = (download_requests or {}).get(key)
            if download_requests is not None and (req is None or str(pick(req, 'state')) != '3'):
                continue
            song_id = str(pick(req, 'id', 'requestid') or key) if req is not None else key
            expected = content_length(pick(row, 'metadata'))
            if expected is None and req is not None:
                expected = positive_int(pick(req, 'contentlength')) or positive_int(pick(req, 'bytesdownloaded'))
            try:
                ordered = validate_spans(grouped[cid])
                if expected is not None and sum(s.size for s in ordered) != expected:
                    raise ExtractorError('download length does not match index')
            except ExtractorError as exc:
                warnings.warn(f'Skipping {song_id}: {exc}')
                continue
            mapping[cid] = song_id; valid[cid] = ordered
    return mapping, valid


def downloaded(row):
    # Official v14.0.0, v14.0.1 and v14.1.0 use kind=DOWNLOAD.
    if 'kind' in row.keys():
        return str(row['kind']).upper() == 'DOWNLOAD'
    value = pick(row, 'isdownloaded', 'downloaded', 'isdownload', 'isoffline', 'ismanualdownload')
    if value is not None:
        return str(value).lower() in ('1', 'true')
    value = pick(row, 'kind', 'type', 'cachetype', 'storagekind', 'source', 'category', 'ownership')
    if value is not None:
        return str(value).lower() in ('download', 'downloaded', 'offline', 'manual_download', 'manual')
    return positive_int(pick(row, 'downloadedat', 'datedownload', 'downloaddate', 'downloadtimestamp')) is not None


def resolve_file(bridge, paths, value, *, parent=None):
    if not isinstance(value, str) or not value or '\x00' in value or '\n' in value or value.startswith('content:'):
        return None
    if value.startswith('file://'):
        from urllib.parse import unquote, urlparse
        parsed = urlparse(value)
        if parsed.netloc not in ('', 'localhost'):
            return None
        value = unquote(parsed.path)
    if '..' in value.split('/'):
        return None
    root = paths.app_root
    # Only explicit paths inside the app or the configured download directory.
    bases = [parent, root + '/files', root, paths.download_dir, root + '/files/downloads', root + '/files/legacy-audio', root + '/files/audio']
    candidates = [value] if value.startswith('/') else [posixpath.join(base, value) for base in bases if base]
    allowed = [root.rstrip('/') + '/', paths.download_dir.rstrip('/') + '/']
    # Android user 0 exposes the same private data through two paths.
    if root.startswith('/data/user/0/'):
        allowed.append(root.replace('/data/user/0/', '/data/data/', 1).rstrip('/') + '/')
    elif root.startswith('/data/data/'):
        allowed.append(root.replace('/data/data/', '/data/user/0/', 1).rstrip('/') + '/')
    matches = {}
    for candidate in candidates:
        candidate = posixpath.normpath(candidate)
        if not any(candidate.startswith(prefix) for prefix in allowed):
            continue
        size = bridge.file_size(candidate)
        if size is not None and size > 0:
            matches[candidate] = size
    if len(matches) != 1:
        return None
    return next(iter(matches.items()))


def deduplicate_manifest_spans(bridge, spans):
    """Collapse same-range copies only when their actual bytes agree."""
    by_range = {}
    digests = {}
    def digest(span):
        key = (span.remote_path, span.size)
        if key not in digests:
            with tempfile.TemporaryFile() as output:
                bridge.copy_remote(span.remote_path, output)
                if output.tell() != span.size:
                    raise ExtractorError('duplicate span changed size during verification')
                output.seek(0)
                digests[key] = hashlib.file_digest(output, 'sha256').digest()
        return digests[key]
    for span in spans:
        key = (span.offset, span.size)
        original = by_range.get(key)
        if original is None:
            by_range[key] = span
        elif original.remote_path != span.remote_path and digest(original) != digest(span):
            raise ExtractorError(f'conflicting duplicate spans at byte {span.offset} (length {span.size})')
    return list(by_range.values())


def manifest_spans(bridge, paths, filename, cid, expected):
    try:
        doc = json.loads(bridge.read_small_file(filename))
    except BridgeTimeout:
        raise
    except (ValueError, UnicodeError, ExtractorError) as exc:
        raise ExtractorError(f'unreadable legacy manifest: {exc}') from exc
    entries = doc if isinstance(doc, list) else pick(doc, 'spans', 'segments', 'files') if isinstance(doc, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ExtractorError('empty or unsupported legacy manifest')
    spans = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ExtractorError('unsupported manifest entry')
        value = pick(entry, 'path', 'filepath', 'file', 'relativepath', 'sourcepath')
        resolved = resolve_file(bridge, paths, value, parent=posixpath.dirname(filename))
        if resolved is None:
            raise ExtractorError('missing or ambiguous manifest span')
        path, size = resolved
        offset = pick(entry, 'offset', 'position', 'start', 'startbyte')
        length = positive_int(pick(entry, 'length', 'size', 'bytelength', 'sizebytes'))
        try:
            offset = int(offset)
        except (TypeError, ValueError):
            raise ExtractorError('missing manifest offset')
        if length != size or offset < 0:
            raise ExtractorError('manifest span length or offset mismatch')
        spans.append(CacheSpan(cid, offset, 0, size, path))
    ordered = validate_spans(deduplicate_manifest_spans(bridge, spans))
    if expected is None and isinstance(doc, dict):
        expected = positive_int(pick(doc, 'contentlength', 'length', 'sizebytes', 'totallength', 'totalbytes'))
    if expected is None or sum(s.size for s in ordered) != expected:
        raise ExtractorError('manifest does not establish complete audio length')
    return ordered


def is_manifest(path):
    return path.endswith(('.json', '.manifest')) or '/legacy-audio/' in path


class ScanBridge:
    """Per-scan inventory and manifest cache; never reused for exporting audio."""
    def __init__(self, bridge, paths, progress):
        self.bridge = bridge
        self.sizes = {}
        self.roots = []
        self.manifests = {}
        self.progress = progress or (lambda message: None)
        if hasattr(bridge, 'file_inventory'):
            for root in dict.fromkeys([paths.app_root + '/files', paths.download_dir]):
                if any(root.startswith(r + '/') for r in self.roots):
                    continue
                self.progress(f'Indexing files in {root}…')
                try:
                    self.sizes.update(bridge.file_inventory(root))
                    self.roots.append(root)
                except BridgeTimeout:
                    raise
                except ExtractorError as exc:
                    self.progress(f'File index unavailable ({exc}); using individual checks.')

    def file_size(self, path):
        # The two user-0 paths alias the same Android app data.
        alias = (path.replace('/data/data/', '/data/user/0/', 1) if path.startswith('/data/data/')
                 else path.replace('/data/user/0/', '/data/data/', 1) if path.startswith('/data/user/0/') else path)
        for candidate in (path, alias):
            if candidate in self.sizes:
                return self.sizes[candidate]
        if any(candidate.startswith(root + '/') for candidate in (path, alias) for root in self.roots):
            return None
        return self.bridge.file_size(path)

    def prefetch(self, files):
        if not hasattr(self.bridge, 'read_manifest_batch'):
            return
        pending = {path: size for path, size in files.items() if 0 < size <= 4 * 1024 * 1024}
        entries = list(pending.items())
        for start in range(0, len(entries), 32):
            batch = dict(entries[start:start+32])
            self.progress(f'Reading migrated manifests {start+1}–{start+len(batch)} of {len(entries)}…')
            results = self.bridge.read_manifest_batch(batch)
            self.manifests.update(results)
            if len(results) != len(batch):
                self.progress(f'Batch read returned {len(results)}/{len(batch)} manifests; remaining files will be checked individually.')

    def copy_remote(self, path, output):
        return self.bridge.copy_remote(path, output)

    def read_small_file(self, path):
        if path in self.manifests:
            return self.manifests.pop(path)
        return self.bridge.read_small_file(path)


def kmp_spans(song_db, bridge, paths, *, progress=None):
    spans, mapping, seen = [], {}, set()
    with closing(sqlite3.connect(song_db)) as db:
        db.row_factory = sqlite3.Row
        schema = columns(db, 'cached_audio')
        ids = {'songid', 'mediaid', 'videoid', 'id'}
        files = {'filepath', 'path', 'localpath', 'relativepath', 'audiopath', 'filename', 'file', 'manifestpath'}
        flags = {'isdownloaded', 'downloaded', 'isdownload', 'isoffline', 'ismanualdownload', 'kind', 'type', 'cachetype', 'storagekind', 'source', 'category', 'ownership', 'downloadedat', 'datedownload', 'downloaddate', 'downloadtimestamp'}
        if not (ids & schema.keys() and files & schema.keys() and flags & schema.keys()):
            raise ExtractorError('Unrecognized KMP cached_audio schema. Columns: ' + ', '.join(schema.values()))
        rows = [row for row in db.execute('SELECT * FROM cached_audio') if downloaded(row)]
        report = progress or (lambda message: None)
        report(f'Found {len(rows)} offline catalog entries; checking audio files…')
        bridge = ScanBridge(bridge, paths, report)
        resolved_rows = {}
        manifests = {}
        for cid, row in enumerate(rows):
            if cid % 25 == 0:
                report(f'Locating audio {cid+1}/{len(rows)}…')
            value = pick(row, 'manifestpath', 'filepath', 'path', 'localpath', 'relativepath', 'audiopath', 'filename', 'file')
            resolved = resolve_file(bridge, paths, value)
            resolved_rows[cid] = resolved
            if resolved and is_manifest(resolved[0]):
                manifests[resolved[0]] = resolved[1]
        bridge.prefetch(manifests)
        for cid, row in enumerate(rows):
            if cid % 25 == 0:
                report(f'Validating audio {cid+1}/{len(rows)}…')
            song_id = pick(row, 'songid', 'mediaid', 'videoid', 'id')
            if song_id is None or str(song_id) in seen:
                continue
            song_id = str(song_id)
            value = pick(row, 'manifestpath', 'filepath', 'path', 'localpath', 'relativepath', 'audiopath', 'filename', 'file')
            expected = positive_int(pick(row, 'contentlength', 'sizebytes', 'filesize', 'bytelength', 'length', 'size', 'bytes'))
            try:
                resolved = resolved_rows[cid]
                if resolved is None:
                    raise ExtractorError('missing, external or ambiguous audio path')
                path, size = resolved
                if is_manifest(path):
                    ordered = manifest_spans(bridge, paths, path, cid, expected)
                else:
                    if expected is None or expected != size:
                        raise ExtractorError('audio file length differs from catalog')
                    ordered = [CacheSpan(cid, 0, 0, size, path)]
                spans.extend(ordered); mapping[cid] = song_id; seen.add(song_id)
            except BridgeTimeout:
                raise
            except ExtractorError as exc:
                warnings.warn(f'Skipping {song_id}: {exc}')
    if progress:
        progress(f'Validated {len(mapping)} complete downloads.')
    return spans, mapping


def has_download_index(path):
    with closing(sqlite3.connect(path)) as db:
        return bool(columns(db, 'ExoPlayerDownloads'))


def enrich_kmp_tracks(song_db, tracks, spans, mapping):
    """The KMP catalog retains metadata even when the library song is missing."""
    by_id = {t.song_id: t for t in tracks}
    by_cache = {}
    for span in spans:
        by_cache.setdefault(span.cache_id, []).append(span)
    wanted = {sid: cid for cid, sid in mapping.items()}
    with closing(sqlite3.connect(song_db)) as db:
        db.row_factory = sqlite3.Row
        for row in db.execute('SELECT * FROM cached_audio'):
            sid = str(pick(row, 'songid', 'mediaid', 'videoid', 'id'))
            if sid not in wanted or not downloaded(row):
                continue
            title = pick(row, 'title', 'songtitle')
            track = by_id.get(sid)
            if track is None:
                if not title:
                    continue
                cid = wanted[sid]
                track = Track(cid, sid, str(title), None, None, None, None, spans=by_cache[cid])
                by_id[sid] = track
            if not track.artists:
                artist = meaningful_metadata(pick(row, 'artist', 'artistname'), 'artist')
                if artist:
                    track.artists = [artist]; track.artist_source = 'cached_audio'
            if not track.album:
                track.album = meaningful_metadata(pick(row, 'album', 'albumname'), 'album')
                if track.album:
                    track.album_source = 'cached_audio'
            cached_cover = pick(row, 'thumbnailurl', 'artworkurl')
            if cached_cover and track.thumbnail_url and cached_cover != track.thumbnail_url:
                track.alternate_artwork_urls.append(str(cached_cover))
            track.thumbnail_url = track.thumbnail_url or cached_cover
    return list(by_id.values())
