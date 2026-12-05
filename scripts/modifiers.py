from dataclasses import dataclass
from enum import Enum
from typing import Dict, Iterator, List, Optional, Tuple
from .stats import STATS

class Lifetime(Enum):
    PERMANENT = 'permanent' # kept for good, and saved
    COMBAT = 'combat' # dropped when combat ends
    TURN = 'turn' # dropped when the entity's own turn ends (and, failing that, when combat ends)

@dataclass(frozen=True)
class Modifier:
    stat: str
    value: float
    source: str
    lifetime: str = Lifetime.PERMANENT

    @property
    def permanent(self) -> bool:
        return self.lifetime == Lifetime.PERMANENT

class ModifierStack:
    """every outside adjustment to an entity's stat, kept per source so each one can be replaced, removed or explained on its own"""
    def __init__(self):
        self._modifiers: Dict[Tuple[str, str], Modifier] = {}

    @staticmethod
    def _lifetime(permanent: bool, lifetime: Lifetime) -> str:
        if lifetime is None:
            return Lifetime.PERMANENT if permanent else Lifetime.COMBAT
        return lifetime

    def set(self, source: str, stat: str, value: float, permanent: bool = True, lifetime: Optional[Lifetime] = None):
        """replaces whatever this source was giving to this stat, a value of 0 removes it.
        `permanent=False` means until combat ends; `lifetime=TURN` means until the entity's turn ends"""
        STATS.get(stat)
        if value == 0:
            self._modifiers.pop((source, stat), None)
        else:
            self._modifiers[(source, stat)] = Modifier(stat, value, source, self._lifetime(permanent, lifetime))

    def add(self, source: str, stat: str, value: float, permanent: bool = True, lifetime: Optional[Lifetime] = None):
        """stacks on top of what this source is already giving, for buffs that build up"""
        current = self._modifiers.get((source, stat))
        self.set(source, stat, (current.value if current else 0) + value, permanent, lifetime)

    def remove(self, source: str, stat: str = None):
        """drops one stat from a source, or everything the source gives if no stat is named"""
        for key in [k for k in self._modifiers if k[0] == source and (stat is None or k[1] == stat)]:
            del self._modifiers[key]

    def clearCombat(self):
        for key in [k for k, m in self._modifiers.items() if not m.permanent]:
            del self._modifiers[key]

    def clearTurn(self) -> bool:
        """drops every modifier that only lasts a turn. Returns whether there was anything to drop, so the caller knows to recalculate"""
        keys = [k for k, m in self._modifiers.items() if m.lifetime == Lifetime.TURN]
        for key in keys:
            del self._modifiers[key]
        return bool(keys)

    def total(self, stat: str) -> float:
        """shorthand stats count towards every real stat they spread into. e.g. elemental_resistance is part of fire_resistance"""
        return sum(m.value for m in self._modifiers.values() if stat in STATS.expand(m.stat))

    def temporaryTotal(self, stat: str) -> float:
        """just what lasts a turn or a combat, for buffs that read back and cap their own stacks"""
        return sum(m.value for m in self._modifiers.values() if not m.permanent and stat in STATS.expand(m.stat))

    def scale(self, stat: str, factor: float):
        """multiplies everything given to exactly this stat, whatever its source or lifetime"""
        for key, m in list(self._modifiers.items()):
            if m.stat == stat:
                self._modifiers[key] = Modifier(m.stat, m.value * factor, m.source, m.lifetime)

    def bySource(self, stat: str) -> Dict[str, float]:
        """where a stat's total comes from, for answering why a number is what it is"""
        return {m.source: m.value for m in self._modifiers.values() if stat in STATS.expand(m.stat)}

    def __iter__(self) -> Iterator[Modifier]:
        return iter(self._modifiers.values())

    def __len__(self) -> int:
        return len(self._modifiers)

    def serialise(self) -> List[dict]:
        return [{'stat': m.stat, 'value': m.value, 'source': m.source} for m in self if m.permanent]

    @classmethod
    def deserialise(cls, data: List[dict]) -> 'ModifierStack':
        stack = cls()
        for entry in data or []:
            stack.set(entry['source'], entry['stat'], entry['value'])
        return stack

