"""Overkill: a fatal hit leaves the entity's last known health negative by exactly what the hit dealt past zero"""
import random
from scripts.events.bus import bus
from scripts.events.events import DamageTaken
from scripts.player_classes.warrior import Warrior
from scripts.enemies.enemy import createEnemy
from scripts.hit import Hit
from scripts.combat import CombatManager


def _victim(health=100):
    player = Warrior('Overkill')
    player._health = health
    player._shield = 0
    return player


def test_overkill_leaves_negative_health():
    player = _victim(100)
    player.damage(250, 'true')
    assert player._health == 100 - 250 and player._isDead


def test_exact_lethal_leaves_zero():
    player = _victim(100)
    player.damage(100, 'true')
    assert player._health == 0 and player._isDead


def test_shield_is_spent_before_the_overkill_is_counted():
    player = _victim(100)
    player._shield = 30
    player.damage(250, 'true')
    assert player._health == 100 - (250 - 30) and player._shield == 0


def test_resisted_overkill_uses_the_dealt_amount():
    player = _victim(50)
    player.modifiers.set('t', 'physical_resistance', 50)
    player._recalculateStats(False, True)
    player.damage(400, 'physical')
    assert player._health == 50 - 200


def test_non_lethal_clamps_to_one():
    player = _victim(100)
    player.damage(999, 'true', lethal=False)
    assert player._health == 1 and not player._isDead


def test_take_hit_overkill_and_event_reports_the_negative_health():
    player = _victim(80)
    seen = []
    unsubscribe = bus.subscribe(DamageTaken, seen.append)
    try:
        player.takeHit(Hit.single(300, 'true'))
    finally:
        unsubscribe()
    assert player._health == -220
    assert seen[-1].healthRemaining == -220 and seen[-1].amount == 300


def test_overkill_on_an_enemy_in_combat():
    random.seed(11)
    player = Warrior('Overkill')
    enemy = createEnemy(5)
    enemy._shield = 0
    enemy._health = 10
    enemy.takeHit(Hit.single(47, 'true', attacker=player, target=enemy))
    assert enemy._health == -37


def test_overkill_from_damage_over_time():
    random.seed(5)
    player = Warrior('Overkill')
    enemy = createEnemy(5)
    enemy._shield = 0
    enemy._health = 10
    enemy.takeHit(Hit.single(25, 'true', attacker=player, target=enemy, tags={'dot'}))
    assert enemy._health == -15
