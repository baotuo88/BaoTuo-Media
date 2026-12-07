"""Advisory coverage includes production-only and build-only dependencies."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


spec = importlib.util.spec_from_file_location(
    'dependency_locks', Path(__file__).resolve().parents[1] / 'dependency_locks.py')
locks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(locks)


class DependencyLocksTests(unittest.TestCase):
    def test_actual_release_includes_news_and_build_packages(self):
        pins = locks.python_pins(Path(__file__).resolve().parents[2])
        for name in ('trafilatura', 'newspaper4k', 'jieba', 'setuptools', 'wheel', 'pytest'):
            self.assertIn(name, pins)
        self.assertEqual(pins['python-dateutil'], '2.9.0.post0')

    def test_differing_names_normalize_and_conflicting_versions_stop_scan(self):
        with TemporaryDirectory(prefix='baotuo-locks-') as directory:
            root = Path(directory)
            (root / 'backend').mkdir()
            for name in locks.LOCKS:
                (root / 'backend' / name).write_text('', encoding='utf-8')
            (root / 'backend/requirements.txt').write_text('Some_Package==1.0\n', encoding='utf-8')
            (root / 'backend/requirements-test.txt').write_text('some-package==2.0\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'Conflicting Python pins'):
                locks.python_pins(root)

    def test_missing_release_lock_cannot_silently_reduce_coverage(self):
        with TemporaryDirectory(prefix='baotuo-locks-') as directory:
            root = Path(directory)
            (root / 'backend').mkdir()
            (root / 'backend/requirements-test.txt').write_text('pytest==9.0\n', encoding='utf-8')
            with self.assertRaises(FileNotFoundError):
                locks.python_pins(root)
