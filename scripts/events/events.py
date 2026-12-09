from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from scripts.entities import Entity

@dataclass(frozen=True)
class GameEvent:
    pass

@dataclass(frozen=True)
class Narration(GameEvent):
    text: str # rich markup, same as console.print

@dataclass(frozen=True)
class DamageTaken(GameEvent):
    target: Entity
    amount: int
    damageType: str
    shieldPrevented: int
    healthRemaining: int
    maxHealth: int
    parts: Optional[Dict[str, int]] = None # for a hit of several damage types: how much of the damage taken each one was, adding up to 'amount'

@dataclass(frozen=True)
class ShieldAbsorbed(GameEvent):
    target: Entity
    shieldPrevented: int
    healthRemaining: int
    maxHealth: int

@dataclass(frozen=True)
class Healed(GameEvent):
    target: Entity
    amount: int
    reason: Optional[str]
    healthRemaining: int
    maxHealth: int
    quiet: bool # doPrint

