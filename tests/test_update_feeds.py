"""JSON feed strategies, commit pinning and combined updater behavior."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('feed_updater_cli', ROOT / 'scripts/update-apk.py')
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)
import update_feeds as feeds


class Strategies(unittest.TestCase):
    def test_expands_release_in_tag_branch_and_pattern(self):
        for strategy, field, value, expected in [
            ('tag', 'tag', 'v{release}', 'v25.12.7'),
            ('latest-tag', 'pattern', 'v{release}.*', 'v25.12.7.*'),
            ('branch', 'branch', 'openwrt-{release}', 'openwrt-25.12.7'),
        ]:
            with self.subTest(strategy=strategy):
                self.assertEqual(feeds.update_policy({'strategy': strategy, field: value},
                                                     '25.12.7'), (strategy, expected))

    def test_latest_tag_has_default_pattern(self):
        self.assertEqual(feeds.update_policy({'strategy': 'latest-tag'}, '25.12.7'),
                         ('latest-tag', '*'))

    def test_invalid_policies_are_rejected(self):
        for policy in [None, False, {}, {'strategy': []}, {'strategy': 'typo'},
                       {'strategy': 'tag'}, {'strategy': 'branch', 'branch': ''},
                       {'strategy': 'latest-tag', 'pattern': 3},
                       {'strategy': 'latest-tag', 'prerelease': True},
                       {'strategy': 'tag', 'tag': 'v{relase}'}]:
            with self.subTest(policy=policy), self.assertRaises(RuntimeError):
                feeds.update_policy(policy, '25.12.7')

    def test_latest_tag_uses_numeric_versions_and_ignores_prereleases_and_branches(self):
        refs = {f'refs/tags/{tag}': 'a' * 40 for tag in [
            'v4.2.9', 'v4.2.43', 'v4.3.2', 'v5.0.0-rc1', 'SNAPSHOT', 'archive/v99.0.0',
        ]}
        refs['refs/heads/v99.0.0'] = 'b' * 40
        self.assertEqual(feeds.select_ref(refs, 'latest-tag', 'v*'), 'refs/tags/v4.3.2')
        self.assertEqual(feeds.select_ref(refs, 'latest-tag', 'v4.2.*'), 'refs/tags/v4.2.43')

    def test_versions_without_v_prefix_are_supported(self):
        refs = {'refs/tags/1.9.9': 'a' * 40, 'refs/tags/1.10.0': 'b' * 40}
        self.assertEqual(feeds.select_ref(refs, 'latest-tag', '*'), 'refs/tags/1.10.0')

    def test_explicit_tag_and_branch_with_same_name_do_not_collide(self):
        refs = {'refs/tags/stable': 'a' * 40, 'refs/heads/stable': 'b' * 40}
        self.assertEqual(feeds.select_ref(refs, 'tag', 'stable'), 'refs/tags/stable')
        self.assertEqual(feeds.select_ref(refs, 'branch', 'stable'), 'refs/heads/stable')

    def test_missing_ref_or_stable_version_fails_without_fallback(self):
        refs = {'refs/tags/v2.0.0-rc1': 'a' * 40, 'refs/heads/main': 'b' * 40}
        for strategy, selector in [('tag', 'v1.0.0'), ('branch', 'stable'),
                                   ('latest-tag', 'v*')]:
            with self.subTest(strategy=strategy), self.assertRaises(RuntimeError):
                feeds.select_ref(refs, strategy, selector)


class RemoteRefs(unittest.TestCase):
    def test_annotated_tags_are_peeled_to_commits_regardless_of_ref_order(self):
        lines = [f"{'a' * 40}\trefs/tags/v1.0.0", f"{'b' * 40}\trefs/tags/v1.0.0^{{}}",
                 f"{'c' * 40}\trefs/tags/v1.1.0", f"{'d' * 40}\trefs/heads/main"]
        for response in [lines, list(reversed(lines))]:
            with patch.object(feeds.subprocess, 'run', return_value=Mock(
                    stdout='\n'.join(response))) as run:
                self.assertEqual(feeds.remote_refs('https://example.com/feed.git'), {
                    'refs/tags/v1.0.0': 'b' * 40, 'refs/tags/v1.1.0': 'c' * 40,
                    'refs/heads/main': 'd' * 40,
                })
                run.assert_called_once_with(
                    ['git', 'ls-remote', '--tags', '--heads', 'https://example.com/feed.git'],
                    check=True, capture_output=True, text=True, timeout=60)

    def test_git_failures_and_timeouts_are_reported(self):
        for error in [subprocess.CalledProcessError(128, ['git'], stderr='unavailable'),
                      subprocess.TimeoutExpired(['git'], 60)]:
            with (patch.object(feeds.subprocess, 'run', side_effect=error),
                  self.assertRaises(RuntimeError)):
                feeds.remote_refs('https://example.com/feed.git')

    def test_invalid_urls_do_not_run_git(self):
        with patch.object(feeds.subprocess, 'run') as run:
            for url in ['--upload-pack=bad', 'file:///tmp/feed',
                        'https://example.com/feed.git;main', 'https://example.com/feed.git^abc']:
                with self.subTest(url=url), self.assertRaises(RuntimeError):
                    feeds.remote_refs(url)
            run.assert_not_called()

    def test_malformed_refs_are_rejected(self):
        with (patch.object(feeds.subprocess, 'run', return_value=Mock(stdout='bad ref')),
              self.assertRaisesRegex(RuntimeError, 'Invalid Git ref')):
            feeds.remote_refs('https://example.com/feed.git')


class UpdatePlan(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'openwrt.lock.json'
        self.lock = {'release': '25.12.7', 'commit': '0' * 40, 'feeds': [
            {'name': 'official', 'url': 'https://example.com/official.git', 'commit': '1' * 40},
            {'name': 'custom', 'url': 'https://example.com/custom.git', 'commit': '2' * 40,
             'tag': 'v25.12.6', 'update': {'strategy': 'tag', 'tag': 'v{release}'}},
        ]}
        self.save()
        self.remote = patch.object(feeds, 'remote_refs', return_value={
            'refs/tags/v25.12.7': '3' * 40, 'refs/heads/main': '4' * 40,
        })
        self.refs = self.remote.start()
        self.addCleanup(self.remote.stop)

    def save(self):
        self.path.write_text(json.dumps(self.lock) + '\n')
        self.original = self.path.read_bytes()

    def test_plans_only_opted_in_feeds_without_writing(self):
        planned = json.loads(feeds.plan_updates(self.path))
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(planned['commit'], self.lock['commit'])
        self.assertEqual(planned['feeds'][0], self.lock['feeds'][0])
        custom = planned['feeds'][1]
        self.assertEqual(custom['commit'], '3' * 40)
        self.assertEqual(custom['tag'], 'v25.12.7')
        self.assertEqual(custom['update'], self.lock['feeds'][1]['update'])
        self.refs.assert_called_once_with('https://example.com/custom.git')

    def test_current_lock_returns_no_changes(self):
        self.path.write_text(feeds.plan_updates(self.path))
        self.assertIsNone(feeds.plan_updates(self.path))

    def test_moved_tag_updates_commit_even_when_tag_name_matches(self):
        self.lock['feeds'][1]['tag'] = 'v25.12.7'
        self.save()
        self.assertEqual(json.loads(feeds.plan_updates(self.path))['feeds'][1]['commit'],
                         '3' * 40)

    def test_branch_strategy_removes_stale_tag(self):
        self.lock['feeds'][1]['update'] = {'strategy': 'branch', 'branch': 'main'}
        self.save()
        custom = json.loads(feeds.plan_updates(self.path))['feeds'][1]
        self.assertEqual(custom['commit'], '4' * 40)
        self.assertNotIn('tag', custom)

    def test_failure_after_resolving_first_feed_leaves_lock_untouched(self):
        self.lock['feeds'].append({
            'name': 'missing', 'url': 'https://example.com/missing.git', 'commit': '5' * 40,
            'update': {'strategy': 'tag', 'tag': 'missing'},
        })
        self.save()
        with self.assertRaisesRegex(RuntimeError, 'missing: Feed tag not found'):
            feeds.plan_updates(self.path)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_invalid_policy_fails_before_network(self):
        self.lock['feeds'][1]['update'] = {'strategy': 'typo'}
        self.save()
        with self.assertRaisesRegex(RuntimeError, 'custom: Unknown feed update strategy'):
            feeds.plan_updates(self.path)
        self.refs.assert_not_called()


class CombinedUpdater(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'openwrt.lock.json'
        self.path.write_text('original\n')
        for name, value in [('plan_feed_updates', 'updated\n'), ('update', False)]:
            mocker = patch.object(updater, name, return_value=value)
            setattr(self, name, mocker.start())
            self.addCleanup(mocker.stop)

    def main(self, *args):
        with patch.object(updater.sys, 'argv', ['update-apk.py', '--lock', str(self.path), *args]):
            return updater.main()

    def test_default_updates_both_and_writes_feed_lock(self):
        self.assertEqual(self.main(), 0)
        self.plan_feed_updates.assert_called_once_with(self.path)
        self.update.assert_called_once()
        self.assertEqual(self.path.read_text(), 'updated\n')

    def test_check_exit_code_combines_both_update_sources_without_writes(self):
        for apk_changed, feed_content, expected in [
            (False, None, 0), (False, 'updated\n', 1),
            (True, None, 1), (True, 'updated\n', 1),
        ]:
            with self.subTest(apk=apk_changed, feed=feed_content):
                self.update.return_value = apk_changed
                self.plan_feed_updates.return_value = feed_content
                self.assertEqual(self.main('--check'), expected)
                self.assertEqual(self.path.read_text(), 'original\n')

    def test_feeds_only_does_not_inspect_apks(self):
        self.assertEqual(self.main('--feeds-only'), 0)
        self.update.assert_not_called()
        self.assertEqual(self.path.read_text(), 'updated\n')

    def test_apk_only_does_not_resolve_feeds(self):
        self.assertEqual(self.main('--apk-only'), 0)
        self.plan_feed_updates.assert_not_called()
        self.update.assert_called_once()
        self.assertEqual(self.path.read_text(), 'original\n')

    def test_apk_dependency_failure_leaves_feed_lock_untouched(self):
        self.update.side_effect = RuntimeError('missing APK dependency')
        self.assertEqual(self.main(), 2)
        self.assertEqual(self.path.read_text(), 'original\n')

    def test_feed_resolution_failure_does_not_update_apks(self):
        self.plan_feed_updates.side_effect = RuntimeError('missing feed tag')
        self.assertEqual(self.main(), 2)
        self.update.assert_not_called()
        self.assertEqual(self.path.read_text(), 'original\n')

    def test_launcher_works_outside_repository_with_custom_lock(self):
        self.path.write_text(json.dumps({'release': '25.12.7', 'feeds': []}) + '\n')
        original = self.path.read_bytes()
        result = subprocess.run(['bash', str(ROOT / 'update.sh'), '--feeds-only', '--check',
                                 '--lock', str(self.path)], cwd=self.path.parent,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
