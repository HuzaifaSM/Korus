"""Seeded run of every class and ascendancy: level up, ascend, equip seeded gear, fight, then dump every narration line and the resulting stats.
Run as a script (python tests/golden/goldenRun.py <outputFile>); tests/test_golden.py drives it and compares the result to tests/golden/digests.json.
KORUS_ROOT selects a different tree to run against, it defaults to this one."""
import sys, os, random, builtins, zlib, json
root = os.environ.get('KORUS_ROOT') or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); os.chdir(root); sys.path.insert(0, root); sys.path.insert(0, os.path.join(root, 'tests'))
builtins.input = lambda *a, **k: ''
import scripts.styles as styles
styles.console.print = lambda *a, **k: None
styles.console.input = lambda *a, **k: ''
styles.pause = lambda *a, **k: None
from scripts.presenters import installDefaultPresenters
installDefaultPresenters()
try:
    from scripts.items.marketEffects import installMarketEffects
    installMarketEffects()
except ImportError:
    pass
from scripts.events.bus import bus
from scripts.events.events import Narration
from scripts.combat import CombatManager
from scripts.enemies.enemy import createEnemy
from scripts.player_classes.classes import CLASSES, ASCENDANCIES
from scripts.items.equipmentFactory import EquipmentFactory
from scripts.items.items import ItemRarity
from _playthroughLib import _pickAbility, _makeImmortal

lines = []
bus.subscribe(Narration, lambda e: lines.append(e.text))
SLOTS = ['weapon', 'head', 'chest', 'legs', 'feet', 'ring', 'amulet', 'offhand']

def snapshot(p):
    s = p._stats
    return {'bonuses': dict(s['Bonuses']), 'res': dict(s['Resistances']), 'maxres': dict(s['Max_Resistances']),
            'misc': [s['armour'], s['evasion'], s['max_energy_shield'], p._maxHealth, p._damage, p._speed, p.critChance, p.critMulti, p._baseHealth, p._baseDamage, p._baseSpeed]}

for className in sorted(ASCENDANCIES):
    for asc in ASCENDANCIES[className]:
        random.seed(zlib.crc32(f'{className}{asc}'.encode()))
        lines.append(f'=== {className} / {asc}')
        player = CLASSES[className]('Golden')
        while player._level < 30:
            player.gainExperience(player._xpToNextLevel - player._xp + 1)
        player.updateAscendancy(asc)
        for slot in SLOTS:
            player._equipment[slot] = EquipmentFactory.create(random.choice([30, 55, 80]), slot, random.choice([ItemRarity.RARE, ItemRarity.EPIC, ItemRarity.LEGENDARY]), className, None)
        player._equipment['sigil_1'] = EquipmentFactory.create(55, 'sigil', ItemRarity.EPIC, className, None)
        _makeImmortal(player)
        player._recalculateStats(False)
        lines.append(json.dumps(snapshot(player), sort_keys=True, default=str))
        enemies = [createEnemy(30) for _ in range(3)]
        cm = CombatManager(); cm.startBattle(player, enemies)
        turns = 0
        while cm.battleActive and turns < 80:
            turns += 1
            if cm.checkBattleEnd(): break
            unit = cm.getCurrentUnit()
            if unit.team == 'player':
                player.onTurnStart(cm)
                alive = [e for e in enemies if not e._isDead]
                if alive: cm.performAttack(player, alive[0], _pickAbility(player))
            else:
                cm.enemyTurn(unit.entity, [player])
            if cm.checkBattleEnd(): break
            cm.nextTurn()
        player.onCombatEnd(); player._recalculateStats(False)
        lines.append(json.dumps(snapshot(player), sort_keys=True, default=str))
        # changing ascendancy must restore the pre-ascendancy stats for every class
        if hasattr(player, 'ASCENDANCY_DELTAS') and len(ASCENDANCIES[className]) > 1:
            other = [a for a in ASCENDANCIES[className] if a != asc][0]
            player.updateAscendancy(other); player._recalculateStats(False)
            lines.append(f'switched to {other}: ' + json.dumps(snapshot(player), sort_keys=True, default=str))
open(sys.argv[1], 'w', encoding='utf-8').write('\n'.join(lines))
print('combos done, lines:', len(lines))
