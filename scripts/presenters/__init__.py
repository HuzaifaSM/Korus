from ..events.bus import bus
from .richPresenter import RichRepresenter

_installed = None

def installDefaultPresenters():
    global _installed
    if _installed is None:
        _installed = RichRepresenter(bus)