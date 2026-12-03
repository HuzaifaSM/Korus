"""
Tests for scripts/stats.py: every stat the game data can produce has to be registered, and anything marked as wired has to actually be read somewhere.
"""
import json
import pytest

from scripts.paths import rootPath
from scripts.stats import STATS, DAMAGE_TYPES, RESISTANCE_GROUPS, MIXING_STATS
from scripts.entities import Entity
from scripts.items.equipment import Equipment
from scripts.items.equipmentFactory import EquipmentFactory
from scripts.items.items import ItemRarity
from scripts.items.marketEffects import IMPLEMENTED

def _collect(node, key, found):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key and isinstance(v, str):
                found.add(v)
            _collect(v, key, found)
    elif isinstance(node, list):
        for v in node:
            _collect(v, key, found)
    return found

def _loadData(name):
    with open(rootPath('scripts', 'items', 'data', name), encoding='utf-8') as f:
        return json.load(f)

def _implicitStats(node, found):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ('implicits', 'extraImplicits') and isinstance(v, dict):
                found |= set(v)
            _implicitStats(v, found)
    return found

# the stats Equipment.getStatBonuses is asked about directly by Entity._recalculateStats, besides the Bonuses dict
READ_DIRECTLY = {'health', 'damage', 'speed', 'added_stamina', 'armour', 'evasion', 'energy_shield', 'increased_defenses'}

def _readByEntity():
    bonuses = set(Entity(10, 1, 0.05, 1.5, 'physical', 1.0, 'probe')._stats['Bonuses'])
    resistances = {f'{prefix}{t}_resistance' for t in list(DAMAGE_TYPES) + list(RESISTANCE_GROUPS) for prefix in ('', 'max_')}
    return bonuses | READ_DIRECTLY | resistances | IMPLEMENTED | set(MIXING_STATS)

def test_every_affix_stat_is_registered():
    found = set()
    for name in ('affixes.json', 'marketAffixes.json'):
        _collect(_loadData(name), 'stat', found)
    assert not sorted(s for s in found if s not in STATS)

def test_every_base_implicit_is_registered():
    found = _implicitStats(_loadData('equipmentBases.json'), set())
    assert not sorted(s for s in found if s not in STATS)

def test_every_entity_bonus_is_registered():
    bonuses = Entity(10, 1, 0.05, 1.5, 'physical', 1.0, 'probe')._stats['Bonuses']
    assert not sorted(s for s in bonuses if s not in STATS)

def test_wired_stats_are_really_read():
    read = _readByEntity()
    deadButWired = sorted(s.key for s in STATS if s.wired and not s.onItem and s.key not in read)
    # added_ / increased_ stats are consumed through Entity._getExtraBonuses, which reads the Permanent and Temporary dicts instead
    assert all(key.startswith(('added_', 'increased_')) for key in deadButWired), deadButWired

def test_unwired_stats_are_not_read_anywhere():
    read = _readByEntity()
    assert not sorted(s.key for s in STATS if not s.wired and s.key in read)

def test_typos_are_caught():
    with pytest.raises(KeyError):
        STATS.get('crit_chnace')

def test_shorthand_resistances_expand_to_real_ones():
    assert set(STATS.expand('elemental_resistance')) == {'fire_resistance', 'earth_resistance', 'cold_resistance', 'lightning_resistance'}
    assert set(STATS.expand('max_all_resistance')) == {f'max_{t}_resistance' for t in DAMAGE_TYPES}
    assert STATS.expand('fire_resistance') == ('fire_resistance',)

def test_clamp_and_format():
    assert STATS.clamp('chance_to_block', 90) == 75
    assert STATS.clamp('thorns', 90) == 90
    assert STATS.formatValue('crit_chance', 12) == '+12%'
    assert STATS.formatValue('health', -5) == '-5'
    assert STATS.name('increased_defenses') == 'Increased Defenses'

def test_durability_affix_raises_durability_through_the_registry():
    item = EquipmentFactory.create(30, 'head', ItemRarity.RARE, 'Warrior')
    flat = type('A', (), {'stat': 'durability', 'isFlat': True, 'value': 40})()
    percent = type('A', (), {'stat': 'durability', 'isFlat': False, 'value': 50})()
    before = item.durability
    STATS.affixAdded(item, flat)
    assert item.durability == before + 40
    STATS.affixAdded(item, percent)
    assert item.durability == int((before + 40) * 1.5)

def test_stats_without_a_hook_are_ignored():
    item = EquipmentFactory.create(30, 'head', ItemRarity.RARE, 'Warrior')
    before = item.durability
    STATS.affixAdded(item, type('A', (), {'stat': 'thorns', 'isFlat': True, 'value': 5})())
    STATS.affixAdded(item, type('A', (), {'stat': 'not_a_stat', 'isFlat': True, 'value': 5})())
    assert item.durability == before

def test_typed_dict_blocks_match_the_generated_stat_blocks():
    """The TypedDicts exist for editor autocomplete, they have to name exactly the keys the registry generates"""
    from scripts.entities import ResistanceBlock, BonusBlock
    from scripts.player_classes.warrior import Warrior
    stats = Warrior("Keys")._stats
    assert set(ResistanceBlock.__annotations__) == set(stats['Resistances']) == set(stats['Max_Resistances'])
    assert set(BonusBlock.__annotations__) == set(stats['Bonuses'])

