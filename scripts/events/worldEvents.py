from __future__ import annotations
from dataclasses import dataclass, fields
from typing import ClassVar, Optional, TYPE_CHECKING
from .events import GameEvent

if TYPE_CHECKING:
    from scripts.entities import Entity
    from scripts.items.equipment import Equipment

@dataclass(frozen=True)
class PlayerEvent(GameEvent):
    player: Entity
    questName: ClassVar[Optional[str]] = None # event name that milestones.json and bounties.json trigger on

    def questData(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self) if f.name != 'player'}

@dataclass(frozen=True)
class GoldGained(PlayerEvent):
    amount: int
    questName: ClassVar[str] = 'gold_gained'

@dataclass(frozen=True)
class ResourceGained(PlayerEvent):
    amount: int
    questName: ClassVar[str] = 'resource_gained'

@dataclass(frozen=True)
class ItemFound(PlayerEvent):
    rarity: str
    questName: ClassVar[str] = 'item_found'

@dataclass(frozen=True)
class LevelReached(PlayerEvent):
    level: int
    questName: ClassVar[str] = 'level_reached'

@dataclass(frozen=True)
class BlankItemRevealed(PlayerEvent):
    questName: ClassVar[str] = 'blank_item_revealed'

@dataclass(frozen=True)
class RuneUsed(PlayerEvent):
    category: str
    runeType: str
    questName: ClassVar[str] = 'rune_used'

@dataclass(frozen=True)
class StationUpgraded(PlayerEvent):
    station: str
    level: int
    questName: ClassVar[str] = 'station_upgraded'

@dataclass(frozen=True)
class BlackMarketPurchase(PlayerEvent):
    rarity: str
    questName: ClassVar[str] = 'black_market_purchase'

@dataclass(frozen=True)
class AscendancyChosen(PlayerEvent):
    questName: ClassVar[str] = 'ascendancy_chosen'

@dataclass(frozen=True)
class DestabilisationOutcome(PlayerEvent):
    outcome: str
    questName: ClassVar[str] = 'destabilisation_outcome'

@dataclass(frozen=True)
class BattleWon(PlayerEvent):
    questName: ClassVar[str] = 'battle_won'

@dataclass(frozen=True)
class EnemyKilled(PlayerEvent):
    rarity: str
    className: Optional[str]
    questName: ClassVar[str] = 'enemy_killed'

@dataclass(frozen=True)
class UnitKilled(GameEvent): # any kill from performAttack, enemies killing the player included
    killer: Entity
    victim: Entity

@dataclass(frozen=True)
class TurnStarted(GameEvent): # fired first thing in Entity.onTurnStart, before stats are recalculated
    entity: Entity

@dataclass(frozen=True)
class HitTaken(GameEvent): # a hit that was neither evaded nor blocked, fired once the damage has landed
    victim: Entity
    attacker: Entity
    amount: float

@dataclass(frozen=True)
class AttackBlocked(GameEvent):
    defender: Entity
    attacker: Entity
    mechanics: tuple # the status effects the blocked attack would have applied

@dataclass(frozen=True)
class StatsRecalculated(PlayerEvent): # no questName, the board re-runs its state checks instead
    pass

@dataclass(frozen=True)
class ItemChanged(GameEvent):
    equipment: Equipment
    playerName: str
    note: str = "Created"

@dataclass(frozen=True)
class PlayerSaved(GameEvent):
    player: Entity
    saveNum: int
    campData: Optional[dict]
    gameData: Optional[dict]
