from typing import Callable, Dict

class MigrationChain:
    """Upgrades old serialised data one version at a time. Data without a schemaVersion is version 0"""
    def __init__(self, name: str):
        self.name = name
        self._steps: Dict[int, Callable[[dict], None]] = {}

    def step(self, fromVersion: int):
        def register(fn: Callable[[dict], None]):
            assert fromVersion == len(self._steps), f"{self.name}: migration steps must be registered in order, expected {len(self._steps)}"
            self._steps[fromVersion] = fn
            return fn
        return register

    @property
    def current(self) -> int:
        return len(self._steps)

    def upgrade(self, data: dict) -> dict:
        """Changes data in place and returns it. Data from a newer version of the game is left alone"""
        version = data.get('schemaVersion', 0)
        while version in self._steps:
            self._steps[version](data)
            version += 1
        data['schemaVersion'] = max(version, data.get('schemaVersion', 0))
        return data

    def stamp(self, data: dict) -> dict:
        data['schemaVersion'] = self.current
        return data

ENTITY = MigrationChain('entity')
EQUIPMENT = MigrationChain('equipment')

LEGACY_CATEGORICAL_RESISTANCES = ('elemental', 'divine', 'otherworld', 'all')

@ENTITY.step(0)
def entityV1(data: dict):
    # 'elemental', 'divine', 'otherworld' and 'all' used to be stored as real stats, they are now just a shorthand spread into their children at the source
    stats = data.get('stats') or {}
    for legacyName in LEGACY_CATEGORICAL_RESISTANCES:
        for group in ('Resistances', 'Max_Resistances'):
            stats.get(group, {}).pop(legacyName, None)
    if 'rageEffeect' in data: # the key Warrior saves were first written with
        data.setdefault('rageEffect', data['rageEffeect'])
        del data['rageEffeect']

@ENTITY.step(1)
def entityV2(data: dict):
    # enemy_quantity became enemy_rarity. Whatever was stored under the old name carries over to the new one
    bonuses = (data.get('stats') or {}).get('Bonuses', {})
    if 'enemy_quantity' in bonuses:
        bonuses['enemy_rarity'] = bonuses.pop('enemy_quantity')
    for modifier in data.get('modifiers') or []:
        if modifier.get('stat') == 'enemy_quantity':
            modifier['stat'] = 'enemy_rarity'

@EQUIPMENT.step(0)
def equipmentV1(data: dict):
    for slotData in data.get('prefixSlots', []) + data.get('suffixSlots', []):
        affixData = slotData.get('affix') if slotData else None
        if affixData and 'soulbound_soulbound_' in affixData['id']: # soulbound affixes saved before the flag existed
            affixData['soulbound'] = True
