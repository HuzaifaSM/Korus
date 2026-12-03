from collections import defaultdict
from typing import Callable

class EventBus:
    def __init__(self):
        self._handlers = defaultdict(list)
        """eventType: [(priority, handler)]"""

    def subscribe(self, eventType: type, handler: Callable, priority: int=0) -> Callable:
        entry = (priority, handler)
        self._handlers[eventType].append(entry)
        self._handlers[eventType].sort(key=lambda e: -e[0]) # stable, so equal priorities keep subscription order

        def unsubscribe():
            if entry in self._handlers[eventType]:
                self._handlers[eventType].remove(entry)
        return unsubscribe

    def emit(self, event) -> None:
        for cls in type(event).__mro__: # handler on GameEvent hears every event
            for _, handler in list(self._handlers.get(cls, ())): # copied so handler can unsub mid-emit
                handler(event)

    def clear(self) -> None:
        self._handlers.clear()

bus = EventBus()