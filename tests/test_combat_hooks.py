"""
The hooks that read a landed Hit, one-shot hooks that must fire once, and kills made by damage over time.
"""
import random
import pytest

from scripts.styles import console
from scripts.combat import CombatManager
from scripts.enemies.enemy import createEnemy
from scripts.hit import Hit
from scripts.abilities import Effects, StatusEffect
from scripts.events.bus import bus
from scripts.events.worldEvents import UnitKilled
from scripts.player_classes.warrior import Warrior
from _playthroughLib import _pickAbility

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)

def _fight():
    random.seed(7)
    player = Warrior("Hooks")
    enemy = createEnemy(10)
    cm = CombatManager()
    cm.startBattle(player, [enemy])
    return cm, player, enemy

def _noDefences(entity):
    entity._stats['Bonuses']['chance_to_block'] = 0
    entity._stats['energy_shield'] = 0
    entity._stats['armour'] = 0
    entity._stats['evasion'] = 0

def _attack(cm, player, enemy):
    cm.performAttack(player, enemy, _pickAbility(player))

def test_on_block_fires_once_per_blocked_attack(monkeypatch):
    cm, player, enemy = _fight()
    _noDefences(enemy)
    enemy._stats['Bonuses']['chance_to_block'] = 100
    calls = []
    monkeypatch.setattr(enemy, 'onBlock', lambda manager: calls.append('block'))
    _attack(cm, player, enemy)
    assert calls == ['block']

def test_on_evade_fires_once_per_evaded_attack(monkeypatch):
    cm, player, enemy = _fight()
    _noDefences(enemy)
    monkeypatch.setattr(cm.units[enemy], 'checkEvade', lambda rating: True)
    enemy._stats['evasion'] = 1000
    calls = []
    monkeypatch.setattr(enemy, 'onEvade', lambda manager: calls.append('evade'))
    _attack(cm, player, enemy)
    assert calls == ['evade']

def test_on_damaged_and_on_after_attack_are_handed_the_landed_hit(monkeypatch):
    cm, player, enemy = _fight()
    _noDefences(enemy)
    seen = {}
    monkeypatch.setattr(enemy, 'onDamaged', lambda hit, attacker, reduction, manager: seen.update(damaged=hit))
    monkeypatch.setattr(player, 'onAfterAttack', lambda hit, target, targetUnit, manager: seen.update(after=hit))
    before = enemy._health
    _attack(cm, player, enemy)
    assert isinstance(seen['damaged'], Hit) and seen['damaged'] is seen['after']
    assert seen['damaged'].total > 0 and before - enemy._health == pytest.approx(seen['damaged'].total, abs=1)

def _dotKillScenario():
    cm, player, enemy = _fight()
    _noDefences(enemy)
    enemy._health = 1 # any tick kills it
    effect = Effects.createBleed() if hasattr(Effects, 'createBleed') else None
    assert effect, "needs a bleed effect to apply"
    effect = effect[0] if isinstance(effect, list) else effect
    cm.addStatusEffect(enemy, effect, player)
    return cm, player, enemy

def test_a_dot_kill_credits_the_applier():
    cm, player, enemy = _dotKillScenario()
    kills, hooked = [], []
    unsubscribe = bus.subscribe(UnitKilled, lambda event: kills.append((event.killer, event.victim)))
    original = player.onKill
    player.onKill = lambda entity, attackData, manager: hooked.append(attackData) or original(entity, attackData, manager)
    try:
        cm._resetUnit(cm.units[enemy])
    finally:
        unsubscribe()
    assert enemy._isDead
    assert kills == [(player, enemy)]
    assert len(hooked) == 1 and hooked[0]['ability'] is None and hooked[0]['dot'] == 'bleed' and hooked[0]['damage'] > 0

def test_a_dot_that_does_not_kill_credits_nothing():
    cm, player, enemy = _dotKillScenario()
    enemy._health = enemy._maxHealth
    kills = []
    unsubscribe = bus.subscribe(UnitKilled, lambda event: kills.append(event))
    try:
        cm._resetUnit(cm.units[enemy])
    finally:
        unsubscribe()
    assert not enemy._isDead and kills == []

def test_take_hit_gives_each_part_its_own_resistance():
    cm, player, enemy = _fight()
    _noDefences(enemy)
    enemy._stats['Resistances']['fire'] = 50
    enemy._stats['Resistances']['cold'] = 0
    enemy._health = enemy._maxHealth = 10000
    enemy.takeHit(Hit(attacker=player, target=enemy, parts={'fire': 100, 'cold': 100}))
    assert 10000 - enemy._health == pytest.approx(150, abs=2)
