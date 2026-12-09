from typing import Callable, List, Optional
from rich.text import Text
from rich.errors import MarkupError
from ..events.bus import EventBus
from ..events.events import GameEvent, Narration, DamageTaken, ShieldAbsorbed, Healed

class CombatLogRecorder:
    def __init__(self, bus: EventBus, log: List[str], getTurn: Callable[[], int]):
        self._log = log
        self._getTurn = getTurn
        self._unsubscribe = bus.subscribe(GameEvent, self.onEvent)

    def stop(self):
        self._unsubscribe()

    def onEvent(self, e: GameEvent):
        text = self._describe(e)
        if text and text.strip():
            self._log.append(f"[Turn {self._getTurn()}] {text.strip()}")

    def _describe(self, e: GameEvent) -> Optional[str]:
        if isinstance(e, Narration):
            try:
                return Text.from_markup(e.text).plain
            except MarkupError:
                return e.text
        if isinstance(e, DamageTaken):
            if e.parts:
                partsText = " + ".join(f"{amount} {damageType.title()}" for damageType, amount in sorted(e.parts.items(), key=lambda item: -item[1]))
                return f"- {e.target._name} took {e.amount} damage ({partsText}). ({e.shieldPrevented} damage prevented with shield) | HP remaining: {e.healthRemaining} / {e.maxHealth}"
            return f"- {e.target._name} took {e.amount} {e.damageType.title()} damage. ({e.shieldPrevented} damage prevented with shield) | HP remaining: {e.healthRemaining} / {e.maxHealth}"
        if isinstance(e, ShieldAbsorbed):
            return f"- {e.target._name}'s shield fully absorbed the hit! ({e.shieldPrevented} damage prevented with shield) | HP remaining: {e.healthRemaining} / {e.maxHealth}"
        if isinstance(e, Healed) and not e.quiet:
            reasonStr = f" due to {e.reason}" if e.reason else ""
            return f"{e.target._name} healed for {e.amount} HP{reasonStr}. HP Remaining: {e.healthRemaining} / {e.maxHealth}"
        return None
