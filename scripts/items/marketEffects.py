import random
from copy import deepcopy
from dataclasses import dataclass
from typing import Callable, Union

from ..events.bus import bus
from ..events.events import Narration
from ..events.worldEvents import UnitKilled, TurnStarted, HitTaken, AttackBlocked
from ..mathUtils import roundHalfUp

NEGATIVE_EFFECT_TYPES = ('debuff', 'cc', 'dot')
SIPHON_STACK_LIMIT = 10 # kills a crit siphon can stack over, per fight
RANDOM_STATUSES = ('bleed', 'burn', 'poison', 'curse', 'slow', 'blind', 'weaken', 'vulnerable', 'shock', 'exposed')

# -- helpers -- #

def affixTotal(entity, stat: str) -> float:
    return sum(e.affixTotal(stat) for e in getattr(entity, '_equipment', {}).values() if e)

def _combatState(entity) -> dict:
    return getattr(entity, 'combatState', {})

def _statuses(entity) -> list:
    unit = getattr(entity, 'combatUnit', None)
    return unit.statusEffects if unit else []

def _negative(statuses) -> list:
    return [s for s in statuses if s.effectType in NEGATIVE_EFFECT_TYPES]

def _chance(percent: float) -> bool:
    return percent > 0 and random.random() * 100 < percent

def _applyStatus(target, status, source):
    unit = getattr(target, 'combatUnit', None)
    if unit is None:
        return
    status.target = target
    status.attacker = source
    unit.statusEffects.append(status)
    bus.emit(Narration(f"  [debuff]- {target._name} is afflicted with {status.name.capitalize()}![/debuff]"))

def _cleanseOne(entity, reason: str):
    unit = getattr(entity, 'combatUnit', None)
    debuffs = _negative(unit.statusEffects) if unit else []
    if not debuffs:
        return
    status = random.choice(debuffs)
    if status.applied:
        status._applySecondaryEffect(True) # undoes the side effect the status was holding (slowed speed, reduced healing, etc.)
    unit.statusEffects.remove(status)
    bus.emit(Narration(f"[bold]{reason}:[/bold] {entity._name} cleanses {status.name.capitalize()}"))

# -- passive conditionals, recalculated with the rest of the stats like mythic conditional_modifier lines -- #

@dataclass(frozen=True)
class ConditionalAffix:
    grants: str # the stat the affix hands out while its condition holds
    condition: Callable # (entity, healthFraction) -> 0 when off, otherwise how many times the affix applies (True counts as once)
    scale: Union[float, Callable] = 1.0 # converts the affix value into the granted stat's units. may depend on the entity

def _lowHealth(entity, healthFraction) -> bool:
    return healthFraction < 0.5

def _fullHealth(entity, healthFraction) -> bool:
    return healthFraction >= 1

def _debuffCount(entity, healthFraction) -> int:
    return len(_negative(_statuses(entity)))

def _notYetHit(entity, healthFraction) -> bool:
    return getattr(entity, 'combatUnit', None) is not None and not _combatState(entity).get('hitTaken')

CONDITIONAL_AFFIXES = {
    'armour_increase_low_hp': ConditionalAffix('increased_armour', _lowHealth),
    'evasion_increase_low_hp': ConditionalAffix('increased_evasion', _lowHealth),
    'energy_shield_increase_low_hp': ConditionalAffix('increased_energy_shield', _lowHealth),
    'speed_increase_low_hp': ConditionalAffix('speed', _lowHealth, lambda entity: entity._baseSpeed / 100), # a percentage of base speed, granted as flat speed
    'resistance_increase_low_hp': ConditionalAffix('all_resistance', _lowHealth),
    'healing_magnitude_low_hp': ConditionalAffix('healing_magnitude', _lowHealth),
    'crit_multi_full_hp': ConditionalAffix('crit_multi', _fullHealth, 0.01), # flat crit multi is rolled in whole percentage points
    'resistance_per_status_effect': ConditionalAffix('all_resistance', _debuffCount),
    'damage_reduction_per_status_effect': ConditionalAffix('less_damage_taken', _debuffCount),
    'evasion_increase_until_hit': ConditionalAffix('increased_evasion', _notYetHit),
}

def hasConditionalAffixes(entity) -> bool:
    return any(affixTotal(entity, stat) for stat in CONDITIONAL_AFFIXES)

def applyConditionalAffixes(entity, maxHealth: float):
    """maxHealth is the maximum the recalculation is about to settle on, entity._maxHealth is still the unfinished base value at this point"""
    healthFraction = entity._health / maxHealth if maxHealth > 0 else 1.0
    for stat, rule in CONDITIONAL_AFFIXES.items():
        total = affixTotal(entity, stat)
        granted = 0
        if total:
            times = rule.condition(entity, healthFraction)
            if times:
                scale = rule.scale(entity) if callable(rule.scale) else rule.scale
                granted = total * times * scale
        entity.modifiers.set(f'affix:{stat}', rule.grants, granted, permanent=False)

# -- defences converted from the item's own base defence, read by the equipment loop in _recalculateStats -- #

SECONDARY_DEFENCES = {'secondary_armour': 'armour', 'secondary_evasion': 'evasion', 'secondary_energy_shield': 'energy_shield'}

def secondaryDefences(equipment) -> dict:
    """Extra defence this item grants from its secondary_* affixes, as a percentage of its own base defence"""
    base = getattr(equipment, 'defenseValue', 0)
    extra = {}
    for stat, defence in SECONDARY_DEFENCES.items():
        percent = equipment.affixTotal(stat)
        if percent:
            extra[defence] = extra.get(defence, 0) + base * percent / 100
    return extra

# -- queries asked by the combat code at the moment they matter -- #

_STATUS_HUNTERS = {
    'damage_increase_vs_bleeding': ('bleed', 'Bleeding Target'),
    'damage_increase_vs_burning': ('burn', 'Burning Target'),
    'damage_increase_vs_poisoned': ('poison', 'Poisoned Target'),
    'damage_increase_vs_cursed': ('curse', 'Cursed Target'),
}

def modifyOutgoingHit(attacker, target, targetUnit, damage: float):
    """Applies every damage-dealt market affix to one hit. Returns (damage, status effects the hit should also apply)"""
    steps = [] # (label, multiplier)
    present = {s.name for s in targetUnit.statusEffects} if targetUnit else set()

    for stat, (status, label) in _STATUS_HUNTERS.items():
        percent = affixTotal(attacker, stat)
        if percent and status in present:
            steps.append((label, 1 + percent / 100))

    perStatus = affixTotal(attacker, 'damage_increase_per_enemy_status_effect')
    if perStatus and targetUnit:
        count = len(_negative(targetUnit.statusEffects))
        if count:
            steps.append((f"{count} Status Effect{'s' if count > 1 else ''} on Target", 1 + perStatus * count / 100))

    fullHp = affixTotal(attacker, 'damage_increase_vs_full_hp')
    if fullHp and target._health >= target._maxHealth:
        steps.append(('Full Health Target', 1 + fullHp / 100))

    afterBlock = affixTotal(attacker, 'damage_after_blocking')
    if afterBlock and _combatState(attacker).pop('blockedLast', False): # spent by the first hit after the block
        steps.append(('Blocking', 1 + afterBlock / 100))

    if _chance(affixTotal(attacker, 'chance_to_deal_double_damage')):
        steps.append(('Double Damage', 2.0))

    for label, multiplier in steps:
        damage *= multiplier
        attacker._logDamage(label, percent=multiplier - 1)

    extraStatuses = []
    if _chance(affixTotal(attacker, 'chance_to_apply_random_status')):
        from ..abilities import resolveEffects # imported here because abilities.py imports this module
        extraStatuses = resolveEffects({random.choice(RANDOM_STATUSES): {}})
    return damage, extraStatuses

def modifyIncomingHit(defender, attacker, damage: float) -> float:
    percent = affixTotal(defender, 'first_hit_damage_reduction')
    if percent and not _combatState(defender).get('hitTaken'):
        reduction = min(percent, 100) / 100 # a hit cannot be reduced below nothing
        attacker._logDamage(f"{defender._name}'s First Hit Guard", percent=-reduction)
        damage *= 1 - reduction
    return damage

def ignoresResistance(attacker) -> bool:
    if _chance(affixTotal(attacker, 'chance_to_ignore_resistance')):
        bus.emit(Narration(f"  [dim]- {attacker._name}'s attack ignores resistance[/dim]"))
        return True
    return False

def critChanceBonusAgainst(attacker, targetUnit) -> float:
    percent = affixTotal(attacker, 'crit_chance_vs_debuffed')
    if percent and targetUnit is not None and _negative(getattr(targetUnit, 'statusEffects', [])):
        return percent / 100
    return 0.0

def reflectDebuff(defender, attacker, status):
    """Returns the status effect if it lands on the defender, or None if it was reflected back at the attacker"""
    if status is None or status.effectType not in NEGATIVE_EFFECT_TYPES:
        return status
    if not _chance(affixTotal(defender, 'chance_to_reflect_debuff')):
        return status
    bus.emit(Narration(f"[bold]Reflect:[/bold] {defender._name} reflects {status.name.capitalize()} back at {attacker._name}"))
    _applyStatus(attacker, deepcopy(status), defender)
    return None

def staminaCostMultiplier(entity) -> float:
    percent = affixTotal(entity, 'stamina_cost_reduction_high_stamina')
    if percent and entity._maxStamina > 0 and entity._stamina / entity._maxStamina > 0.5:
        return max(0.0, 1 - percent / 100)
    return 1.0

def consumableMultiplier(entity) -> float:
    return 1 + affixTotal(entity, 'consumable_effect_increase') / 100

def shieldGenerationMultiplier(entity) -> float:
    return 1 + affixTotal(entity, 'shield_generation_effect_increase') / 100

def slowMultiplier(entity) -> float:
    return max(0.0, 1 - affixTotal(entity, 'slow_magnitude_reduction') / 100)

# -- event handlers -- #

def _siphonDamageOnKill(event: UnitKilled):
    percent = affixTotal(event.killer, 'siphon_damage_on_kill')
    if not percent:
        return
    gained = roundHalfUp(event.victim._baseDamage * percent / 100)
    event.killer.modifiers.add('affix:siphon_damage_on_kill', 'added_damage', gained, permanent=False)
    event.killer._recalculateStats(False, True)
    bus.emit(Narration(f"[bold]Siphon:[/bold] {event.killer._name} drains {gained} damage from {event.victim._name} until the fight ends"))

def _siphonHealthOnKill(event: UnitKilled):
    percent = affixTotal(event.killer, 'siphon_health_on_kill')
    if percent:
        event.killer.heal(event.victim._maxHealth * percent / 100, reason='Siphon')

def _siphonSpeedOnKill(event: UnitKilled):
    percent = affixTotal(event.killer, 'siphon_speed_on_kill')
    if not percent:
        return
    killer = event.killer
    gained = round(getattr(event.victim, '_speed', 0) * percent / 100, 2)
    held = killer.modifiers.bySource('speed').get('affix:siphon_speed_on_kill', 0)
    gained = min(gained, killer._baseSpeed - held) # the siphoned speed can never more than double the killer's own
    if gained <= 0:
        return
    killer.modifiers.add('affix:siphon_speed_on_kill', 'speed', gained, permanent=False)
    killer._recalculateStats(False, True)
    bus.emit(Narration(f"[bold]Siphon:[/bold] {killer._name} drains {gained} speed from {event.victim._name} until the fight ends"))

def _siphonCrit(affix: str, stat: str, label: str):
    def handler(event: UnitKilled):
        percent = affixTotal(event.killer, affix)
        if not percent:
            return
        perKill = percent / 1000 # a tenth of the rolled value per kill, in percentage points
        held = event.killer.modifiers.bySource(stat).get(f'affix:{affix}', 0)
        gained = min(perKill, perKill * SIPHON_STACK_LIMIT - held)
        if gained <= 0.0000001:
            return
        event.killer.modifiers.add(f'affix:{affix}', stat, gained, permanent=False) # crit chance and multi read modifiers live, no recalculation needed
        bus.emit(Narration(f"[bold]Siphon:[/bold] {event.killer._name} gains {gained * 100:.1f}% {label} until the fight ends"))
    return handler

def _cleanseOnKill(event: UnitKilled):
    if _chance(affixTotal(event.killer, 'chance_to_cleanse_on_kill')):
        _cleanseOne(event.killer, 'Cleanse')

def _cleanseOnTurnStart(event: TurnStarted):
    if _chance(affixTotal(event.entity, 'chance_to_cleanse_on_turn_start')):
        _cleanseOne(event.entity, 'Cleanse')

def _onHitTaken(event: HitTaken):
    victim = event.victim
    _combatState(victim)['hitTaken'] = True
    if victim._isDead:
        return
    blockGain = affixTotal(victim, 'block_chance_gain_on_damage_taken')
    if blockGain:
        victim.modifiers.add('affix:block_chance_gain_on_damage_taken', 'chance_to_block', blockGain, permanent=False)
    if blockGain or affixTotal(victim, 'evasion_increase_until_hit'):
        victim._recalculateStats(False, True)

def _onAttackBlocked(event: AttackBlocked):
    defender = event.defender
    state = _combatState(defender)

    if defender.modifiers.bySource('chance_to_block').get('affix:block_chance_gain_on_damage_taken'):
        defender.modifiers.remove('affix:block_chance_gain_on_damage_taken') # the built-up block chance is spent by blocking
        defender._recalculateStats(False, True)

    if affixTotal(defender, 'damage_after_blocking'):
        state['blockedLast'] = True

    refund = affixTotal(defender, 'stamina_refund_on_block')
    spent = state.get('staminaSpent', 0)
    if refund and spent > 0:
        gained = roundHalfUp(spent * min(refund, 100) / 100)
        defender._stamina = min(defender._maxStamina, defender._stamina + gained)
        if gained > 0:
            bus.emit(Narration(f"[bold]Refund:[/bold] {defender._name} regains {gained} stamina from the block"))

    reflectable = _negative(event.mechanics)
    if reflectable and _chance(affixTotal(defender, 'chance_to_reflect_status_on_block')):
        status = deepcopy(random.choice(reflectable))
        bus.emit(Narration(f"[bold]Reflect:[/bold] {defender._name} reflects {status.name.capitalize()} back at {event.attacker._name}"))
        _applyStatus(event.attacker, status, defender)

# every market stat that something actually reads, the stat registry marks these as wired
EVENT_AFFIXES = {
    'siphon_damage_on_kill', 'siphon_health_on_kill', 'siphon_speed_on_kill', 'siphon_crit_chance_on_kill',
    'siphon_crit_damage_on_kill', 'chance_to_cleanse_on_kill', 'chance_to_cleanse_on_turn_start',
    'block_chance_gain_on_damage_taken', 'stamina_refund_on_block', 'chance_to_reflect_status_on_block',
}
QUERY_AFFIXES = {
    'chance_to_deal_double_damage', 'damage_increase_vs_bleeding', 'damage_increase_vs_burning', 'damage_increase_vs_poisoned',
    'damage_increase_vs_cursed', 'damage_increase_vs_full_hp', 'damage_increase_per_enemy_status_effect', 'damage_after_blocking',
    'chance_to_apply_random_status', 'first_hit_damage_reduction', 'chance_to_ignore_resistance', 'crit_chance_vs_debuffed',
    'chance_to_reflect_debuff', 'stamina_cost_reduction_high_stamina', 'consumable_effect_increase',
    'shield_generation_effect_increase', 'slow_magnitude_reduction',
}
IMPLEMENTED = set(CONDITIONAL_AFFIXES) | set(SECONDARY_DEFENCES) | EVENT_AFFIXES | QUERY_AFFIXES

_unsubscribers = []

def installMarketEffects():
    """Safe to call more than once, the subscriptions are only made the first time"""
    if _unsubscribers:
        return
    for event, handler in (
        (UnitKilled, _siphonDamageOnKill),
        (UnitKilled, _siphonHealthOnKill),
        (UnitKilled, _siphonSpeedOnKill),
        (UnitKilled, _siphonCrit('siphon_crit_chance_on_kill', 'crit_chance', 'crit chance')),
        (UnitKilled, _siphonCrit('siphon_crit_damage_on_kill', 'crit_multi', 'crit multi')),
        (UnitKilled, _cleanseOnKill),
        (TurnStarted, _cleanseOnTurnStart),
        (HitTaken, _onHitTaken),
        (AttackBlocked, _onAttackBlocked),
    ):
        _unsubscribers.append(bus.subscribe(event, handler))
