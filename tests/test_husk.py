"""Husk: Health Sections, healing through them, Ironhide's lasting states, Molt's free section and Exuviae's stored hit"""
import random
import pytest
from scripts.input.inputProvider import setInput, ScriptedInput, TerminalInput
from scripts.player_classes.husk import Husk
from scripts.enemies.enemy import createEnemy
from scripts.combat import CombatManager


@pytest.fixture(autouse=True)
def scripted():
    setInput(ScriptedInput(default='0')) # the Skin prompt keeps its Skin
    yield
    setInput(TerminalInput())


def _fight(ascendancy=None, enemies=2):
    random.seed(4)
    husk = Husk('Husk')
    for _ in range(30):
        husk._levelUp()
        husk._level += 1
    husk._recalculateStats(False)
    if ascendancy:
        husk.updateAscendancy(ascendancy)
    cm = CombatManager()
    cm.startBattle(husk, [createEnemy(8) for _ in range(enemies)])
    husk._recalculateStats(False, True)
    husk._shield = 0
    return husk, cm


def _setSection(husk, section):
    """puts health in the middle of a section (1 = top)"""
    low, high = husk.sectionBounds(section)
    husk._health = (low + high) // 2


def test_a_hit_cannot_take_more_than_one_section_in_a_turn():
    husk, cm = _fight()
    husk.onTurnStart(cm)
    husk.damage(husk._maxHealth * 5, 'true')
    assert husk.calculateHealthSections()[0] == husk.sectionAtTurnStart + 1 and not husk._isDead


def test_normal_healing_stops_at_the_top_of_the_section():
    husk, cm = _fight()
    _setSection(husk, 3)
    husk.onTurnStart(cm)
    husk.heal(husk._maxHealth)
    assert husk.calculateHealthSections()[0] == 3
    husk.heal(husk._maxHealth, ignoreCeiling=True)
    assert husk.calculateHealthSections()[0] == 1


def test_molt_heals_through_exactly_one_section_a_turn():
    husk, cm = _fight('Molt')
    _setSection(husk, 5)
    husk.onTurnStart(cm)
    husk.heal(husk._maxHealth)
    assert husk.calculateHealthSections()[0] == 4 and husk.sectionsHealedThisTurn == 1
    husk.heal(husk._maxHealth)
    assert husk.calculateHealthSections()[0] == 4 # the free section is used up
    husk.onTurnStart(cm)
    assert husk.sectionsHealedThisTurn == 0


def test_a_heal_that_ignores_the_ceiling_does_not_use_up_the_free_section():
    husk, cm = _fight('Molt')
    _setSection(husk, 5)
    husk.onTurnStart(cm)
    husk.heal(husk._maxHealth / husk.totalHealthSections, ignoreCeiling=True)
    assert husk.sectionsHealedThisTurn == 0


def test_ironhide_keeps_its_state_and_its_buffs_across_turns():
    husk, cm = _fight('Ironhide')
    states = [husk.steeled, husk.engorged, husk.melded]
    assert sum(states) == 1
    sections = husk.totalHealthSections
    armour = husk.armour
    for _ in range(3):
        husk.onTurnStart(cm)
    assert [husk.steeled, husk.engorged, husk.melded] == states
    assert husk.totalHealthSections == sections and husk.armour == armour


def test_ironhide_sections_follow_the_state_and_reset_after_combat():
    husk, cm = _fight('Ironhide')
    default = husk.defaultHealthSections
    assert husk.totalHealthSections == default - husk.steeled + husk.engorged
    husk.onCombatEnd()
    husk._recalculateStats(False)
    assert husk.totalHealthSections == default and not (husk.steeled or husk.engorged or husk.melded)


def test_exuviae_heals_for_the_stored_hit_once():
    husk, cm = _fight('Exuviae')
    _setSection(husk, 2)
    husk.onTurnStart(cm) # starts the turn in section 2
    husk.damage(60, 'true')
    stored = husk.exuviaeAbsorbedDamage
    assert stored > 0
    husk.damage(20, 'true')
    assert husk.exuviaeAbsorbedDamage == stored # only the first hit
    husk.onTurnStart(cm)
    assert husk.exuviaeAbsorbedDamage == 0 and husk.exuviaeBonusDamage == pytest.approx(stored * 0.3)
    husk.onTurnStart(cm)
    assert husk.exuviaeBonusDamage == pytest.approx(stored * 0.3) # not healed or stored a second time


def test_exuviae_temper_regeneration_does_not_outlive_combat():
    husk, cm = _fight('Exuviae')
    husk.temper = 5
    husk._recalculateStats(False, True)
    assert husk.modifiers.total('hp_regen') > 0
    husk.onCombatEnd()
    assert husk.modifiers.total('hp_regen') == 0


@pytest.mark.parametrize("ascendancy", [None, 'Carapace', 'Ironhide', 'Chrysalis', 'Molt', 'Exuviae'])
def test_every_ascendancy_survives_a_short_fight(ascendancy):
    husk, cm = _fight(ascendancy)
    for _ in range(40):
        if cm.checkBattleEnd():
            break
        unit = cm.getCurrentUnit()
        if unit.team == 'player':
            husk.onTurnStart(cm)
            cm.performAttack(husk, cm.allAlive[0], next(iter(husk._abilities)))
        cm.nextTurn()
