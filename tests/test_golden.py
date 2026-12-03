"""
Golden parity run: every class and ascendancy is levelled, ascended, given seeded gear and put through a seeded fight, and
everything narrated plus the resulting stats is hashed per combo. Any change to combat maths, stat aggregation, hooks or
affix rolling shows up as the combos it touched, by name.

When a change is meant to alter results, regenerate the digests and review the diff in the commit:
    KORUS_UPDATE_GOLDEN=1 pytest tests/test_golden.py
"""
import hashlib, json, os, subprocess, sys
from pathlib import Path
import pytest

GOLDEN_DIR = Path(__file__).parent / 'golden'
DIGESTS = GOLDEN_DIR / 'digests.json'
UPDATING = bool(os.environ.get('KORUS_UPDATE_GOLDEN'))

def _runGolden(tmp_path) -> dict:
    out = tmp_path / 'golden.txt'
    result = subprocess.run([sys.executable, str(GOLDEN_DIR / 'goldenRun.py'), str(out)], capture_output=True, text=True, timeout=900)
    assert result.returncode == 0, result.stderr[-2000:]
    sections, name = {}, None
    for line in out.read_text(encoding='utf-8').split('\n'):
        if line.startswith('=== '):
            name = line[4:]
            sections[name] = []
        sections[name].append(line)
    return {name: hashlib.sha1('\n'.join(body).encode('utf-8')).hexdigest() for name, body in sections.items()}

@pytest.fixture(scope='module')
def digests(tmp_path_factory):
    fresh = _runGolden(tmp_path_factory.mktemp('golden'))
    if UPDATING:
        DIGESTS.write_text(json.dumps(fresh, indent=1, sort_keys=True), encoding='utf-8')
    return fresh

def _expected() -> dict:
    return json.loads(DIGESTS.read_text(encoding='utf-8')) if DIGESTS.exists() else {}

def test_golden_covers_exactly_the_recorded_combos(digests):
    assert set(digests) == set(_expected()), "classes or ascendancies were added or removed - regenerate with KORUS_UPDATE_GOLDEN=1"

@pytest.mark.parametrize("combo", sorted(_expected()) or ['none recorded'])
def test_golden_combo_is_unchanged(digests, combo):
    assert combo in digests, f"{combo} no longer runs"
    assert digests[combo] == _expected()[combo], f"{combo}: seeded fight output changed - if intended, regenerate with KORUS_UPDATE_GOLDEN=1"
