"""Resolve JSON feed update strategies to reproducible commit pins."""
import fnmatch
import json
import re
import subprocess


def remote_refs(url):
    if not isinstance(url, str) or not re.fullmatch(r'https://[A-Za-z0-9./_~:@%+\-]+', url):
        raise RuntimeError('Feed URLs must be plain HTTPS Git URLs without branch selectors.')
    try:
        result = subprocess.run(['git', 'ls-remote', '--tags', '--heads', url], check=True,
                                capture_output=True, text=True, timeout=60)
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f'Cannot read feed refs from {url}: {error.stderr.strip()}') from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError('Timed out reading feed refs from: ' + url) from error
    refs = {}
    peeled = {}
    for line in result.stdout.splitlines():
        match = re.fullmatch(r'([0-9a-f]{40})\s+(refs/(?:tags|heads)/.+)', line)
        if not match:
            raise RuntimeError('Invalid Git ref response from: ' + url)
        commit, ref = match.groups()
        if ref.endswith('^{}'):
            peeled[ref[:-3]] = commit
        else:
            refs[ref] = commit
    # Annotated tags name tag objects; the peeled ref names the actual commit.
    refs.update(peeled)
    return refs


def update_policy(policy, release):
    strategies = {'tag': ('tag', None), 'latest-tag': ('pattern', '*'),
                  'branch': ('branch', None)}
    if not isinstance(policy, dict) or not isinstance(policy.get('strategy'), str):
        raise RuntimeError('Feed update policy requires a strategy: tag, latest-tag or branch.')
    strategy = policy['strategy']
    if strategy not in strategies:
        raise RuntimeError('Unknown feed update strategy: ' + strategy)
    field, default = strategies[strategy]
    selector = policy.get(field, default)
    if set(policy) - {'strategy', field} or not isinstance(selector, str) or not selector:
        raise RuntimeError(f'{strategy}: expected a nonempty "{field}" and no unknown fields.')
    selector = selector.replace('{release}', release)
    if '{' in selector or '}' in selector:
        raise RuntimeError('Unknown feed update template: ' + selector)
    return strategy, selector


def select_ref(refs, strategy, selector):
    if strategy == 'latest-tag':
        candidates = []
        for ref in refs:
            if not ref.startswith('refs/tags/'):
                continue
            tag = ref[len('refs/tags/'):]
            match = re.fullmatch(r'v?([0-9]+(?:\.[0-9]+)+)', tag)
            if match and fnmatch.fnmatchcase(tag, selector):
                candidates.append((tuple(map(int, match[1].split('.'))), ref))
        if not candidates:
            raise RuntimeError('No stable version tags match: ' + selector)
        return max(candidates)[1]
    ref = ('refs/tags/' if strategy == 'tag' else 'refs/heads/') + selector
    if ref not in refs:
        raise RuntimeError(f'Feed {strategy} not found: {selector}')
    return ref


def plan_updates(path):
    lock = json.loads(path.read_text(encoding='utf-8'))
    changed = False
    for feed in lock['feeds']:
        if 'update' not in feed:
            continue
        print('Checking feed ' + feed['name'], flush=True)
        try:
            strategy, selector = update_policy(feed['update'], lock['release'])
            refs = remote_refs(feed['url'])
            ref = select_ref(refs, strategy, selector)
        except RuntimeError as error:
            raise RuntimeError(f"{feed['name']}: {error}") from error
        commit = refs[ref]
        tag = ref[len('refs/tags/'):] if ref.startswith('refs/tags/') else None
        if feed['commit'] != commit or feed.get('tag') != tag:
            print(f"Update feed {feed['name']}: {feed.get('tag', feed['commit'])} -> "
                  f'{ref} ({commit})', flush=True)
            feed['commit'] = commit
            if tag is None:
                feed.pop('tag', None)
            else:
                feed['tag'] = tag
            changed = True
    return json.dumps(lock, indent=2) + '\n' if changed else None
