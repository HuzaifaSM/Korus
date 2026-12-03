"""Weapons roll flat added damage of a specific type, at most two types per weapon, and attacks are dealt as the resulting mix"""
import json
import random
import pytest

from scripts.styles import console
from scripts.hit import Hit
from scripts.items.affixes import MAX_ADDED_DAMAGE_TYPES, getTieredAffix, limitAddedDamage
from scripts.items.damageMixing import applyAddedDamage
from scripts.items.equipmentFactory import EquipmentFactory
from scripts.items.items import ItemRarity
from scripts.paths import rootPath
from scripts.stats import ADDED_DAMAGE_STATS, DAMAGE_TYPES, STATS
from scripts.player_classes.warrior import Warrior

OTHERWORLD = ('chaos', 'ethereal', 'psychic')

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)

def _data(name):
    with open(rootPath('scripts', 'items', 'data', name), encoding='utf-8') as f:
        return json.load(f)

def _weapon(level=80, rarity=ItemRarity.LEGENDARY):
    return EquipmentFactory.create(level, 'weapon', rarity, 'Warrior', None)

def _withTyped(item, *typedValues):
    """Replaces the item's prefixes with added-damage affixes of exact values, e.g. ('fire', 25)"""
    for slot in item.prefixSlots:
        slot.affix = None
    for slot, (damageType, value) in zip(item.prefixSlots, typedValues):
        affix = getTieredAffix(item.slot if item.slot != 'weapon' else 'weapon', 'prefixes', affixId=f'added_{damageType}_damage_t1')
        affix.rollValue(); affix.baseValue = value
        slot.affix = affix
    item.update()
    return item

# -- the affix data -- #

def test_every_damage_type_has_a_stat():
    assert set(ADDED_DAMAGE_STATS.values()) == set(DAMAGE_TYPES)
    assert all(key in STATS for key in ADDED_DAMAGE_STATS)

@pytest.mark.parametrize('file', ['affixes.json', 'marketAffixes.json'])
@pytest.mark.parametrize('pool', ['weapon', 'one_handed'])
def test_weapons_swap_flat_damage_for_typed_damage(file, pool):
    prefixes = _data(file)[pool]['prefixes']
    assert 'added_damage' not in prefixes
    assert set(ADDED_DAMAGE_STATS) <= set(prefixes)

def test_other_slots_keep_plain_added_damage():
    data = _data('affixes.json')
    for pool in ('ring', 'amulet', 'sigil_offensive'):
        assert 'added_damage' in data[pool]['prefixes']
        assert not set(ADDED_DAMAGE_STATS) & set(data[pool]['prefixes'])

def test_top_tier_is_about_a_fifth_to_a_quarter_below_the_old_maximum():
    # the old maximum for each weapon pool, before the swap
    oldMax = {'weapon': 300, 'one_handed': 172}
    for pool, old in oldMax.items():
        prefixes = _data('affixes.json')[pool]['prefixes']
        top = max(t['max'] for key in ADDED_DAMAGE_STATS for t in prefixes[key]['tiers'].values())
        assert 0.75 * old <= top <= 0.80 * old, (pool, top)

def test_otherworld_types_are_about_a_quarter_lower_than_the_rest():
    prefixes = _data('affixes.json')['weapon']['prefixes']
    def top(damageType):
        return max(t['max'] for t in prefixes[f'added_{damageType}_damage']['tiers'].values())
    for damageType in DAMAGE_TYPES:
        if damageType not in OTHERWORLD:
            assert top(damageType) == top('fire')
    for damageType in OTHERWORLD:
        assert 0.70 <= top(damageType) / top('fire') <= 0.80

def test_tier_values_never_go_backwards():
    for key in ADDED_DAMAGE_STATS:
        tiers = _data('affixes.json')['weapon']['prefixes'][key]['tiers']
        previous = 0
        for tierId in sorted(tiers, key=int):
            assert tiers[tierId]['min'] >= 1 and tiers[tierId]['max'] >= tiers[tierId]['min']
            assert tiers[tierId]['max'] >= previous
            previous = tiers[tierId]['max']

def test_display():
    affix = getTieredAffix('weapon', 'prefixes', affixId='added_fire_damage_t2')
    affix.rollValue(); affix.baseValue = 14
    import re
    assert 'Added Fire Damage' in re.sub(r'\[[^\]]*\]', '', str(affix)) and '14' in str(affix)

# -- the two-type limit -- #

def test_rolling_never_gives_more_than_two_types():
    random.seed(12)
    sawTwo = False
    for _ in range(400):
        item = _weapon()
        typed = {a.stat for a in item.prefixes if a.stat in ADDED_DAMAGE_STATS}
        assert len(typed) <= MAX_ADDED_DAMAGE_TYPES
        sawTwo = sawTwo or len(typed) == 2
    assert sawTwo

def test_market_weapons_obey_the_limit_too():
    random.seed(13)
    for _ in range(200):
        item = EquipmentFactory.create(80, 'weapon', ItemRarity.LEGENDARY, 'Warrior', None, market=True)
        assert len({a.stat for a in item.prefixes if a.stat in ADDED_DAMAGE_STATS}) <= MAX_ADDED_DAMAGE_TYPES

def test_excluded_ids_close_the_door_at_two():
    item = _withTyped(_weapon(), ('fire', 10), ('cold', 10))
    excludedPre, _ = item.getExcludedIds()
    assert set(ADDED_DAMAGE_STATS) <= excludedPre
    one = _withTyped(_weapon(), ('fire', 10))
    excludedPre, _ = one.getExcludedIds()
    assert 'added_fire_damage' in excludedPre and 'added_cold_damage' not in excludedPre

def test_mythic_and_soulbound_affixes_do_not_count():
    class Fake:
        def __init__(self, stat, mythic=False, soulbound=False):
            self.stat, self.isMythic, self.soulbound = stat, mythic, soulbound
    excluded = set()
    limitAddedDamage([Fake('added_fire_damage'), Fake('added_cold_damage', mythic=True), Fake('added_dark_damage', soulbound=True)], excluded)
    assert not excluded
    limitAddedDamage([Fake('added_fire_damage'), Fake('added_cold_damage')], excluded)
    assert excluded == set(ADDED_DAMAGE_STATS)

# -- no random base type any more -- #

def test_weapons_no_longer_roll_a_base_damage_type():
    random.seed(2)
    assert all(_weapon(rarity=ItemRarity.COMMON).damageType is None for _ in range(150))

# -- shares and the mix -- #

def test_item_records_each_types_share():
    item = _withTyped(_weapon(), ('fire', 30), ('cold', 20))
    flatTotal = item.baseDamage + 50
    assert item.damageShares == pytest.approx({'fire': 30 / flatTotal, 'cold': 20 / flatTotal})
    assert item.damage == int(flatTotal)

def test_wearer_gets_the_shares():
    player = Warrior('Shares')
    item = _withTyped(_weapon(), ('lightning', 40))
    player._equipment['weapon'] = item
    player._recalculateStats(False)
    assert set(player._damageShares) == {'lightning'}
    assert 0 < player._damageShares['lightning'] < 1
    player._equipment['weapon'] = None
    player._recalculateStats(False)
    assert player._damageShares == {}

def test_splitting_keeps_the_total():
    player = Warrior('Split')
    player._damageShares = {'cold': 0.25, 'earth': 0.25}
    hit = Hit.single(100, 'fire')
    applyAddedDamage(hit, player)
    assert hit.parts == pytest.approx({'fire': 50, 'cold': 25, 'earth': 25}) and hit.total == pytest.approx(100)

def test_splitting_into_the_main_type_changes_nothing():
    player = Warrior('Same'); player._damageShares = {'fire': 0.4}
    hit = Hit.single(100, 'fire')
    applyAddedDamage(hit, player)
    assert hit.parts == pytest.approx({'fire': 100})

def test_no_shares_changes_nothing():
    hit = Hit.single(100, 'fire'); applyAddedDamage(hit, Warrior('Plain'))
    assert hit.parts == {'fire': 100}

def test_a_real_attack_is_dealt_as_the_mix():
    from scripts.combat import CombatManager
    from scripts.enemies.enemy import createEnemy
    from scripts.events.bus import bus
    from scripts.events.events import Narration
    from _playthroughLib import _pickAbility
    random.seed(7)
    player = Warrior('Mix')
    player._equipment['weapon'] = _withTyped(_weapon(), ('holy', 60))
    player._recalculateStats(False)
    enemy = createEnemy(10); enemy._stats['Bonuses']['chance_to_block'] = 0; enemy._stats['evasion'] = 0
    cm = CombatManager(); cm.startBattle(player, [enemy])
    lines = []
    unsubscribe = bus.subscribe(Narration, lambda e: lines.append(e.text))
    try:
        cm.performAttack(player, enemy, _pickAbility(player))
    finally:
        unsubscribe()
    assert 'Damage dealt as:' in '\n'.join(lines) and 'Holy' in '\n'.join(lines)
