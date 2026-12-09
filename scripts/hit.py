"""
One attack's damage while it's in flight/moving through combat calculations.
Hits can carry:
    - a mix of damage types, e.g. 70 Physical + 30 Fire
    - attacker, target, crit/not crit
    - status effects to be applied
    - contextualises how target's defenses affected end damage

Rules the mix follows:
- Evasion and block are decided once for overall Hit
- Armour is calculated as the sum of the total hit rather than each part, excluding True and Ethereal damage.
- Each part meets its own resistances, the parts are summed and rounded once by the target before damage is dealt.
- Which parts a defense skips is decided by IGNORES_* table below
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable, Dict, FrozenSet, Iterable, List, Optional, Set, Tuple, TYPE_CHECKING
from .mathUtils import roundHalfUp
from .events.bus import bus
from .events.events import Narration
from .stats import DAMAGE_TYPES, RESISTANCE_GROUPS

if TYPE_CHECKING:
    from .abilities import Ability, StatusEffect
    from .entities import Entity

TRUE_DAMAGE = 'true'
VALID_TYPES: FrozenSet[str] = frozenset(DAMAGE_TYPES) | {TRUE_DAMAGE}

# damage type each defense cannot touch
IGNORES_BLOCK: FrozenSet[str] = frozenset({'ethereal'})
IGNORES_EVASION: FrozenSet[str] = frozenset({'psychic', TRUE_DAMAGE})
IGNORES_ARMOUR: FrozenSet[str] = frozenset({'ethereal', TRUE_DAMAGE})
IGNORES_ENERGY_SHIELD: FrozenSet[str] = frozenset({'chaos', TRUE_DAMAGE})
IGNORES_RESISTANCE: FrozenSet[str] = frozenset({TRUE_DAMAGE})

_EPSILON = 1e-9 # parts smaller are treated as 0

def _checkType(damageType: str) -> str:
    if damageType not in VALID_TYPES:
        raise ValueError(f"Unknown damage type: '{damageType}")
    return damageType

@dataclass(eq=False) # hit is a specific attack, not a value: compare by identity
class Hit:
    attacker: Optional[Entity] = None
    target: Optional[Entity] = None
    ability: Optional[Ability] = None

    parts: Dict[str, float] = field(default_factory=dict) # damageType: amount (unrounded)
    isCrit: bool = False
    critMultiplier: float = 1.0
    mechanics: List[StatusEffect] = field(default_factory=list) # statuses applied if hit lands
    tags: Set[str] = field(default_factory=set) # free-form markers e.g. 'multihit', 'execute'

    # filled in as defenses resolve
    evaded: bool = False
    blocked: bool = False
    armourPrevented: float = 0.0
    shieldPrevented: int = 0

    typeHint: str = 'physical' # the primary type from when the hit last had damage, so a hit that is wiped out keeps its type
    increases: List[Tuple[str, float, Optional[Tuple[str, ...]]]] = field(default_factory=list) # (reason, fraction, types or None for every type), applied together by applyIncreases
    mores: List[Tuple[str, float, Optional[Tuple[str, ...]]]] = field(default_factory=list) # (reason, multiplier) for the rare effect that really is 'more'/'less' damage, applied after every increase
    applied: List[Tuple[str, float, Optional[Tuple[str, ...]]]] = field(default_factory=list) # increases applyIncreases has already applied, kept for the damage breakdown
    takenIncreases: List[Tuple[str, float, Optional[Tuple[str, ...]]]] = field(default_factory=list) # the same, for what the target takes: its own pool, so it multiplies with the damage dealt rather than adding to it
    takenMores: List[Tuple[str, float, Optional[Tuple[str, ...]]]] = field(default_factory=list)

    def __post_init__(self):
        for damageType in self.parts:
            _checkType(damageType)
        self._clean()

    # -- building -- #

    @classmethod
    def single(cls, amount: float, damageType: str = 'physical', **kwargs) -> Hit:
        """a hit made of 1 damage type"""
        return cls(parts={_checkType(damageType): float(amount)}, typeHint=damageType, **kwargs)

    def add(self, damageType: str, amount: float) -> Hit:
        """adds (or removes if negative) damage of one type"""
        _checkType(damageType)
        self.parts[damageType] = max(0.0, self.parts.get(damageType, 0.0) + amount)
        self._clean()
        return self

    def gainAsExtra(self, fromType: str, toType: str, fraction: float) -> Hit:
        """
        adds 'fraction' of current 'fromType' damage as 'toType'. total damage increases
        
        if 'fromType' is 'all', adds % of all other damage values, inlcuding 'toType' to 'toType' as damage.
        valid 'fromType' values: (all default single-damage types), elemental, divine, otherworld, all
        
        'toType' accepts 'true' as a value, but only accepts singular damage types."""
        if toType in RESISTANCE_GROUPS.keys():
            return self
        
        _checkType(toType)
        orig = fromType
        if fromType == 'all':
            fromType = list(DAMAGE_TYPES)
        elif fromType in RESISTANCE_GROUPS.keys():
            fromType = list(RESISTANCE_GROUPS[fromType])
        else:
            fromType = [fromType]

        extra = 0
        for dType in fromType:
            extra += self.parts.get(_checkType(dType), 0.0) * fraction
        if extra > 0:
            self.add(toType, extra)
            bus.emit(Narration(f'Gained {fraction*100:.1f}% of {orig.title()} Damage as {toType.title()} Damage. Total Gain: {extra}'))

        return self

    def convert(self, fromType: str, toType: str, fraction: float) -> Hit:
        """
        moves 'fraction' of current 'fromType' damage as 'toType'. total damage is unchanged
        
        if 'fromType' is 'all', adds % of all other damage values, inlcuding 'toType' to 'toType' as damage.
        valid 'fromType' values: (all default single-damage types), elemental, divine, otherworld, all
        
        'toType' accepts 'true' as a value, but only accepts singular damage types."""
        if toType in RESISTANCE_GROUPS.keys():
            return self

        _checkType(toType)
        if fromType == 'all':
            fromType = list(DAMAGE_TYPES)
        elif fromType in RESISTANCE_GROUPS.keys():
            fromType = list(RESISTANCE_GROUPS[fromType])
        else:
            fromType = [fromType]

        fraction = min(1.0, max(0.0, fraction))

        moves = {dType: self.parts.get(_checkType(dType), 0.0) * fraction for dType in fromType if dType != toType}

        totalMoved = 0 # debug purposes

        for dType, moved in moves.items():
            if moved > 0:
                self.parts[dType] -= moved
                totalMoved += moved

        if totalMoved > 0:
            self.add(toType, totalMoved)
            bus.emit(Narration(f'Converted a total of {totalMoved} damage to {toType.title()} Damage.'))

        return self

    def increase(self, fraction: float, reason: str, types: Optional[Iterable[str]] = None) -> Hit:
        """queues an increase (or a reduction if negative) of 'fraction' (0.1 = 10%) to the damage of 'types', or of every type if None.
        Nothing changes yet: applyIncreases adds every queued increase together and scales each type once, so they never multiply each other"""
        if fraction:
            self.increases.append((reason, fraction, tuple(types) if types is not None else None))
        return self

    def more(self, multiplier: float, reason: str, types: Optional[Iterable[str]] = None) -> Hit:
        """queues a real 'more'/'less' multiplier (1.25 = 25% more, 0.9 = 10% less). It is applied after every increase, so the damage is
        ((base + flat) * increases) * more. Only for effects worded 'More' or 'Less' Damage; everything else is an increase"""
        if multiplier != 1:
            self.mores.append((reason, multiplier, tuple(types) if types is not None else None))
        return self

    def increaseTaken(self, fraction: float, reason: str, types: Optional[Iterable[str]] = None) -> Hit:
        """'increase', for what the target takes (negative for less damage taken that is worded as a reduction). The target's increases are added
        together and applied once by applyTaken, as a pool of their own: damage taken is not part of the damage dealt pool"""
        if fraction:
            self.takenIncreases.append((reason, fraction, tuple(types) if types is not None else None))
        return self

    def moreTaken(self, multiplier: float, reason: str, types: Optional[Iterable[str]] = None) -> Hit:
        """'more', for what the target takes: for effects worded 'Less Damage Taken' (0.9 = 10% less). Applied after the target's increases"""
        if multiplier != 1:
            self.takenMores.append((reason, multiplier, tuple(types) if types is not None else None))
        return self

    def _applyPool(self, increases, mores) -> None:
        """adds each type's increases together and scales it once, then applies the 'more' multipliers. Applied entries are kept in 'applied'"""
        pools: Dict[str, float] = {}
        for _reason, fraction, types in increases:
            for damageType in (types if types is not None else tuple(self.parts)):
                pools[damageType] = pools.get(damageType, 0.0) + fraction
        self.applied.extend(increases)
        for damageType, fraction in pools.items():
            amount = self.parts.get(damageType, 0.0)
            if amount > 0:
                self.add(damageType, amount * fraction)
        for reason, multiplier, types in mores:
            for damageType in (types if types is not None else tuple(self.parts)):
                if damageType in self.parts:
                    self.parts[damageType] *= multiplier
            self._clean()
            self.applied.append((reason, multiplier - 1, types))

    def applyIncreases(self) -> float:
        """applies every queued increase. A type's increases are added together, then its damage is scaled once. returns how much damage that added.
        The increases that were applied move to 'applied', so combat can still list them in the damage breakdown"""
        totalBefore = self.total
        increases, mores = self.increases, self.mores
        self.increases, self.mores = [], []
        self._applyPool(increases, mores)
        return self.total - totalBefore

    def applyTaken(self) -> float:
        """applies what the target queued with increaseTaken / moreTaken, the same way. returns how much damage that added (negative if it took some off)"""
        totalBefore = self.total
        increases, mores = self.takenIncreases, self.takenMores
        self.takenIncreases, self.takenMores = [], []
        self._applyPool(increases, mores)
        return self.total - totalBefore

    def projectedTotal(self) -> float:
        """what the total would be if everything queued, dealt and taken, were applied now. Changes nothing. For things that scale off the damage
        (self damage, lifesteal, stacks gained per damage) while the increases are still waiting to be applied"""
        projected = self.copy()
        projected.applyIncreases()
        projected.applyTaken()
        return projected.total

    def scale(self, multiplier: float) -> Hit:
        """multiplies every part by 'multiplier'"""
        for dType in self.parts:
            self.parts[dType] *= multiplier
        self._clean()
        return self

    def copy(self) -> Hit:
        """independent copy (parts, mechanics and tags are duplicated; entities and ability are shared)"""
        return Hit(
            self.attacker, self.target, self.ability,
            dict(self.parts), self.isCrit, self.critMultiplier,
            list(self.mechanics), set(self.tags),
            self.evaded, self.blocked, self.armourPrevented, self.shieldPrevented, self.typeHint,
            list(self.increases), list(self.mores), list(self.applied), list(self.takenIncreases), list(self.takenMores)
        )

    # -- reading -- #

    @property
    def total(self) -> float:
        return sum(self.parts.values())

    @property
    def primary(self) -> str:
        if not self.parts:
            return self.typeHint
        return max(self.parts, key=self.parts.get)

    def amount(self, damageType: str) -> float:
        return self.parts.get(damageType, 0.0)

    def share(self, damageType: str) -> float:
        """fraction of the hit that is made up of 'damageType', 0-1"""
        total = self.total
        return self.parts.get(damageType, 0.0) / total if total > 0 else 0.0

    def has(self, damageType: str, minimumShare: float = 0.0) -> bool:
        """true if any (or at least 'minimumShare' of) hit is 'damageType'"""
        return self.parts.get(damageType, 0.0) > _EPSILON and self.share(damageType) >= minimumShare

    @property
    def isSingleType(self) -> bool:
        return len(self.parts) <= 1

    def portion(self, ignoring: Iterable[str] = ()) -> float:
        """total of every part a defense would act on, i.e. all parts except those in 'ignoring'"""
        ignoring = frozenset(ignoring)
        return sum(amount for damageType, amount in self.parts.items() if damageType not in ignoring)

    def describe(self) -> str:
        """.e.g. '84 Physical, 36 Fire' rounded per part for display"""
        shown = [f'{roundHalfUp(amount)} {damageType.title()}' for damageType, amount in self.parts.items() if roundHalfUp(amount) > 0]
        return ', '.join(shown) if shown else '0'

    # -- compability -- #

    @property
    def damage(self) -> float:
        return self.total

    @damage.setter
    def damage(self, newTotal: float):
        """sets total, keeping mix. a hit that has been emptied refills as the type it last had"""
        newTotal = max(0.0, newTotal)
        current = self.total
        if len(self.parts) == 1: # exact for a single type, no multiply-by-ratio rounding
            self.parts = {self.primary: newTotal}
            self._clean()
        elif current > _EPSILON:
            self.scale(newTotal / current)
        elif newTotal > 0:
            self.parts = {self.typeHint: newTotal} # an emptied hit keeps the type it had

    @property
    def damageType(self) -> str:
        return self.primary

    @damageType.setter
    def damageType(self, newType: str):
        """collapses whole hit into one type."""
        _checkType(newType)
        self.applyIncreases() # queued increases belong to the types the hit has now, so they are applied before it collapses
        self.applyTaken()
        self.parts = {newType: self.total}
        self.typeHint = newType
        self._clean()

    def retype(self, newType: str) -> Hit:
        """applies a damage type handed back by a hook: a genuine change collapses the whole hit into that type, handing back the same primary type leaves a mix alone"""
        if newType != self.primary:
            self.damageType = newType
        return self

    # -- defenses -- #

    def nullify(self, ignoring: Iterable[str]) -> float:
        """block or evasion. wipes all except 'ignoring' returns amount removed"""
        ignoring = frozenset(ignoring)
        removed = self.portion(ignoring)
        self.parts = {damageType: amount for damageType, amount in self.parts.items() if damageType in ignoring}
        return removed

    def reduce(self, amount: float, ignoring: Iterable[str] = ()) -> float:
        """takes up to 'amount' off parts not in 'ignoring' in proportion to size.
        returns what was actually removed (never more than total damage held)"""
        ignoring = frozenset(ignoring)
        available = self.portion(ignoring)
        removed = min(max(0.0, amount), available)
        if removed <= 0:
            return 0.0
        affected = [damageType for damageType in self.parts if damageType not in ignoring]
        if len(affected) == 1: # exact for a single affected type
            self.parts[affected[0]] = max(0.0, self.parts[affected[0]] - removed)
        else:
            keep = 1 - removed / available
            for damageType in affected:
                self.parts[damageType] *= keep
        self._clean()
        return removed

    def afterResistance(self, resistanceOf: Callable[[str], float]) -> Tuple[float, Dict[str, float]]:
        """each part meets its own resistance. 'resistanceOf(Type)' returns a fraction.
        returns (total, perPart). no rounding here"""
        perPart = {}
        for dType, amount in self.parts.items():
            resistance = 0.0 if dType in IGNORES_RESISTANCE else resistanceOf(dType)
            perPart[dType] = amount * (1 - resistance)
        return sum(perPart.values()), perPart

    # -- internals -- #

    def _clean(self):
        self.parts = {damageType: amount for damageType, amount in self.parts.items() if amount >= _EPSILON}
        if self.parts:
            self.typeHint = max(self.parts, key=self.parts.get)

    def __repr__(self):
        flags = ''.join([' crit' if self.isCrit else '', ' evaded' if self.evaded else '', ' blocked' if self.blocked else ''])
        return f'Hit({self.describe()}{flags})'

    