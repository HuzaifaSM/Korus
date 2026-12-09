from typing import List, Optional, NamedTuple, Dict, Iterator, Callable
from enum import Enum
from copy import deepcopy
from collections import deque
from itertools import islice
import random
from .entities import Entity
from .enemies.enemy import Enemy
from .abilities import StatusEffect, resolveEffects
from .styles import (
    console, printWarning, formatDamageBreakdown, pause
)
from .enemies.enemyAi import EnemyAI
from .mathUtils import roundHalfUp
from .events.bus import bus
from .events.events import Narration
from .presenters.combatLogRecorder import CombatLogRecorder
from .events.worldEvents import UnitKilled, HitTaken, AttackBlocked
from .items.marketEffects import modifyOutgoingHit, modifyIncomingHit, ignoresResistance, reflectDebuff
from .items.damageMixing import applyAddedDamage, applyIncreasedDamage, applyMixing
from .hit import Hit, IGNORES_BLOCK, IGNORES_EVASION, IGNORES_ARMOUR, IGNORES_ENERGY_SHIELD

TURN_COST = 100.0 # charge a unit must build between turns. 1.0 speed fills in 100 units, 2.0 fills in 50 etc.
MIN_SPEED = 0.2 # minimum speed, matched in entity
PROJECTION_LENGTH = 10 # how many upcoming turns are shown to the player
LOOKAHEAD_CAP = 50 # safety limit when searching ahead for a team's next turn

class TurnSlot(NamedTuple):
    unit: "CombatUnit"
    time: float

class TurnTimeline:
    def __init__(self, getSpeed: Callable[[object], float], projectionLength: int = PROJECTION_LENGTH):
        self._getSpeed = getSpeed
        self.projectionLength = projectionLength
        self._charge: dict = {} # charge still needed before each unit acts
        self._joinOrder: dict = {} # registration order, final tie-break
        self.clock = 0.0
        self.current: Optional[object] = None

    # -- membership -- #
    def add(self, unit):
        self._charge[unit] = TURN_COST
        self._joinOrder[unit] = len(self._joinOrder)

    def remove(self, unit):
        self._charge.pop(unit, None) # self.current is left alone so a unit that dies on its own turn still finishes that turn

    def shiftCharge(self, unit, fraction: float):
        """pushes a unit's next turn back (positive fraction) or pulls it forward (negative) by a share of a full turn"""
        if unit in self._charge:
            self._charge[unit] = max(0.0, self._charge[unit] + TURN_COST * fraction)

    # -- stepping -- #
    def _speedOf(self, unit) -> float:
        return max(MIN_SPEED, self._getSpeed(unit))

    def _sortKey(self, unit, charge: float, speed: float):
        # soonest first. ties go to fasters unit, then player's side, then whoever joined combat first
        return (round(charge / speed, 6), -speed, 0 if unit.team == 'player' else 1, self._joinOrder[unit])

    def _step(self, charge: dict, speeds: dict):
        """moves time on to the next turn, draining every gauge by that much and refilling actor gauges. returns (unit, elapsed)"""
        unit = min(charge, key=lambda u: self._sortKey(u, charge[u], speeds[u]))
        elapsed = charge[unit] / speeds[unit]
        for other in charge:
            charge[other] = max(0.0, charge[other] - elapsed * speeds[other])
        charge[unit] = TURN_COST
        return unit, elapsed

    def advance(self):
        """takes next turn for real. returns the unit that acts, or None if nobody is left"""
        if not self._charge:
            return None
        speeds = {u: self._speedOf(u) for u in self._charge}
        unit, elapsed = self._step(self._charge, speeds)
        self.clock += elapsed
        self.current = unit
        return unit

    # -- looking aheda (never changes real state) -- #
    def _simulate(self) -> Iterator[TurnSlot]:
        charge = dict(self._charge)
        speeds = {u: self._speedOf(u) for u in charge}
        elapsedTotal = 0.0
        while charge:
            unit, elapsed = self._step(charge, speeds)
            elapsedTotal += elapsed
            yield TurnSlot(unit, elapsedTotal)

    def project(self, count: int = None) -> deque:
        """next `count` turns, soonest first"""
        return deque(islice(self._simulate(), count or self.projectionLength), maxlen=count or self.projectionLength)

    def turnsBefore(self, team: str) -> list:
        """every turn that happens before `team` next acts, e.g. the enemy turns between two player turns"""
        found = []
        for slot in islice(self._simulate(), LOOKAHEAD_CAP):
            if slot.unit.team == team:
                break
            found.append(slot)
        return found

def _actsOn(hit: Hit, ignoring) -> bool:
    """True if a defence that skips the `ignoring` types has anything to act on. A hit that has been reduced to nothing still
    counts by the type it had, so a 0-damage attack rolls the same defences it always did."""
    if hit.parts:
        return hit.portion(ignoring) > 0
    return hit.typeHint not in ignoring

class TurnPhase(Enum):
    PLAYER_TURN = "player"
    ENEMY_TURN = "enemy"
    TURN_END = "turn_end"

class EntropyTracker:
    def __init__(self):
        self.entropy = 0
    
    def rollEvasion(self, evasionRating):
        if evasionRating == 0:
            return False

        baseChance = min(0.75, evasionRating / 50 / 100)

        self.entropy += baseChance * 100

        if self.entropy >= 100:
            self.entropy -= 100
            return True
        else:
            roll = random.random()
            if roll < baseChance:
                self.entropy = max(0, self.entropy - 20)
                return True
            else:
                return False

class CombatUnit:
    def __init__(self, entity: Entity, team: str = "player"):
        self.entity = entity
        self.team = team
        self.hasActed = False
        self.isActive = True
        self.statusEffects: list[StatusEffect] = []
        self.entropyTracker = EntropyTracker()

    def resetTurn(self):
        self.hasActed = False

        if not self.statusEffects:
            return []

        expiredEffects = []
        killers = []
        for effect in self.statusEffects:
            if effect.tick():
                expiredEffects.append(effect)
            if effect.lethalHit is not None:
                killers.append(effect)
                break # nothing left to tick on a dead unit
        
        # Remove expired effects
        for effect in expiredEffects:
            self.statusEffects.remove(effect)
            bus.emit(Narration(f"  [dim]- {effect.name.capitalize()} has worn off![/dim]"))
        return killers

    def rollStunAvoidance(self) -> bool:
        avoidance = self.entity._stats['Bonuses']['stun_avoidance']
        if avoidance <= 0:
            return False
        
        if random.random() * 100 < avoidance:
            bus.emit(Narration(f"  [buff]- {self.entity._name} avoided being stunned! ({avoidance}% chance)[/buff]"))
            return True
        return False

    @property
    def canAct(self) -> bool:
        if not self.isActive:
            return False
        stunned = False
        for effect in self.statusEffects:
            if effect.effectType == 'cc' and effect.name in ['stun', 'freeze']:
                if not self.rollStunAvoidance():
                    stunned = True
                    break
                else:
                    self.statusEffects.remove(effect)
        return not stunned

    @property
    def isStunned(self) -> bool:
        return any(effect.effectType == "cc" and effect.name in ['stun', 'immobilize', 'freeze']
                   for effect in self.statusEffects)

    @property
    def isSlowed(self) -> bool:
        return any(effect.name == "slow" for effect in self.statusEffects)

    def getDamageModifier(self) -> float:
        modifier = 1.0
        for effect in self.statusEffects:
            if effect.name == 'weaken':
                modifier *= (1 - effect.data.get('damageDealtReduction', 0))
            elif effect.name == 'haste':
                modifier *= effect.data.get('damageMultiplier', 1.0)
            elif effect.name == 'daze':
                modifier *= effect.data.get('damageMultiplier', 1.0)

        return modifier

    def getStoneskinModifier(self) -> float:
        """Percentage damage reduction from active Stoneskin stacks, capped at 75%."""
        total = 0.0
        for effect in self.statusEffects:
            if effect.name == 'stoneskin':
                total += effect.data.get('damageReduction', 0)
        return min(total, 0.75)

    def getResistanceModifier(self, damageType: str, attacker=None) -> float:
        baseResist = self.entity._stats['Resistances'].get(damageType, 0)

        ELEMENTAL_TYPES = ['fire', 'cold', 'lightning', 'earth']
        DIVINE_TYPES = ['holy', 'dark', 'arcane']
        OTHERWORLD_TYPES = ['chaos', 'ethereal', 'psychic']

        for effect in self.statusEffects:
            if effect.name == "burn":
                baseResist -= effect.data.get('resistanceReduction', 0)
                continue

            if effect.effectType != "debuff":
                continue

            if effect.name == "exposed":
                baseResist -= effect.data.get('allResistanceReduction', 0)
            elif effect.name == "elemental_exposure" and damageType in ELEMENTAL_TYPES:
                baseResist -= effect.data.get('elementalResistanceReduction', 0)
            elif effect.name == "divine_exposure" and damageType in DIVINE_TYPES:
                baseResist -= effect.data.get('divineResistanceReduction', 0)
            elif effect.name == "otherworld_exposure" and damageType in OTHERWORLD_TYPES:
                baseResist -= effect.data.get('otherworldResistanceReduction', 0)
            elif effect.name == "physical_exposure" and damageType == 'physical':
                baseResist -= effect.data.get('physicalResistanceReduction', 0)

        baseResist = min(baseResist, 75)

        if attacker is not None and baseResist > 0 and ignoresResistance(attacker):
            return 0.0

        if attacker is not None and baseResist > 0:
            pen = max(0, min(200, attacker._stats['Bonuses'].get('resistance_penetration', 0)))
            if pen > 0:
                baseResist *= (1 - pen / 100)

        return baseResist / 100

    def calculateArmourReduction(self, incomingDamage: int, armourIgnorePercent: float = 0.0, armourOverride: float = None) -> float:
        armour = armourOverride if armourOverride is not None else self.entity.armour
        armour *= (1 - armourIgnorePercent)
        if armour <= 0:
            return 0
        reduction = armour / (armour + (10 * incomingDamage))
        return min(0.9, reduction)

    def checkEvade(self, evasionOverride: float = None):
        evasion = evasionOverride if evasionOverride is not None else self.entity.evasion
        return self.entropyTracker.rollEvasion(evasion)

    def getVulnerabilityModifier(self) -> float:
        multiplier = 1.0
        for effect in self.statusEffects:
            if effect.name in ('vulnerable', 'shock', 'brittle'):
                multiplier += effect.data.get('damageTakenMultiplier', effect.data.get('amount', 0))
        return multiplier

class CombatManager:
    def __init__(self):
        self.units: Dict[Entity, CombatUnit] = {}
        self.timeline = TurnTimeline(lambda unit: unit.entity._speed)
        self.currentPhase = TurnPhase.PLAYER_TURN
        self.playerTurns = 0
        self.battleActive = False
        self._enemyPlans = {}
        self.battleLog: list[str] = []
        self._logRecorder: Optional[CombatLogRecorder] = None

    @property
    def turnNumber(self) -> int:
        return max(1, self.playerTurns)

    def registerUnit(self, entity: Entity, team: str = "player") -> CombatUnit:
        unit = CombatUnit(entity, team)
        self.units[entity] = unit
        self.timeline.add(unit)
        return unit

    def unregisterUnit(self, unit: CombatUnit):
        unit.isActive = False
        self.units.pop(unit.entity, None)
        self.timeline.remove(unit)

    def startBattle(self, player: Entity, enemies: List[Entity]):
        self.battleActive = True
        self.playerTurns = 0
        self.units = {}
        self.timeline = TurnTimeline(lambda unit: unit.entity._speed)
        self._enemyPlans = {}
        self.battleLog = []
        self.combatLog: List[str] = []
        if self._logRecorder:
            self._logRecorder.stop()
        self._logRecorder = CombatLogRecorder(bus, self.combatLog, lambda: self.turnNumber)

        self.player = self.registerUnit(player, "player")
        enemyUnits = [self.registerUnit(enemy, "enemy") for enemy in enemies]

        self.player.entity.onCombatStart(self, self.player)
        self.player.entity._mythicDispatch('onCombatStart', self, self.player)
        for enemy, e in zip(enemies, enemyUnits):
            enemy.onCombatStart(self, e)
            enemy._mythicDispatch('onCombatStart', self, e)

        bus.emit(Narration("\n[bold cyan]=== Turn Order ===[/bold cyan]"))
        for i, slot in enumerate(self.timeline.project(), 1):
            teamColour = "green" if slot.unit.team == "player" else "red"
            bus.emit(Narration(f"  [dim]{i}.[/dim] [{teamColour}]{slot.unit.entity._name}[/{teamColour}] [dim]({slot.unit.team}) - Speed: {slot.unit.entity._speed:.2f}[/dim]"))
        pause()

        self._planEnemyTurns() # enemies that are faster than the player act before its first turn, so they plan now
        self._startNextTurn()

    def nextTurn(self):
        if len(self.allAlive) == 0 or not self.battleActive:
            return

        currentUnit = self.getCurrentUnit()
        if currentUnit: # reduce all ability cooldowns by 1 turn
            currentUnit.entity.onTurnEnd()
            currentUnit.entity._mythicDispatch('onTurnEnd')
            for ability in currentUnit.entity._abilities.values():
                if ability.cooldown > 0:
                    ability.cooldown -= 1

        self._startNextTurn()

    def _startNextTurn(self) -> Optional[CombatUnit]:
        """moves onto the next unit that gets to act: ticks its effect, skips its turn if it's stunned, and starts it"""
        for _ in range(LOOKAHEAD_CAP):
            unit = self.timeline.advance()
            if unit is None:
                return None

            stunned = not unit.canAct # checked before its effects tick
            self._resetUnit(unit)
            if self.checkDead(unit.entity): # DOT can kill a unit as its turn begins
                if self.isTeamDefeated('player') or self.isTeamDefeated('enemy'):
                    return unit
                continue

            if unit.team == 'player':
                self.playerTurns += 1
                self._planEnemyTurns() # enemies get information once per player turn, and commit to it

            if stunned:
                bus.emit(Narration(f"[warning]{unit.entity._name} is stunned and cannot act![/warning]"))
                continue

            self._setPhaseForUnit(unit)
            entity = unit.entity
            if not entity.isPlayer: # player's own onTurnStart is called by game loop
                entity.onTurnStart(self)
                entity._mythicDispatch('onTurnStart', self)
                if entity.hasLiveConditionalModifiers():
                    entity._recalculateStats(False, True)
            return unit
        return None

    def getCurrentUnit(self) -> Optional[CombatUnit]:
        return self.timeline.current

    def getUnitsInTeam(self, team: str) -> List[CombatUnit]:
        return [u for u in self.units.values() if u.team == team and u.isActive]

    def getEntitiesInTeam(self, team: str) -> List[Entity]:
        return [e for e, u in self.units.items() if u.team == team and u.isActive]

    def isTeamDefeated(self, team: str) -> bool:
        teamUnits = self.getUnitsInTeam(team)
        return len(teamUnits) == 0 or all(u.entity._isDead for u in teamUnits)

    def checkBattleEnd(self) -> Optional[str]:
        if self.isTeamDefeated("player"):
            self.endBattle()
            return "enemy"
        elif self.isTeamDefeated("enemy"):
            self.endBattle()
            return "player"
        return None

    def endBattle(self):
        self.battleActive = False
        if self._logRecorder:
            self._logRecorder.stop()

    def addStatusEffect(self, target: Entity, statusEffect: StatusEffect, attacker: Entity):
        statusEffect.target = target
        statusEffect.attacker = attacker
        targetUnit = self.units.get(target)
        if targetUnit:
            targetUnit.statusEffects.append(statusEffect)
            bus.emit(Narration(f"  [debuff]- {target._name} is afflicted with {statusEffect.name.capitalize()}![/debuff]"))

    def _resetUnit(self, unit: CombatUnit):
        """Starts a unit's round, and credits any kill its damage over time made to whoever applied it"""
        for effect in unit.resetTurn():
            hit, effect.lethalHit = effect.lethalHit, None
            attacker, victim = effect.attacker, effect.target
            if attacker is None or attacker is victim or attacker._isDead:
                continue
            killData = {'damage': hit.total, 'damageType': hit.primary, 'mechanics': [], 'ability': None, 'hit': hit, 'dot': effect.name}
            attacker.onKill(victim, killData, self)
            attacker._mythicDispatch('onKill', victim, killData, self)
            bus.emit(UnitKilled(attacker, victim))

    @staticmethod
    def _logApplied(hit, attacker):
        """lists the increases a hit has just applied in the damage breakdown, then forgets them so the next flush only lists its own"""
        for reason, fraction, _types in hit.applied:
            attacker._logDamage(reason, percent=fraction)
        hit.applied = []

    def checkDead(self, target: Entity):
        if type(target) is list:
            target = target[0]
        if target._isDead:
            unit = self.units.get(target)
            if unit:
                self.unregisterUnit(unit)
            return True
        return False

    def applyDefenses(self, hit: Hit, combatUnit: CombatUnit = None, armourIgnorePercent: float = 0.0):
        """Runs a hit through its target's defences, shrinking it in place. What each defence did is recorded on the hit.
        Block and evasion are rolled once for the whole hit and remove every part they can touch; armour is worked out on the
        whole armourable total and taken off those parts in proportion. Which parts a defence skips is set in hit.py."""
        target = hit.target
        energyShield = target.energyShield

        if _actsOn(hit, IGNORES_BLOCK): # blocking negates everything apart from ethereal - even 'true' damage
            blockChance = target._stats['Bonuses']['chance_to_block']
            if blockChance > 0 and random.random() * 100 < blockChance:
                hit.blocked = True
                target.onBlock(self)
                target._mythicDispatch('onBlock', self)
                hit.nullify(IGNORES_BLOCK)
                if hit.total <= 0:
                    return

        if _actsOn(hit, IGNORES_EVASION): # psychic and true ignore evasion
            effectiveEvasion = target.getEffectiveEvasion(hit.primary, combatUnit)
            rollCount = max(1, target.getEvasionRollCount(hit.primary))
            if any(combatUnit.checkEvade(effectiveEvasion) for _ in range(rollCount)):
                hit.evaded = True
                target.onEvade(self)
                target._mythicDispatch('onEvade', self)
                hit.nullify(IGNORES_EVASION)
                if hit.total <= 0:
                    return

        if _actsOn(hit, IGNORES_ARMOUR): # ethereal and true ignore armour
            armourable = hit.portion(IGNORES_ARMOUR)
            effectiveArmour = target.getEffectiveArmour(hit.primary, combatUnit)
            reduction = combatUnit.calculateArmourReduction(armourable, armourIgnorePercent, effectiveArmour)
            hit.armourPrevented = armourable * reduction
            hit.reduce(hit.armourPrevented, IGNORES_ARMOUR)

        if _actsOn(hit, IGNORES_ENERGY_SHIELD): # chaos and true ignore energy shield
            shieldable = hit.portion(IGNORES_ENERGY_SHIELD)
            if energyShield > 0 and shieldable >= 0.5: # a hit that would round to 0 damage is ignored by energy shield
                absorbed = roundHalfUp(shieldable) # energy shield is a whole-number pool, so the damage is rounded here
                if absorbed >= energyShield:
                    hit.shieldPrevented = energyShield
                    hit.reduce(energyShield, IGNORES_ENERGY_SHIELD)
                    target._stats['energy_shield'] = 0
                    bus.emit(Narration(f"    [warning]{target._name}'s energy shield was broken![/warning]"))
                    target.onEnergyShieldBroken(self)
                    target._mythicDispatch('onEnergyShieldBroken', self)
                else:
                    hit.shieldPrevented = absorbed
                    target._stats['energy_shield'] -= absorbed
                    bus.emit(Narration(f"    [cyan]{target._name}'s energy shield absorbed {absorbed} damage![/cyan]"))
                    hit.nullify(IGNORES_ENERGY_SHIELD)

    def performAttack(self, attacker: Entity, target: Entity, abilityName: str = None):
        attackerUnit = self.units.get(attacker)
        # target can be a list (multi-target calls) and lists aren't hashable; a self-target keeps targetUnit as None, as before
        targetUnit = None if isinstance(target, list) or target is attacker else self.units.get(target)

        if not attackerUnit:
            return False

        attackerUnit.hasActed = True

        if abilityName and abilityName in attacker._abilities:
            ability = attacker._abilities[abilityName]
            bus.emit(Narration(f"\n[cyan]{attacker._name}[/cyan] uses [bold]{abilityName}[/bold]"))

            if ability.cooldown > 0:
                printWarning(f"  - {abilityName} is on cooldown for {ability.cooldown} more turn(s).")
                return False
            ability.cooldown = ability.maxCooldown  # set here (not just in onAttack) so heal/buff-category abilities go on cooldown too

            staminaBefore = attacker._stamina
            if attackerUnit.team == 'player':
                ability.applyResourceCosts(attacker)
            else:
                attacker._stamina = max(0, attacker._stamina - ability.staminaCost)
            attacker.combatState['staminaSpent'] = max(0, staminaBefore - attacker._stamina) # what a block can refund later

            selfEffects = ability.effects.get('self', {})
            attackerAscendancy = getattr(attacker, '_ascendancy', None)
            ascendancyValue = getattr(attackerAscendancy, 'value', attackerAscendancy)  # enum for enemies, plain string for players
            selfPreservingSubclass = ascendancyValue in ('tank', 'healer')
            isSupportSelfBuff = (
                ability.targets == 'self' and attackerUnit.team != 'player' and
                getattr(getattr(attacker, 'className', None), 'value', None) == 'support' and
                not selfPreservingSubclass
            )
            if ability.targets == 'all_allies':
                effectRecipients = list(self.allAlive)
            elif ability.targets == 'ally':
                effectRecipients = [target]
            elif isSupportSelfBuff:
                allies = [a for a in self.allAlive if a is not attacker and not a._isDead]
                effectRecipients = [random.choice(allies)] if allies else [attacker]
            else:
                effectRecipients = [attacker]

            for recipient in effectRecipients:
                if 'taunt' in selfEffects and hasattr(recipient, 'applyTaunt'):
                    recipient.applyTaunt(selfEffects['taunt'].get('turns', 1))
                if selfEffects:
                    for effect in resolveEffects(selfEffects):
                        self.addStatusEffect(recipient, effect, attacker)

            attacker.onAbilityCast(ability, self)  # fires once per use regardless of category - the only hook heal/buff abilities reach
            attacker._mythicDispatch('onAbilityCast', ability, self)

            targetEffectsDict = ability.effects.get('target', {})
            effectsBeforeTargeting: List[StatusEffect] = []

            targets = []
            if ability.targets == "all":
                if attackerUnit.team == "player":
                    targets = self.allAlive
                else:
                    targets = self.getEntitiesInTeam("player")
            elif ability.targets == "all_allies":
                targets = list(self.allAlive)  # 0-damage, no target-side effects on these - just needs a non-empty list
            elif ability.targets == "multiple":
                numTargets = 2
                if attackerUnit.team == "player":
                    available = self.allAlive
                else:
                    available = self.getEntitiesInTeam("player")
                targets = random.sample(available, min(numTargets, len(available)))
            else:
                if not isinstance(target, list):
                    targets = [target]

            damage = ability.calculateDamage(attacker._damage)
            damageType = ability.damageType if ability.damageType else attacker._damageType
            if attackerUnit:
                damage = damage * attackerUnit.getDamageModifier()

            if 'execute_bonus' in ability.tags:
                if target._health <= target._maxHealth * 0.5:
                    damage = damage * 1.5
                    bus.emit(Narration(f"  [dark_red]{target._name} is below 50% Health - damage increased![/dark_red]"))

            # TARGETING + PRE-DAMAGE MECHANICS

            damage, damageType, targets = attacker.onBeforeDamage(ability, damage, damageType, targets, self)
            for _mResult in attacker._mythicDispatch('onBeforeDamage', ability, damage, damageType, targets, self):
                if isinstance(_mResult, dict):
                    damage = _mResult.get('damage', damage)
                    damageType = _mResult.get('damageType', damageType)
                    targets = _mResult.get('targets', targets)
            effectsBeforeTargeting.extend(attacker._pendingEffects)
            attacker._pendingEffects = []

            if targets is None:
                return True

            # CRITICAL

            attacker.onBeforeCritRoll(targetUnit, targets, self)
            attacker._mythicDispatch('onBeforeCritRoll', targetUnit, targets, self)
            isCrit, critMult = attacker.rollCritical(targetUnit, damage)
            attacker.onAfterCritRoll(targetUnit, targets, self)
            attacker._mythicDispatch('onAfterCritRoll', targetUnit, targets, self)

            if isCrit:
                damage = damage * critMult
                bus.emit(Narration(f"[bold gold1]✨ CRITICAL {'HIT' if damageType != 'heal' else 'HEAL'}! ✨[/bold gold1] [damage]{critMult*100:.0f}%[/damage] {'damage' if damageType != 'heal' else 'healing'}!"))

                damage = attacker.onCrit(targets, self, damage)
                for _mResult in attacker._mythicDispatch('onCrit', targets, self, damage):
                    damage = _mResult
                damage = target.onCriticallyHit(attacker, self, damage, damageType)
                for _mResult in target._mythicDispatch('onCriticallyHit', attacker, self, damage, damageType):
                    damage = _mResult

            # in case either died through extra mechanics
            if self.checkDead(target) and len(targets) == 1:
                return
            if self.checkDead(attacker):
                return

            if damageType == 'heal':
                heal = ability.healBase + (attacker._maxHealth * ability.healPercent) # Entity.heal rounds it
                attacker.heal(heal, reason=abilityName)
            else:
                # DAMAGE
                attacks = 1
                if random.random() < attacker.chanceToMultihit:
                    attacks = attacker.numMultihits
                    attacker.onMultihitActivated()
                    attacker._mythicDispatch('onMultihitActivated')
                    bus.emit(Narration(f"[multihit]Multihit activated! Attacking {attacks} times.[/multihit]"))

                starterDamage = damage * (0.75 if attacks > 1 else 1)

                for _ in range(attacks):
                    for t in targets:
                        if t._isDead: # a prior multihit repetition already killed this target (and unregistered it)
                            continue
                        hit = Hit.single(starterDamage, damageType, attacker=attacker, target=t, ability=ability,
                                         isCrit=isCrit, critMultiplier=critMult if isCrit else 1.0)
                        baseDamageForBreakdown = hit.damage # rounded for display inside formatDamageBreakdown
                        attacker._damageLog = []
                        applyAddedDamage(hit, attacker) # the weapon's added damage of specific types
                        gainedDamage = applyMixing(hit, attacker) # conversions and gains from the attacker's affixes
                        if gainedDamage > 0:
                            attacker._logDamage("Damage Gained as Extra", flat=gainedDamage)
                        applyIncreasedDamage(hit, attacker) # queues increased damage of specific types, applied with the class's own increases below

                        mechanics: List[StatusEffect] = hit.mechanics
                        mechanics.extend(deepcopy(m) for m in effectsBeforeTargeting)
                        mechanics.extend(resolveEffects(targetEffectsDict))

                        targetUnit = self.units.get(t)

                        if targetUnit:
                            vulnMult = targetUnit.getVulnerabilityModifier()
                            if vulnMult > 1.0:
                                hit.damage = hit.damage * vulnMult
                                attacker._logDamage(f"{t._name} Vulnerable", percent=vulnMult - 1.0)

                        if len(targets) > 1:
                            hit.damage = hit.damage * 0.8
                            attacker._logDamage("Multiple Targets", percent=-0.2)
                            bus.emit(Narration(f"  [dim]|- Hitting {t._name}[/dim]"))

                        attacker.onPrepareHit(hit, t, targetUnit, self)
                        for _mResult in attacker._mythicDispatch('onPrepareHit', t, targetUnit, hit.damage, hit.primary, self):
                            hit.damage = _mResult
                        hit.damage, marketStatuses = modifyOutgoingHit(attacker, t, targetUnit, hit.damage)
                        mechanics.extend(marketStatuses)
                        mechanics.extend(attacker._pendingEffects)
                        attacker._pendingEffects = []

                        t.onBeforeHit(hit, attacker, self)
                        for _mResult in t._mythicDispatch('onBeforeHit', hit.damage, hit.primary, attacker, self):
                            hit.damage = _mResult
                        hit.damage = modifyIncomingHit(t, attacker, hit.damage)

                        attacker.onAttack(hit, targetUnit, self, ability, isCrit)
                        for _mResult in attacker._mythicDispatch('onAttack', hit.damage, hit.primary, targetUnit, self, ability, isCrit):
                            if isinstance(_mResult, dict):
                                if 'hitEdit' in _mResult:
                                    _mResult['hitEdit'](hit)
                                hit.damage = _mResult.get('damageDealt', hit.damage)
                                hit.retype(_mResult.get('damageType', hit.primary))
                        hit.applyIncreases() # every increase on the hit (gear, modifiers, class) is added together and applied once
                        hit.applyTaken() # what the target queued before defences (onBeforeHit): its own pool, on top of the damage dealt
                        self._logApplied(hit, attacker)
                        damageType = hit.primary
                        mechanics.extend(attacker._pendingEffects)
                        attacker._pendingEffects = []

                        armourIgnorePercent = attacker.getArmourIgnorePercent()

                        preMitigationDamage = hit.total

                        self.applyDefenses(hit, targetUnit, armourIgnorePercent)
                        evaded = hit.evaded and hit.total <= 0 # a part that no defence can touch still gets through
                        blocked = hit.blocked and hit.total <= 0
                        armourDamagePrevented, esDamagePrevented = hit.armourPrevented, hit.shieldPrevented
                        if armourDamagePrevented > 0:
                            attacker._logDamage(f"{t._name}'s Armour ({armourDamagePrevented / preMitigationDamage:.0%} of the hit)", flat=-armourDamagePrevented)
                        if esDamagePrevented > 0:
                            attacker._logDamage(f"{t._name}'s Energy Shield", flat=-esDamagePrevented)
                        t.onHit(hit, isCrit, attacker, self)
                        for _mResult in t._mythicDispatch('onHit', hit.damage, hit.primary, isCrit, attacker, self):
                            if isinstance(_mResult, dict):
                                hit.damage = _mResult.get('damageTaken', hit.damage)
                                hit.retype(_mResult.get('damageType', hit.primary))
                        hit.applyTaken() # what the target queued once defences were applied (onHit)
                        self._logApplied(hit, attacker)
                        damageType = hit.primary

                        attacker.onDealDamage(hit, t, targetUnit, evaded or blocked, armourDamagePrevented, esDamagePrevented, self)
                        for _mResult in attacker._mythicDispatch('onDealDamage', t, targetUnit, hit.damage, hit.primary, evaded or blocked, armourDamagePrevented, esDamagePrevented, self):
                            hit.damage = _mResult

                        t.onAfterMitigation(hit, attacker, evaded or blocked, armourDamagePrevented, esDamagePrevented, preMitigationDamage, self)
                        for _mResult in t._mythicDispatch('onAfterMitigation', attacker, hit.damage, hit.primary, evaded or blocked, armourDamagePrevented, esDamagePrevented, preMitigationDamage, self):
                            hit.damage = _mResult
                        hit.applyTaken() # and whatever the target queued after mitigation
                        self._logApplied(hit, attacker)
                        finalDamage = hit.total

                        if attacker._stats['Bonuses']['lifesteal'] > 0:
                            heal = finalDamage * (attacker._stats['Bonuses']['lifesteal'] / 100) # Entity.heal rounds it
                            attacker.heal(heal, reason=f"{attacker._stats['Bonuses']['lifesteal']:.0f}% Lifesteal")

                        damageReductionValue = 0
                        if evaded:
                            bus.emit(Narration(f'[evasion bold]{t._name} evaded the attack![/evasion bold]')) # onEvade already ran when the roll succeeded, in applyDefenses
                        elif blocked:
                            bus.emit(Narration(f'[cyan bold]{t._name} blocked the attack![/cyan bold]')) # onBlock already ran when the roll succeeded, in applyDefenses
                            bus.emit(AttackBlocked(t, attacker, tuple(mechanics)))
                        else:
                            if attacker._damageLog:
                                for line in formatDamageBreakdown(baseDamageForBreakdown, attacker._damageLog, finalDamage, hit.primary):
                                    bus.emit(Narration(line))
                            if not hit.isSingleType:
                                bus.emit(Narration(f"  [dim]Damage dealt as: {hit.describe()} (before resistances)[/dim]"))
                            damageReductionValue = t.takeHit(hit, targetUnit)
                            t.onDamaged(hit, attacker, damageReductionValue, self)
                            t._mythicDispatch('onDamaged', attacker, damageReductionValue, armourDamagePrevented, self)
                            bus.emit(HitTaken(t, attacker, finalDamage))

                        if not evaded and (damageType != 'heal' or attackerUnit.team != targetUnit.team): # healing or targeting allies doesn't trigger thorns
                            thorns = t._stats['Bonuses']['thorns']
                            if thorns > 0:
                                bus.emit(Narration(f"- {attacker._name} takes {thorns} Thorns Damage!"))
                            attacker.takeHit(Hit.single(thorns, 'physical', attacker=t, target=attacker, tags={'thorns'}))

                        attacker.onAfterAttack(hit, t, targetUnit, self)
                        attacker._mythicDispatch('onAfterAttack', t, targetUnit, finalDamage, self)

                        if not evaded and not blocked:
                            if mechanics and not t._isDead:
                                for mechanic in mechanics:
                                    mechanic = t.onStatusApplied(mechanic, attacker)
                                    for _mResult in t._mythicDispatch('onStatusApplied', mechanic, attacker):
                                        mechanic = _mResult
                                    mechanic = reflectDebuff(t, attacker, mechanic)
                                    if mechanic:
                                        self.addStatusEffect(t, mechanic, attacker)
                                        if mechanic.effectType == 'cc':
                                            t.onCC(attacker, self)
                                            t._mythicDispatch('onCC', attacker, self)
                            death = self.checkDead(t)
                            if death:
                                killData = {'damage': finalDamage, 'damageType': hit.primary, 'mechanics': mechanics, 'ability': ability, 'hit': hit}
                                attacker.onKill(t, killData, self)
                                attacker._mythicDispatch('onKill', t, killData, self)
                                bus.emit(UnitKilled(attacker, t))
                            else:
                                if attacker.onExecuteCheck(t, self):
                                    t.takeHit(Hit.single(t._health, 'true', attacker=attacker, target=t, tags={'execute'}), targetUnit)
                                    if self.checkDead(t):
                                        bus.emit(UnitKilled(attacker, t))
                                attacker._mythicDispatch('onExecuteCheck', t, self)

            return True

    @property
    def allAlive(self) -> List[Entity]:
        """returns all living enemies"""
        return self.getEntitiesInTeam('enemy')

    def resolveSkeletonAttack(self, wretch: Entity):
        """Necromancer: has the current skeleton ally attack alongside the player's turn"""
        skeleton = getattr(wretch, 'currentSkeleton', None)
        if not skeleton or getattr(wretch, 'skeletonTurns', 0) <= 0:
            return

        targets = self.allAlive
        if not targets:
            return

        target = random.choice(targets)
        bus.emit(Narration(f"\n[dark_red]{skeleton._name}[/dark_red] attacks {target._name}!"))
        target.takeHit(Hit.single(skeleton._damage, skeleton._damageType, attacker=skeleton, target=target, tags={'skeleton'}))
        self.checkDead(target)

    def enemyTurn(self, enemy: Enemy, targets: List[Entity]):
        self.checkDead(enemy)
        if not targets or enemy._isDead:
            return
        aliveTargets = [t for t in targets if not t._isDead]
        if not aliveTargets:
            return

        if enemy in self._enemyPlans: # the decision it committed to at the start of the player's turn
            decision = self._enemyPlans.pop(enemy)
        else: # a spare action the plan did not cover (e.g. haste landed after planning), so decide fresh
            decision = self._decideEnemies().get(enemy)
        enemy.ai.applyDecision(self._validateDecision(enemy, decision), aliveTargets[0], self)

    def _decideEnemies(self) -> dict:
        """Asks the AI engine what every living enemy would do right now. Returns {enemy entity: decision}"""
        enemyUnits = self.getUnitsInTeam('enemy')
        target = self.player.entity
        if not enemyUnits or target._isDead:
            return {}

        allies = [u.entity for u in enemyUnits]
        actionLists = [e.ai.buildActionList(allies) for e in allies]
        buffStates = [any(effect.effectType == 'buff' for effect in u.statusEffects) for u in enemyUnits]
        ignoresDangerStates = [random.random() < getattr(e, 'aggression', 0.3) for e in allies]
        actsDefensivelyStates = [random.random() < getattr(e, 'cautious', 0.3) for e in allies]
        decisions = EnemyAI.decideTurn(allies, target, actionLists, buffStates, ignoresDangerStates, actsDefensivelyStates)

        result = {}
        for index, decision in decisions.items():
            if not 0 <= index < len(allies):
                continue
            decision = dict(decision)
            allyIndex = decision.get('allyTargetIndex') # an index into today's enemy list, which shifts when enemies die, so remember who it meant
            decision['allyEntity'] = allies[allyIndex] if allyIndex is not None and 0 <= allyIndex < len(allies) else None
            result[allies[index]] = decision
        return result

    def _planEnemyTurns(self):
        """Called at the start of each player turn (and at the start of battle). Every enemy that acts before the player's
        next turn commits to a decision now, and keeps it even if things change in between. Its intent is shown to the player."""
        actingSoon = {slot.unit.entity for slot in self.timeline.turnsBefore('player') if slot.unit.team == 'enemy'}
        if not actingSoon:
            self._enemyPlans = {}
            return
        decisions = self._decideEnemies()
        self._enemyPlans = {enemy: decisions.get(enemy) for enemy in actingSoon} # None means the engine gave nothing, so a basic attack

    def _validateDecision(self, enemy: Entity, decision: Optional[dict]) -> Optional[dict]:
        """Promises can go stale (an ability put on cooldown, the chosen ally dying). A decision that can no longer be carried
        out becomes a basic attack, and a heal is re-pointed at the ally it meant"""
        if not decision:
            return None
        fallback = {'actionId': 'basic_attack', 'useConsumable': decision.get('useConsumable', False)}
        actionId = decision.get('actionId', 'basic_attack')

        if actionId == 'basic_heal':
            ally = decision.get('allyEntity')
            living = self.allAlive
            if ally is None or ally is enemy or ally not in living:
                return fallback
            return {**decision, 'allyTargetIndex': living.index(ally)}

        if actionId in enemy._abilities and not enemy._abilities[actionId].canUse(enemy)[0]:
            return fallback
        return decision

    def describeIntent(self, enemy: Entity) -> Optional[str]:
        """One line on what an enemy will do on its next turn, or None if it does not act before the player's next turn"""
        if enemy not in self._enemyPlans:
            return None
        decision = self._validateDecision(enemy, self._enemyPlans[enemy]) or {}
        actionId = decision.get('actionId', 'basic_attack')
        prefix = f"Uses {enemy.consumable.name}, then " if decision.get('useConsumable') and enemy.consumable.useable else ""

        if actionId == 'basic_heal':
            return f"{prefix}[health]Heals an ally[/health]"

        ability = enemy._abilities.get(actionId)
        if ability is None: # basic attack
            damage, damageType, name = enemy._damage, enemy._damageType, "Attack"
        elif ability.isDamaging:
            damage, damageType, name = ability.calculateDamage(enemy._damage), ability.damageType or enemy._damageType, ability.name
        else:
            return f"{prefix}[ability]{ability.name}[/ability]"
        return f"{prefix}[ability]{name}[/ability] - {roundHalfUp(damage)} [{damageType}]{damageType.title()}[/{damageType}]"

    def _setPhaseForUnit(self, unit: CombatUnit):
        if unit.team == "player":
            self.currentPhase = TurnPhase.PLAYER_TURN
        elif unit.team == "enemy":
            self.currentPhase = TurnPhase.ENEMY_TURN

...