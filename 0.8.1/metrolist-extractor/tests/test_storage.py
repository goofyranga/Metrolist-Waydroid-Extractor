import json
import shutil
import sqlite3
import struct
import tempfile
import unittest
import warnings
from pathlib import Path

from metrolist_extractor.core import AndroidBridge, CacheSpan, Extractor, ExtractorError, resolve_paths
from metrolist_extractor.storage import content_length, legacy_mapping


class FixtureBridge:
    def __init__(self, root):
        self.root = root
    def discover_app_roots(self, package):
        return [str(self.root)]
    def path_exists(self, path, kind='e'):
        return Path(path).is_file() if kind == 'f' else Path(path).is_dir() if kind == 'd' else Path(path).exists()
    def file_size(self, path):
        return Path(path).stat().st_size if Path(path).is_file() else None
    def read_small_file(self, path):
        return Path(path).read_bytes()
    def snapshot_database(self, remote, local, label):
        shutil.copyfile(remote, local)
    def copy_remote(self, remote, output):
        with open(remote, 'rb') as source:
            shutil.copyfileobj(source, output)


class LocalAndroidBridge(AndroidBridge):
    # Exercise actual subprocess pipes using host tools, not a fake reader.
    def __init__(self):
        self.prefix = []


class BridgeReadTests(unittest.TestCase):
    def test_read_small_file_real_subprocess(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'manifest.json'
            payload = b'{"spans": []}\n'
            path.write_bytes(payload)
            self.assertEqual(LocalAndroidBridge().read_small_file(str(path)), payload)

    def test_inventory_and_batch_real_subprocess(self):
        with tempfile.TemporaryDirectory() as root:
            a = Path(root) / 'a.json'; a.write_bytes(b'{}')
            b = Path(root) / 'b with spaces.json'; b.write_bytes(b'[]')
            bridge = LocalAndroidBridge()
            self.assertEqual(bridge.file_inventory(root), {str(a): 2, str(b): 2})
            self.assertEqual(bridge.read_manifest_batch({str(a): 2, str(b): 2}),
                             {str(a): b'{}', str(b): b'[]'})
            self.assertEqual(bridge.read_manifest_batch({str(a): 3}), {})

    def test_bridge_timeout_is_actionable(self):
        import subprocess
        from unittest.mock import patch
        from metrolist_extractor.core import BridgeTimeout
        with patch('subprocess.run', side_effect=subprocess.TimeoutExpired('find', 60)):
            with self.assertRaisesRegex(BridgeTimeout, '60 seconds'):
                LocalAndroidBridge().file_inventory('/tmp')

    def test_changed_file_length_rejected(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'manifest.json'
            path.write_bytes(b'{}')
            bridge = LocalAndroidBridge()
            with patch.object(bridge, 'file_size', return_value=3):
                with self.assertRaisesRegex(ExtractorError, 'size changed'):
                    bridge.read_small_file(str(path))


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'app'
        (self.root / 'databases').mkdir(parents=True)
        (self.root / 'files').mkdir()
        self.db = self.root / 'databases/song.db'
        self.bridge = FixtureBridge(self.root)
        with sqlite3.connect(self.db) as db:
            db.executescript('''CREATE TABLE song(id TEXT PRIMARY KEY, title TEXT, customTitle TEXT, customArtist TEXT, isDownloaded INTEGER);
                INSERT INTO song VALUES ('song1','Original','Edited title','Edited artist',0);
                CREATE TABLE cached_audio(songId TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL, album TEXT, thumbnailUrl TEXT, filePath TEXT NOT NULL, mimeType TEXT, fileSize INTEGER NOT NULL, cachedAt INTEGER NOT NULL, lastAccessedAt INTEGER NOT NULL, cacheLocation TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'CACHE');''')
    def insert(self, sid, path, size, kind='DOWNLOAD'):
        with sqlite3.connect(self.db) as db:
            db.execute('INSERT INTO cached_audio VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)', (sid, 'Catalog title', 'Catalog artist', 'Catalog album', 'https://example.invalid/cover.jpg', str(path), 'audio/opus', size, 'PRIVATE', kind))
    def write(self, name, data):
        path = self.root / 'files' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path
    def scan(self):
        return Extractor(self.bridge, resolve_paths(self.bridge)).scan(self.base / 'snapshot')
    def make_stale_default(self):
        audio = self.write('audio.opus', b'abc')
        self.insert('song1', audio, 3)
        alternate = self.db.with_name('metrolist.db')
        self.db.rename(alternate)
        with sqlite3.connect(self.db) as db:
            db.execute('CREATE TABLE song(id TEXT PRIMARY KEY, title TEXT)')
        self.bridge.file_inventory = lambda directory: {
            str(p): p.stat().st_size for p in Path(directory).rglob('*') if p.is_file()}
        return alternate

    def test_stale_default_database_recovers_alternate_catalog(self):
        alternate = self.make_stale_default()
        messages = []
        tracks = Extractor(self.bridge, resolve_paths(self.bridge)).scan(self.base / 'snapshot', progress=messages.append)
        self.assertEqual([t.song_id for t in tracks], ['song1'])
        self.assertIn(f'Using alternate catalog: {alternate}', messages)

    def test_explicit_database_is_not_overridden(self):
        self.make_stale_default()
        paths = resolve_paths(self.bridge, song_db=str(self.db))
        with self.assertWarnsRegex(UserWarning, 'explicit --song-db'):
            self.assertEqual(Extractor(self.bridge, paths).scan(self.base / 'snapshot'), [])

    def test_ambiguous_alternate_catalogs_are_not_guessed(self):
        alternate = self.make_stale_default()
        shutil.copyfile(alternate, alternate.with_name('another.db'))
        with self.assertWarnsRegex(UserWarning, 'Multiple v14 catalogs'):
            self.assertEqual(self.scan(), [])

    def test_official_v14_catalog_fields_and_download_filter(self):
        path = self.write('download/audio.opus', b'abc')
        self.insert('song1', path, 3)
        self.insert('cached', path, 3, 'CACHE')
        self.insert('truncated', path, 4)
        self.insert('catalog-only', self.write('other.m4a', b'abcde'), 5)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            tracks = {t.song_id: t for t in self.scan()}
        self.assertEqual(set(tracks), {'song1', 'catalog-only'})
        self.assertEqual(tracks['song1'].title, 'Edited title')
        self.assertEqual(tracks['song1'].artist, 'Edited artist')
        self.assertEqual(tracks['catalog-only'].artist, 'Catalog artist')
        self.assertEqual(tracks['catalog-only'].album, 'Catalog album')
    def test_migrated_manifest(self):
        a = self.write('download/1.exo', b'ab')
        b = self.write('download/2.exo', b'cde')
        manifest = self.write('legacy-audio/song1.json', json.dumps({'spans':[{'path':str(b),'offset':2,'length':3},{'path':str(a),'offset':0,'length':2}]}).encode())
        self.insert('song1', manifest, 5)
        # Use the actual AndroidBridge manifest reader, backed by local cat.
        self.bridge.read_small_file = LocalAndroidBridge().read_small_file
        track, = self.scan()
        self.assertEqual([s.size for s in track.spans], [2,3])
    def test_large_library_uses_batched_reads(self):
        from unittest.mock import Mock
        actual = LocalAndroidBridge()
        self.bridge.file_inventory = Mock(side_effect=actual.file_inventory)
        self.bridge.read_manifest_batch = Mock(side_effect=actual.read_manifest_batch)
        self.bridge.file_size = Mock(side_effect=AssertionError('unexpected individual stat'))
        self.bridge.read_small_file = Mock(side_effect=AssertionError('unexpected individual cat'))
        for i in range(65):
            span = self.write(f'download/{i}.exo', b'abc')
            manifest = self.write(f'legacy-audio/{i}.json', json.dumps({'spans':[{'path':str(span),'offset':0,'length':3}]}).encode())
            self.insert(f'song{i}', manifest, 3)
        messages = []
        paths = resolve_paths(self.bridge)
        tracks = Extractor(self.bridge, paths).scan(self.base / 'snapshot', progress=messages.append)
        self.assertEqual(len(tracks), 65)
        self.assertEqual(self.bridge.file_inventory.call_count, 1)
        self.assertEqual(self.bridge.read_manifest_batch.call_count, 3)
        self.assertTrue(any('65 complete downloads' in message for message in messages))

    def test_identical_duplicate_migrated_spans(self):
        a = self.write('download/a.exo', b'ab')
        b = self.write('download/b.exo', b'ab')
        c = self.write('download/c.exo', b'cde')
        manifest = self.write('legacy-audio/song1.json', json.dumps({'spans':[
            {'path':str(a),'offset':0,'length':2},
            {'path':str(a),'offset':0,'length':2},
            {'path':str(b),'offset':0,'length':2},
            {'path':str(c),'offset':2,'length':3}]}).encode())
        self.insert('song1', manifest, 5)
        self.bridge.copy_remote = LocalAndroidBridge().copy_remote
        track, = self.scan()
        self.assertEqual([s.size for s in track.spans], [2,3])

    def test_conflicting_duplicate_migrated_spans_rejected(self):
        a = self.write('a.exo', b'ab')
        b = self.write('b.exo', b'ac')
        manifest = self.write('legacy-audio/song1.json', json.dumps({'spans':[
            {'path':str(a),'offset':0,'length':2},
            {'path':str(b),'offset':0,'length':2}]}).encode())
        self.insert('song1', manifest, 2)
        with self.assertWarnsRegex(UserWarning, 'conflicting duplicate spans'):
            self.assertEqual(self.scan(), [])

    def test_different_length_overlap_rejected(self):
        a = self.write('a.exo', b'ab')
        b = self.write('b.exo', b'abc')
        manifest = self.write('legacy-audio/song1.json', json.dumps({'spans':[
            {'path':str(a),'offset':0,'length':2},
            {'path':str(b),'offset':0,'length':3}]}).encode())
        self.insert('song1', manifest, 3)
        with self.assertWarnsRegex(UserWarning, 'overlap'):
            self.assertEqual(self.scan(), [])

    def test_gapped_manifest_skipped(self):
        a = self.write('a.exo', b'ab')
        manifest = self.write('legacy-audio/song1.json', json.dumps({'spans':[{'path':str(a),'offset':1,'length':2}]}).encode())
        self.insert('song1', manifest, 2)
        with self.assertWarns(UserWarning):
            self.assertEqual(self.scan(), [])
    def test_external_file_not_used_by_default(self):
        path = self.base / 'outside.opus'; path.write_bytes(b'abc')
        self.insert('song1', path, 3)
        with self.assertWarns(UserWarning):
            self.assertEqual(self.scan(), [])
    def test_unknown_schema_reported(self):
        with sqlite3.connect(self.db) as db:
            db.execute('DROP TABLE cached_audio')
            db.execute('CREATE TABLE cached_audio(foo TEXT)')
        with self.assertRaisesRegex(ExtractorError, 'Unrecognized KMP'):
            self.scan()
    def test_legacy_request_state_and_length(self):
        dbpath = self.base / 'exo.db'
        with sqlite3.connect(dbpath) as db:
            db.executescript('''CREATE TABLE ExoPlayerCacheIndexa(id INTEGER, key TEXT, metadata BLOB);
                CREATE TABLE ExoPlayerDownloads(id TEXT, custom_cache_key TEXT, state INTEGER, content_length INTEGER, bytes_downloaded INTEGER);
                INSERT INTO ExoPlayerCacheIndexa VALUES(1,'custom',X''),(2,'partial',X''),(3,'short',X'');
                INSERT INTO ExoPlayerDownloads VALUES('song1','custom',3,4,4),('partial',NULL,2,4,2),('short',NULL,3,6,6);''')
        grouped = {i:[CacheSpan(i,0,0,4,f'/x/{i}')] for i in (1,2,3)}
        with self.assertWarns(UserWarning):
            mapping, valid = legacy_mapping(dbpath,'a',grouped)
        self.assertEqual(mapping,{1:'song1'})
        self.assertEqual(list(valid),[1])
    def test_media3_length_parser(self):
        blob = struct.pack('>iH',1,7)+b'exo_len'+struct.pack('>iq',8,1234)
        self.assertEqual(content_length(blob),1234)
        self.assertIsNone(content_length(blob[:-1]))

if __name__ == '__main__':
    unittest.main()
