"""Local config precedence, relocation and no implicit research-data loading."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from environment import resolve_environment


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.cwd = self.base / 'new-project'
        self.cwd.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def config(self, parent, name='video-research.local.json', **values):
        parent.mkdir(parents=True, exist_ok=True)
        path = parent / name
        path.write_text(json.dumps(values), encoding='utf-8')
        return path

    def test_no_config_discovers_only_current_project(self):
        self.config(self.base, tools={'collect_python': 'old-project/python'})
        candidate = self.cwd / '.venv/Scripts/python.exe'
        candidate.parent.mkdir(parents=True)
        candidate.touch()
        result = resolve_environment(cwd=self.cwd, environ={})
        self.assertIsNone(result['config'])
        self.assertEqual(result['libraries'], [])
        self.assertEqual(result['tools']['collect_python']['path'], str(candidate.resolve()))

    def test_explicit_wins_and_relative_paths_belong_to_config(self):
        default = self.config(self.cwd, tools={'collect_python': 'default'})
        env_file = self.config(self.base / 'env', tools={'collect_python': 'env'})
        explicit = self.config(self.base / 'personal', tools={'collect_python': 'tools/python'})
        result = resolve_environment(explicit, cwd=self.cwd,
                                     environ={'VIDEO_RESEARCH_CONFIG': str(env_file)})
        self.assertEqual(result['tools']['collect_python']['path'], str((explicit.parent / 'tools/python').resolve()))
        self.assertFalse(result['tools']['collect_python']['exists'])
        self.assertEqual(resolve_environment(cwd=self.cwd, environ={'VIDEO_RESEARCH_CONFIG':str(env_file)})['config'], str(env_file))
        self.assertEqual(resolve_environment(cwd=self.cwd, environ={})['config'], str(default))

    def test_missing_or_invalid_config_never_silently_falls_back(self):
        self.config(self.cwd)
        with self.assertRaises(FileNotFoundError):
            resolve_environment(self.base / 'absent.json', cwd=self.cwd, environ={})
        bad = self.config(self.base, 'bad.json', credentials={'token': 'not-accepted'})
        with self.assertRaises(ValueError):
            resolve_environment(bad, cwd=self.cwd, environ={})
        bad.write_text('[]', encoding='utf-8')
        with self.assertRaises(ValueError):
            resolve_environment(bad, cwd=self.cwd, environ={})

    def test_libraries_are_listed_without_reading_or_executing_them(self):
        path = self.config(self.base / 'personal', libraries=[{'name':'old','report':'absent/private.json'}],
                           tools={'collect_python': 'not-a-command --flag'})
        with patch.object(Path, 'read_text', return_value=path.read_text(encoding='utf-8')) as read:
            result = resolve_environment(path, cwd=self.cwd, environ={})
        self.assertEqual(read.call_count, 1)
        self.assertEqual(result['libraries'][0]['report'], str((path.parent/'absent/private.json').resolve()))
        self.assertFalse(result['tools']['collect_python']['exists'])

    def test_ambiguous_library_and_bad_paths_are_rejected(self):
        for libraries in ([{'name':'x','root':'a','report':'b'}],
                          [{'name':'x','root':'a'}, {'name':'x','root':'b'}],
                          [{'name':'x'}], ['unexpected']):
            path = self.config(self.cwd, libraries=libraries)
            with self.assertRaises(ValueError):
                resolve_environment(path, cwd=self.cwd, environ={})
        path = self.config(self.cwd, tools={'collect_python': ''})
        with self.assertRaises(ValueError):
            resolve_environment(path, cwd=self.cwd, environ={})


if __name__ == '__main__':
    unittest.main()
