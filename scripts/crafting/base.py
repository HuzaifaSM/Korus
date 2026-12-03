import random
from enum import Enum, auto
from typing import Any, Optional

class CraftOutcome(Enum):
    SUCCESS = auto()
    PARTIAL_SUCCESS = auto()
    NO_EFFECT = auto()
    FAILURE = auto()

class CraftResult:
    def __init__(self,
                 outcome: CraftOutcome, message: str,
                 entropyAdded: float = 0.0,
                 metadata: Optional[dict[str, Any]] = None):
        self.outcome = outcome
        self.message = message
        self.entropyAdded = entropyAdded
        self.metadata = metadata or {}

    @property
    def success(self) -> bool:
        return self.outcome == CraftOutcome.SUCCESS

class CraftingItem:
    name: str = "Unnamed crafting item"
    description: str = "Undefined crafting item"
    minItemLevel: int

    successEntropy: float = 0.0

    minAffixLevel: Optional[int] = None
    minAffixTier: Optional[int] = None
    minItemLevel: Optional[int] = None
    maxTierDelta: Optional[int] = None

    dropWeight: float = 100.0

    def _serialise(self):
        """covers:\n
        - name
        - description
        - successEntropy
        - partialSuccessEntropy
        - minAffixLevel
        - minAffixTier
        - minItemLevel
        - maxTierDelta
        - dropWeight"""
        return {
            'name': self.name,
            'description': self.description,
            'successEntropy': self.successEntropy,
            'partialSuccessEntropy': self.partialSuccessEntropy,
            'minAffixLevel': self.minAffixLevel,
            'minAffixTier': self.minAffixTier,
            'minItemLevel': self.minItemLevel,
            'maxTierDelta': self.maxTierDelta,
            'dropWeight': self.dropWeight
        }

    @classmethod
    def deserialise(cls, data):
        rune = cls()
        rune.name = data.get('name', 'Rune')
        rune.description = data.get('description', 'A crafting item')
        rune.successEntropy = data.get('successEntropy', 0.0)
        rune.partialSuccessEntropy = data.get('partialSuccessEntropy', 0.0)
        rune.minAffixLevel = data.get('minAffixLevel', None)
        rune.minAffixTier = data.get('minAffixTier', None)
        rune.minItemLevel = data.get('minItemLevel', None)
        rune.maxTierDelta = data.get('maxTierDelta', None)
        rune.dropWeight = data.get('dropWeight', cls.dropWeight)
        return rune

    def __rich__(self):
        return self.__str__()

    def __str__(self) -> str:
        string = f"[cyan bold]Name:[/cyan bold] {self.name}\n[cyan bold]Description:[/cyan bold] {self.description}\n[red3]Entropy Added:[/red3] {self.successEntropy} | [dim]Minimum Item Level: {self.minItemLevel}[/dim]"
        return string

    requiresCraftable: bool = True
    checksItemLevel: bool = True
    emptySlotKind: Optional[str] = None # 'prefix' / 'suffix' limits getRandomEmptySlot, None means either

    def apply(self, item, player=None) -> CraftResult:
        blocked = self.checkPreconditions(item)
        if blocked:
            return blocked
        result = self.craft(item, player)
        item.refreshIfStale() # runes no longer have to remember update() and _generateName()
        return result

    def checkPreconditions(self, item) -> Optional[CraftResult]:
        if self.requiresCraftable and not item.craftable:
            return CraftResult(outcome=CraftOutcome.NO_EFFECT, message='Item cannot be modified')
        if self.checksItemLevel and self.minItemLevel is not None and item.level < self.minItemLevel:
            return CraftResult(outcome=CraftOutcome.NO_EFFECT, message='Item level is too low')
        return None

    def craft(self, item, player=None) -> CraftResult:
        raise NotImplementedError

    def getRandomEmptySlot(self, item):
        slots = item.emptySlots(self.emptySlotKind)
        return random.choice(slots) if slots else None

...