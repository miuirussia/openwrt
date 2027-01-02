"""Exercise the zram first-boot migration with isolated UCI and memory data."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
UCI = r'''
size="$MOCK_SIZE"
priority="$MOCK_PRIORITY"
uci() {
	[ "$MOCK_FAIL" != "$*" ] || return 1
	case "$*" in
		'-q get system.@system[0]')
			[ "$MOCK_SYSTEM" = yes ] && echo system ;;
		'-q get system.@system[0].zram_size_mb')
			[ -n "$size" ] && echo "$size" ;;
		'-q get system.@system[0].zram_priority')
			[ -n "$priority" ] && echo "$priority" ;;
		set\ system.@system\[0\].zram_size_mb=*)
			size="${2#*=}"
			printf '%s\n' "$*" ;;
		set\ system.@system\[0\].zram_priority=*)
			priority="${2#*=}"
			printf '%s\n' "$*" ;;
		'commit system')
			printf '%s' "$priority" > "$MOCK_COMMITTED_PRIORITY"
			printf '%s\n' "$*" ;;
		set\ system.@system\[0\].zram_comp_algo=*)
			printf '%s\n' "$*" ;;
		*) return 1 ;;
	esac
}
'''


class ZramDefaults(unittest.TestCase):
    def run_defaults(self, size='', memory='MemTotal: 491520 kB\n', system='yes',
                     fail='', repeat=False, priority=''):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            meminfo = root / 'meminfo'
            meminfo.write_text(memory)
            script = root / '90-zram'
            script.write_text((ROOT / 'uci-defaults/90-zram').read_text().replace(
                '/proc/meminfo', '"$MOCK_MEMINFO"'))
            committed_priority = root / 'committed-priority'
            result = subprocess.run(
                ['/bin/sh', '-c', UCI + '\n. "$1"\n' * (2 if repeat else 1),
                 'zram-test', str(script)],
                env={**os.environ, 'MOCK_SIZE': size, 'MOCK_SYSTEM': system,
                     'MOCK_FAIL': fail, 'MOCK_MEMINFO': str(meminfo),
                     'MOCK_PRIORITY': priority,
                     'MOCK_COMMITTED_PRIORITY': str(committed_priority)},
                capture_output=True, text=True)
            result.committed_priority = (committed_priority.read_text()
                                         if committed_priority.exists() else None)
            return result

    def test_priority_is_preserved_in_committed_settings(self):
        for priority in ('200', '0', ''):
            for repeat in (False, True):
                with self.subTest(priority=priority, repeat=repeat):
                    result = self.run_defaults('128', priority=priority, repeat=repeat)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.committed_priority, priority)
                    self.assertNotIn('zram_priority=', result.stdout)

    def test_new_and_tiny_swap_scale_with_available_memory(self):
        for size in ('', '16'):
            for ram_kb in (245760, 491520, 983040):
                with self.subTest(size=size, ram_kb=ram_kb):
                    result = self.run_defaults(size, f'MemTotal: {ram_kb} kB\n')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.splitlines(), [
                        f'set system.@system[0].zram_size_mb={ram_kb // 1024}',
                        'set system.@system[0].zram_comp_algo=zstd',
                        'commit system',
                    ])

    def test_custom_size_is_preserved(self):
        result = self.run_defaults('128')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('zram_size_mb=', result.stdout)
        self.assertIn('zram_comp_algo=zstd', result.stdout)

    def test_repeated_application_keeps_calculated_size(self):
        result = self.run_defaults(repeat=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count('zram_size_mb=480'), 1)
        self.assertEqual(result.stdout.count('commit system'), 2)

    def test_unavailable_system_or_memory_leaves_defaults_for_retry(self):
        for settings in ({'system': 'no'}, {'memory': ''},
                         {'memory': 'MemTotal: 0 kB\n'}):
            with self.subTest(settings=settings):
                result = self.run_defaults(**settings)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')

    def test_failed_uci_write_does_not_commit(self):
        for command in ('set system.@system[0].zram_size_mb=480',
                        'set system.@system[0].zram_comp_algo=zstd',
                        'commit system'):
            with self.subTest(command=command):
                result = self.run_defaults(fail=command)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('commit system', result.stdout)


if __name__ == '__main__':
    unittest.main()
