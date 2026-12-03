"""
Mixed-damage hits through the real combat code: defences act once on the hit, resistances act per part,
and a single-type hit behaves exactly as it always did.
"""
import random
import pytest

from scripts.styles import console
from scripts.combat import CombatManager
from scripts.enemies.enemy import createEnemy
from scripts.hit import Hit
from scripts.player_classes.warrior import Warrior
from _playthroughLib import _pickAbility

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)

def _fight():
    random.seed(5)
    player = Warrior("Mix")
    enemy = createEnemy(10)
    cm = CombatManager()
    cm.startBattle(player, [enemy])
    return cm, player, enemy

def _resetDefences(entity):
    entity._stats['Bonuses']['chance_to_block'] = 0
    entity._stats['energy_shield'] = 0
    entity._stats['armour'] = 0
    entity._stats['evasion'] = 0

def _defended(cm, player, enemy, parts, **stats):
    _resetDefences(enemy)
    for key, value in stats.items():
        enemy._stats[key] = value
    hit = Hit(attacker=player, target=enemy, parts=dict(parts))
    cm.applyDefenses(hit, cm.units[enemy], 0.0)
    return hit

def test_single_type_with_no_defences_is_untouched():
    cm, player, enemy = _fight()
    hit = _defended(cm, player, enemy, {'fire': 50})
    assert hit.parts == {'fire': 50} and not hit.evaded and not hit.blocked

def test_block_removes_everything_but_ethereal():
    cm, player, enemy = _fight()
    _resetDefences(enemy)
    enemy._stats['Bonuses']['chance_to_block'] = 100
    hit = Hit(attacker=player, target=enemy, parts={'physical': 40, 'ethereal': 10})
    cm.applyDefenses(hit, cm.units[enemy], 0.0)
    assert hit.blocked and hit.parts == {'ethereal': 10}

def test_fully_blocked_hit_ends_early():
    cm, player, enemy = _fight()
    _resetDefences(enemy)
    enemy._stats['Bonuses']['chance_to_block'] = 100
    hit = Hit(attacker=player, target=enemy, parts={'physical': 40, 'fire': 10})
    cm.applyDefenses(hit, cm.units[enemy], 0.0)
    assert hit.blocked and hit.total == 0

def test_armour_acts_on_the_whole_total_and_skips_ethereal():
    cm, player, enemy = _fight()
    both = _defended(cm, player, enemy, {'physical': 60, 'fire': 40}, armour=100)
    single = _defended(cm, player, enemy, {'physical': 100}, armour=100)
    assert both.armourPrevented == pytest.approx(single.armourPrevented) # same total, same armour, however it is split
    ethereal = _defended(cm, player, enemy, {'physical': 50, 'ethereal': 50}, armour=100)
    assert ethereal.parts['ethereal'] == 50 and ethereal.armourPrevented < single.armourPrevented

def test_energy_shield_skips_chaos():
    cm, player, enemy = _fight()
    hit = _defended(cm, player, enemy, {'physical': 20, 'chaos': 30}, energy_shield=1000)
    assert hit.parts == {'chaos': 30} and hit.shieldPrevented == 20 and enemy._stats['energy_shield'] == 980

def test_energy_shield_breaks_and_the_rest_carries_on():
    cm, player, enemy = _fight()
    hit = _defended(cm, player, enemy, {'physical': 30, 'fire': 30}, energy_shield=20)
    assert hit.shieldPrevented == 20 and hit.total == pytest.approx(40) and enemy._stats['energy_shield'] == 0

def test_each_part_meets_its_own_resistance():
    _, player, enemy = _fight()
    enemy._stats['Resistances']['fire'] = 50
    enemy._stats['Resistances']['physical'] = 0
    enemy._stats['Bonuses']['damage_reduction'] = 0
    enemy._stats['Bonuses']['less_damage_taken'] = 0
    enemy._stats['Bonuses']['increased_damage_taken'] = 0
    enemy._shield = 0
    before = enemy._health
    enemy.damage(100, 'physical', None, parts={'physical': 60, 'fire': 40})
    assert before - enemy._health == 80 # 60 + 40 * 0.5

def test_mixed_and_single_damage_agree_when_resistances_are_equal():
    _, player, enemy = _fight()
    for key in ('fire', 'physical'):
        enemy._stats['Resistances'][key] = 25
    enemy._shield = 0
    start = enemy._health
    enemy.damage(100, 'physical', None, parts={'physical': 70, 'fire': 30})
    mixed = start - enemy._health
    enemy._health = start
    enemy.damage(100, 'physical')
    assert mixed == start - enemy._health

def test_a_real_attack_goes_through_unchanged():
    cm, player, enemy = _fight()
    enemy._stats['Bonuses']['chance_to_block'] = 0
    before = enemy._health
    cm.performAttack(player, enemy, _pickAbility(player))
    assert enemy._health < before
