"""Gain-as-extra and conversion affixes: the tables, the generated affix data, and how they turn a hit into a mix"""
import json
import random
import re
import pytest

from scripts.styles import console
from scripts.hit import Hit
from scripts.items.affixes import getTieredAffix
from scripts.items.damageMixing import applyMixing, mixingFor
from scripts.items.equipmentFactory import EquipmentFactory
from scripts.items.items import ItemRarity
from scripts.paths import rootPath
from scripts.stats import STATS, MIXING_STATS, GAIN_TARGETS, damageGroupMembers
from scripts.player_classes.warrior import Warrior

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)

def _affixData():
    with open(rootPath('scripts', 'items', 'data', 'affixes.json'), encoding='utf-8') as f:
        return json.load(f)

def _equip(player, pool, slot, statKey, value):
    random.seed(1)
    item = EquipmentFactory.create(80, slot, ItemRarity.RARE, 'Warrior', None)
    for slotObject in item.prefixSlots + item.suffixSlots: # only the affix under test, not whatever the item happened to roll
        slotObject.affix = None
    affix = getTieredAffix(pool, 'prefixes', affixId=f'{statKey}_t1')
    assert affix is not None, statKey
    affix.rollValue(); affix.baseValue = value
    item.prefixSlots[0].affix = affix
    item.update()
    player._equipment[slot] = item
    return item

# -- the tables -- #

def test_gain_targets_never_include_the_excluded_types():
    for kind, source, target in MIXING_STATS.values():
        if kind == 'gain':
            assert target in GAIN_TARGETS and target not in ('psychic', 'chaos', 'ethereal', 'true')

def test_conversion_leaves_its_own_group():
    for kind, source, target in MIXING_STATS.values():
        if kind == 'convert':
            assert target not in damageGroupMembers(source)

def test_every_mixing_stat_is_registered_with_a_readable_phrase():
    for key in MIXING_STATS:
        assert key in STATS and '{value}' in STATS.get(key).phrase

def test_counts():
    kinds = [k for k, _, _ in MIXING_STATS.values()]
    assert kinds.count('gain') == 112 and kinds.count('convert') == 23

# -- the generated affixes -- #

def _tiers(pool, key):
    return _affixData()[pool]['prefixes'][key]['tiers']

@pytest.mark.parametrize('key, count, cap', [
    ('gain_physical_as_fire', 6, 50), ('gain_elemental_as_physical', 5, 25), ('gain_all_as_cold', 3, 10), ('convert_elemental_to_physical', 6, 100),
])
def test_tier_counts_and_caps(key, count, cap):
    pool = 'ring'
    tiers = _tiers(pool, key)
    assert len(tiers) == count and max(t['max'] for t in tiers.values()) == cap
    previous = 0
    for tierId in sorted(tiers, key=int):
        assert tiers[tierId]['min'] > previous - 1 and tiers[tierId]['max'] >= tiers[tierId]['min']
        previous = tiers[tierId]['max']

def test_which_pools_hold_what():
    data = _affixData()
    for pool in ('weapon', 'one_handed', 'ring'):
        assert 'gain_physical_as_fire' in data[pool]['prefixes']
    assert 'gain_physical_as_fire' not in data['sigil_offensive']['prefixes']
    for pool in ('ring', 'sigil_offensive'):
        assert 'convert_elemental_to_physical' in data[pool]['prefixes']
    assert 'convert_elemental_to_physical' not in data['weapon']['prefixes']
    assert 'gain_physical_as_fire' not in data['head']['prefixes']

def test_affix_reads_naturally():
    affix = getTieredAffix('ring', 'prefixes', affixId='gain_physical_as_fire_t3')
    affix.rollValue(); affix.baseValue = 17
    plain = re.sub(r'\[[^\]]*\]', '', str(affix)) # strip the colour markup
    assert '17% of Physical Damage Gained as Extra Fire' in plain

def test_mixing_does_not_swamp_the_pool():
    data = _affixData()
    for pool in ('weapon', 'ring'):
        prefixes = data[pool]['prefixes']
        mixing = sum(t['weight'] for k, a in prefixes.items() if k in MIXING_STATS for t in a['tiers'].values())
        total = sum(t['weight'] for a in prefixes.values() for t in a['tiers'].values())
        assert mixing / total < 0.2

# -- applying them -- #

def test_conversion_moves_damage_and_keeps_the_total():
    player = Warrior('Mix'); _equip(player, 'ring', 'ring', 'convert_elemental_to_physical', 60)
    hit = Hit(parts={'fire': 100, 'cold': 50, 'physical': 20})
    assert applyMixing(hit, player) == 0
    assert hit.parts == pytest.approx({'fire': 40, 'cold': 20, 'physical': 20 + 60 + 30})
    assert hit.total == pytest.approx(170)

def test_gain_adds_damage():
    player = Warrior('Mix'); _equip(player, 'weapon', 'weapon', 'gain_physical_as_fire', 30)
    hit = Hit.single(100)
    assert applyMixing(hit, player) == pytest.approx(30)
    assert hit.parts == pytest.approx({'physical': 100, 'fire': 30})

def test_gain_from_a_group_and_from_all():
    player = Warrior('Mix'); _equip(player, 'ring', 'ring', 'gain_elemental_as_physical', 20)
    hit = Hit(parts={'fire': 100, 'cold': 100, 'dark': 100})
    applyMixing(hit, player)
    assert hit.parts['physical'] == pytest.approx(40)
    player2 = Warrior('Mix'); _equip(player2, 'ring', 'ring', 'gain_all_as_holy', 10)
    hit = Hit(parts={'fire': 100, 'dark': 100})
    applyMixing(hit, player2)
    assert hit.parts['holy'] == pytest.approx(20)

def test_conversions_apply_before_gains_and_never_chain():
    player = Warrior('Mix')
    _equip(player, 'ring', 'ring', 'convert_elemental_to_physical', 100)
    _equip(player, 'weapon', 'weapon', 'gain_physical_as_fire', 50)
    hit = Hit.single(100, 'fire')
    applyMixing(hit, player)
    assert hit.parts == pytest.approx({'physical': 100, 'fire': 50}) # fire became physical, then physical gained fire; that fire is not converted again

def test_over_converting_is_capped_at_100_percent():
    player = Warrior('Mix')
    _equip(player, 'ring', 'ring', 'convert_elemental_to_physical', 80)
    ring2 = _equip(Warrior('Other'), 'ring', 'ring', 'convert_elemental_to_dark', 80)
    player._equipment['amulet'] = ring2 # a second item carrying a different conversion out of the same group
    hit = Hit.single(100, 'fire')
    applyMixing(hit, player)
    assert hit.total == pytest.approx(100) and 'fire' not in hit.parts
    assert hit.parts['physical'] == pytest.approx(50) and hit.parts['dark'] == pytest.approx(50)

def test_nothing_equipped_changes_nothing():
    hit = Hit.single(100, 'fire')
    assert applyMixing(hit, Warrior('Plain')) == 0 and hit.parts == {'fire': 100}

def test_same_affix_on_two_items_adds_up():
    player = Warrior('Mix')
    _equip(player, 'ring', 'ring', 'gain_physical_as_fire', 20)
    other = _equip(Warrior('Other'), 'weapon', 'weapon', 'gain_physical_as_fire', 10)
    player._equipment['weapon'] = other
    gains = dict(((s, t), p) for s, t, p in mixingFor(player)[1]) # the generated items may carry other mixing affixes of their own
    assert gains[('physical', 'fire')] == 30

# -- through a real fight -- #

def test_a_real_attack_deals_the_mix():
    from scripts.combat import CombatManager
    from scripts.enemies.enemy import createEnemy
    from scripts.events.bus import bus
    from scripts.events.events import Narration
    from _playthroughLib import _pickAbility
    random.seed(5)
    player = Warrior('Mix'); _equip(player, 'weapon', 'weapon', 'gain_fire_as_cold', 50) # a Warrior's own damage is fire
    enemy = createEnemy(10); enemy._stats['Bonuses']['chance_to_block'] = 0; enemy._stats['evasion'] = 0; enemy._stats['energy_shield'] = 0 # a shield would soak the whole hit before the mix shows
    cm = CombatManager(); cm.startBattle(player, [enemy])
    lines = []
    handler = lambda e: lines.append(e.text)
    unsubscribe = bus.subscribe(Narration, handler)
    try:
        cm.performAttack(player, enemy, _pickAbility(player))
    finally:
        unsubscribe()
    text = '\n'.join(lines)
    assert 'Gained as Extra' in text and 'Damage dealt as:' in text and 'Cold' in text
