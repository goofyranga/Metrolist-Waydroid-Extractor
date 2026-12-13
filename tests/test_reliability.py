import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch
import base64

from metrolist_extractor import cli
from metrolist_extractor.config import Settings
from metrolist_extractor.core import AndroidBridge, Artwork, CacheSpan, Extractor, ExtractorError, Track, download_artwork

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')


def track():
    return Track(1, 'abcdefghijk', 'Song', 'Album', 2026, 1, 'https://example.invalid/song.png', ['Artist'], [])


class ReliabilityTests(unittest.TestCase):
    def test_missing_waydroid_aborts_before_shell(self):
        bridge = AndroidBridge(waydroid='nonexistent-waydroid')
        with patch('shutil.which', return_value=None), patch.object(bridge, 'run') as run:
            ok, detail = bridge.is_available()
        self.assertFalse(ok)
        self.assertIn('Waydroid executable not found', detail)
        run.assert_not_called()

    def test_unreachable_bridge_blocks_export(self):
        bridge = Mock()
        bridge.is_available.return_value = (False, 'container stopped')
        with patch('shutil.which', return_value='/tool'), patch.object(cli, 'configured_paths') as paths:
            with self.assertRaisesRegex(ExtractorError, 'No extraction started'):
                cli.command_export(bridge, Settings(), cli.parser().parse_args(['export', '--yes']))
        paths.assert_not_called()

    def test_retry_transient_artwork_error(self):
        response = Mock()
        response.headers = {}
        response.read.return_value = PNG
        context = Mock()
        context.__enter__ = Mock(return_value=response)
        context.__exit__ = Mock(return_value=False)
        with patch('urllib.request.urlopen', side_effect=[urllib.error.URLError('temporary failure'), context]) as get, patch('time.sleep'):
            self.assertEqual(download_artwork('https://example.invalid/a.png').data, PNG)
        self.assertEqual(get.call_count, 2)

    def test_alternate_artwork_before_video(self):
        t = track()
        t.alternate_artwork_urls = ['https://example.invalid/album.png']
        extractor = Extractor(Mock())
        extractor.video_artwork = True
        with patch.object(extractor, '_get_artwork_url', side_effect=[ExtractorError('404'), Artwork(PNG, 'image/png', t.alternate_artwork_urls[0])]) as get:
            self.assertEqual(extractor.get_artwork(t).source_url, t.alternate_artwork_urls[0])
        self.assertEqual(get.call_count, 2)

    def test_video_thumbnail_is_opt_in(self):
        t = track(); t.thumbnail_url = None
        extractor = Extractor(Mock())
        with patch.object(extractor, '_get_artwork_url') as get:
            with self.assertRaisesRegex(ExtractorError, 'fallback is disabled'):
                extractor.get_artwork(t)
            get.assert_not_called()
            extractor.video_artwork = True
            extractor.get_artwork(t)
            get.assert_called_once_with('https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg')

    def test_wizard_defaults_and_repair_selection(self):
        args = cli.parser().parse_args(['export'])
        # directory, repair, cover policy, fallback, metadata, advanced, confirm
        with patch('builtins.input', side_effect=['', '2', '', '', '', '', '']), contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(cli.export_wizard(Settings(), args))
        self.assertTrue(args.repair_artwork)
        self.assertFalse(args.overwrite)
        self.assertTrue(args.no_genre_lookup)
        self.assertFalse(args.video_artwork)

    def test_wizard_short_defaults(self):
        args = cli.parser().parse_args(['export'])
        with patch('builtins.input', side_effect=[''] * 7) as prompt, contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(cli.export_wizard(Settings(), args))
        self.assertEqual(prompt.call_count, 7)
        self.assertTrue(args.no_genre_lookup)
        self.assertEqual(args.jobs, 4)
        self.assertFalse(args.fail_fast)

    def test_no_downloads_does_not_open_wizard(self):
        from metrolist_extractor.core import MetrolistPaths
        bridge = Mock(); bridge.is_available.return_value = (True, 'ready')
        paths = MetrolistPaths('/app', '/app/databases', '/app/files/download', '/app/databases/song.db', None)
        with tempfile.TemporaryDirectory() as tmp:
            args = cli.parser().parse_args(['export', '-o', tmp])
            with patch.object(cli, 'scan', return_value=[]), patch.object(cli, 'configured_paths', return_value=paths), patch.object(cli, 'export_wizard') as wizard, patch('shutil.which', return_value='/tool'), contextlib.redirect_stdout(io.StringIO()), patch.object(cli.sys.stdin, 'isatty', return_value=True), patch.object(cli.sys.stdout, 'isatty', return_value=True):
                self.assertEqual(cli.command_export(bridge, Settings(), args), 1)
                wizard.assert_not_called()
            report = json.loads(next(Path(tmp).glob('metrolist-report-*.json')).read_text())
            self.assertEqual(report['configured_song_db'], paths.song_db)

    def test_report_captures_track_failure_and_scan_warning(self):
        bridge = Mock(); bridge.is_available.return_value = (True, 'ready')
        t = track()
        import warnings
        def fake_scan(*_):
            warnings.warn('Skipping abc: missing file')
            return [t]
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            args = cli.parser().parse_args(['export', '--yes', '--no-online-metadata', '-o', tmp, '--jobs', '1'])
            with patch.object(cli, 'scan', side_effect=fake_scan), patch.object(cli, 'configured_paths'), patch.object(cli, 'Extractor') as extractor, patch('shutil.which', return_value='/tool'), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                extractor.return_value.export_track.side_effect = ExtractorError('read failed')
                self.assertEqual(cli.command_export(bridge, Settings(), args), 1)
            report = json.loads(next(dest.glob('metrolist-report-*.json')).read_text())
            self.assertEqual(report['failed'], 1)
            self.assertEqual(report['tracks'][0]['reason'], 'read failed')
            self.assertIn('Skipping abc: missing file', report['scan_warnings'])

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
    def test_repair_preserves_original_on_failure_then_repairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'audio.webm'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=duration=0.1','-c:a','libopus',str(source)],check=True)
            bridge = Mock()
            bridge.copy_remote.side_effect = lambda _, out: out.write(source.read_bytes())
            t = track(); t.spans = [CacheSpan(1,0,0,source.stat().st_size,'source')]
            ex = Extractor(bridge)
            result = ex.export_track(t, root/'out', embed_artwork=False)
            original = result.path.read_bytes()
            ex.repair_artwork = True
            with patch.object(ex,'get_artwork',side_effect=ExtractorError('offline')):
                with self.assertRaisesRegex(ExtractorError,'offline'):
                    ex.export_track(t,root/'out')
            self.assertEqual(result.path.read_bytes(),original)
            with patch.object(ex,'get_artwork',return_value=Artwork(PNG,'image/png','https://example.invalid/cover')):
                fixed = ex.export_track(t,root/'out')
                self.assertTrue(fixed.artwork_embedded)
                with self.assertRaises(FileExistsError):
                    ex.export_track(t,root/'out')
            t.song_id = 'other-song'
            with self.assertRaisesRegex(ExtractorError, 'matching Metrolist song ID'):
                ex.export_track(t,root/'out')

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
    def test_embedding_failure_retries_without_artwork(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'audio.webm'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=duration=0.1','-c:a','libopus',str(source)],check=True)
            bridge = Mock(); bridge.copy_remote.side_effect = lambda _,out: out.write(source.read_bytes())
            t=track(); t.spans=[CacheSpan(1,0,0,source.stat().st_size,'source')]
            ex=Extractor(bridge)
            with patch.object(ex,'get_artwork',return_value=Artwork(PNG,'image/png','https://example.invalid/cover')), patch('metrolist_extractor.core.verify_artwork',return_value=False):
                result=ex.export_track(t,root/'out')
            self.assertFalse(result.artwork_embedded)
            self.assertIn('embedding failed',result.artwork_warning)
            self.assertTrue(result.path.is_file())

if __name__ == '__main__': unittest.main()
