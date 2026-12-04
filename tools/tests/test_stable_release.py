"""Exercise stable promotion failures with an in-memory registry; no publishing."""
import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    'promote_stable', Path(__file__).resolve().parents[1] / 'promote_stable.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
REVISION = 'a' * 40


class StableReleaseTests(unittest.TestCase):
    def setUp(self):
        self.old = {image: 'sha256:' + str(i + 1) * 64
                    for i, image in enumerate(release.IMAGES)}
        self.new = {image: 'sha256:' + str(i + 4) * 64
                    for i, image in enumerate(release.IMAGES)}
        self.registry = {image + ':stable': value for image, value in self.old.items()}
        self.registry.update({image + ':sha-' + REVISION: value
                              for image, value in self.new.items()})
        self.writes = []
        self.patchers = [
            patch.object(release, 'command', return_value=REVISION + '\trefs/heads/main\n'),
            patch.object(release, 'digest', side_effect=self.read),
            patch.object(release, 'tag', side_effect=self.write),
            patch('builtins.print'),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def read(self, reference, *, optional=False):
        if optional:
            return self.registry.get(reference)
        return self.registry[reference]

    def write(self, image, target):
        self.writes.append((image, target))
        self.registry[image + ':stable'] = target

    def assert_previous_release(self):
        for image, value in self.old.items():
            self.assertEqual(self.registry[image + ':stable'], value)

    def test_promotes_all_images_by_resolved_digest(self):
        release.promote(REVISION)
        for image, value in self.new.items():
            self.assertEqual(self.registry[image + ':stable'], value)
        self.assertEqual(self.writes, list(self.new.items()))

    def test_first_release_without_stable_tags(self):
        for image in release.IMAGES:
            del self.registry[image + ':stable']
        release.promote(REVISION)
        for image, value in self.new.items():
            self.assertEqual(self.registry[image + ':stable'], value)

    def test_missing_source_does_not_change_any_stable_tag(self):
        del self.registry[release.IMAGES[-1] + ':sha-' + REVISION]
        with self.assertRaises(KeyError):
            release.promote(REVISION)
        self.assertEqual(self.writes, [])
        self.assert_previous_release()

    def test_old_build_cannot_replace_current_main(self):
        release.command.return_value = 'b' * 40 + '\trefs/heads/main\n'
        release.promote(REVISION)
        release.digest.assert_not_called()
        self.assertEqual(self.writes, [])

    def test_lost_response_rolls_back_even_the_failing_write(self):
        def lose_response(image, target):
            self.write(image, target)
            if image == release.IMAGES[1] and target == self.new[image]:
                raise RuntimeError('Connection lost after registry accepted tag')
        release.tag.side_effect = lose_response
        with self.assertRaisesRegex(RuntimeError, 'previous stable digests restored'):
            release.promote(REVISION)
        self.assert_previous_release()

    def test_wrong_digest_after_promotion_restores_all_images(self):
        def wrong_tag(image, target):
            self.write(image, target)
            if image == release.IMAGES[-1] and target == self.new[image]:
                self.registry[image + ':stable'] = 'sha256:' + 'f' * 64
        release.tag.side_effect = wrong_tag
        with self.assertRaisesRegex(RuntimeError, 'previous stable digests restored'):
            release.promote(REVISION)
        self.assert_previous_release()

    def test_rollback_failure_is_reported_and_other_images_are_restored(self):
        def unavailable(image, target):
            if image == release.IMAGES[1]:
                raise RuntimeError('Registry unavailable')
            self.write(image, target)
        release.tag.side_effect = unavailable
        with self.assertRaisesRegex(RuntimeError, 'incomplete; use a pinned bundle'):
            release.promote(REVISION)
        self.assertEqual(self.registry[release.IMAGES[0] + ':stable'],
                         self.old[release.IMAGES[0]])

    def test_first_release_failure_is_not_reported_as_successful_rollback(self):
        for image in release.IMAGES:
            del self.registry[image + ':stable']
        release.tag.side_effect = RuntimeError('Registry unavailable')
        with self.assertRaisesRegex(RuntimeError, 'incomplete; use a pinned bundle'):
            release.promote(REVISION)


class InspectTests(unittest.TestCase):
    def test_reads_top_level_multi_arch_digest(self):
        with patch.object(release, 'command', return_value=(
            'Name: image:stable\nMediaType: application/vnd.oci.image.index.v1+json\n'
            'Digest: sha256:' + 'a' * 64 + '\nManifests:\n  Name: child@sha256:' + 'b' * 64)):
            self.assertEqual(release.digest('image:stable'), 'sha256:' + 'a' * 64)

    def test_only_missing_manifest_is_optional(self):
        for error in ('unauthorized', 'connection refused', 'manifest unknown'):
            with self.subTest(error=error), patch.object(release, 'command',
                    side_effect=subprocess.CalledProcessError(1, 'inspect', stderr=error)):
                if error == 'manifest unknown':
                    self.assertIsNone(release.digest('image:stable', optional=True))
                else:
                    with self.assertRaises(subprocess.CalledProcessError):
                        release.digest('image:stable', optional=True)


if __name__ == '__main__':
    unittest.main()
