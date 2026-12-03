from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING
from .worldEvents import PlayerEvent

if TYPE_CHECKING:
    from scripts.abilities import Ability

@dataclass(frozen=True)
class XpGained(PlayerEvent):
    amount: int
    total: int
    required: int

@dataclass(frozen=True)
class MaxLevelReached(PlayerEvent):
    pass

@dataclass(frozen=True)
class LevelUp(PlayerEvent):
    pass

@dataclass(frozen=True)
class AbilityLearned(PlayerEvent):
    name: str
    ability: Ability
    isNew: bool # False means an existing ability was upgraded
