import random
from enum import Enum
from typing import List, Dict
from rich.table import Table
from rich.text import Text
from ..styles import console

class RoomType(Enum):
    COMBAT = "combat"
    ELITE = "elite"
    REST = "rest"
    MERCHANT = "merchant"
    TREASURE = "treasure"
    EVENT = "event"
    BOSS = "boss"

ROOM_STYLES = {
    RoomType.COMBAT: ("⚔", "white"),
    RoomType.ELITE: ("☠", "bold red"),
    RoomType.REST: ("♥", "green"),
    RoomType.MERCHANT: ("$", "gold1"),
    RoomType.TREASURE: ("♦", "cyan"),
    RoomType.EVENT: ("?", "magenta"),
    RoomType.BOSS: ("♛", "bold gold1"),
}
CONNECTOR_STYLE = "grey50"
CELL_WIDTH = 4 # how far apart room columns are drawn

ROOM_LABELS = {
    RoomType.COMBAT: "Combat", RoomType.ELITE: "Elite", RoomType.REST: "Rest", RoomType.MERCHANT: "Merchant",
    RoomType.TREASURE: "Treasure", RoomType.EVENT: "Event", RoomType.BOSS: "Boss",
}

NO_REPEAT_TYPES = {RoomType.REST, RoomType.MERCHANT, RoomType.TREASURE, RoomType.EVENT}

ROOM_WEIGHTS_BY_DEPTH = {
    'early': {RoomType.COMBAT: 45, RoomType.ELITE: 5,  RoomType.REST: 12, RoomType.MERCHANT: 6,  RoomType.TREASURE: 12, RoomType.EVENT: 14},
    'mid':   {RoomType.COMBAT: 38, RoomType.ELITE: 15, RoomType.REST: 12, RoomType.MERCHANT: 5,  RoomType.TREASURE: 11, RoomType.EVENT: 14},
    'late':  {RoomType.COMBAT: 32, RoomType.ELITE: 24, RoomType.REST: 12, RoomType.MERCHANT: 4,  RoomType.TREASURE: 10, RoomType.EVENT: 14},
}

class DungeonNode:
    def __init__(self, nodeId: str, floor: int, column: int, roomType: RoomType):
        self.id = nodeId
        """{floor}-{column}"""
        self.floor = floor
        self.column = column
        self.roomType = roomType
        self.connections: List[str] = []
        self.completed = False

    def __repr__(self):
        return f"<{self.roomType.value} floor={self.floor} column={self.column}>"

class DungeonMapGraph:
    def __init__(self, floorCount: int, width: int = 6, pathCount: int = 6):
        """floorCount includes entrance floor (0) and boss floor (floorCount - 1)"""
        if floorCount < 3:
            raise ValueError(f"A dungeon needs at least 3 floors. This dungeon only generated with {floorCount} floors.")

        self.floorCount = floorCount
        self.width = width
        self.nodes: Dict[str, DungeonNode] = {}
        self.floorNodeIds: List[List[str]] = [[] for _ in range(floorCount)]
        self.startNodeIds: List[str] = []

        self._generatePaths(pathCount)
        self._assignRoomTypes()

    def _nodeId(self, floor: int, column: int) -> str:
        return f"{floor}-{column}"

    def _getOrCreateNode(self, floor: int, column: int, roomType: RoomType) -> DungeonNode:
        nodeId = self._nodeId(floor, column)
        if nodeId not in self.nodes:
            node = DungeonNode(nodeId, floor, column, roomType)
            self.nodes[nodeId] = node
            self.floorNodeIds[floor].append(nodeId)
        return self.nodes[nodeId]

    def _generatePaths(self, pathCount: int):
        """walk 'pathCount random paths top-to-bottom, each drifting between -1 and 1 columns per floor"""
        bossColumn = self.width // 2
        self._getOrCreateNode(self.floorCount - 1, bossColumn, RoomType.BOSS)

        for _ in range(pathCount):
            column = random.randint(0, self.width - 1)
            current = self._getOrCreateNode(0, column, RoomType.COMBAT)
            if not current.id in self.startNodeIds:
                self.startNodeIds.append(current.id)

            for floor in range(1, self.floorCount - 1):
                step = random.choice([-1, 0, 1])
                column = max(0, min(self.width - 1, column + step))
                nextNode = self._getOrCreateNode(floor, column, RoomType.COMBAT)
                if nextNode.id not in current.connections:
                    current.connections.append(nextNode.id)
                current = nextNode

            bossNode = self.nodes[self._nodeId(self.floorCount - 1, bossColumn)]
            if bossNode.id not in current.connections:
                current.connections.append(bossNode.id)

    def _assignRoomTypes(self):
        for nodeId in self.floorNodeIds[0]:
            self.nodes[nodeId].roomType = RoomType.COMBAT # entrance always a fight

        lastRoomFloor = self.floorCount - 2 # floor right before boss

        for floor in range(1, self.floorCount - 1):
            depthFraction = floor / lastRoomFloor
            if depthFraction < 0.34:
                weights = ROOM_WEIGHTS_BY_DEPTH['early']
            elif depthFraction < 0.7:
                weights = ROOM_WEIGHTS_BY_DEPTH['mid']
            else:
                weights = ROOM_WEIGHTS_BY_DEPTH['late']

            for nodeId in self.floorNodeIds[floor]:
                node = self.nodes[nodeId]

                if floor == lastRoomFloor:
                    node.roomType = RoomType.REST
                    continue

                predecessorTypes = {
                    self.nodes[pid].roomType for pid in self.nodes
                    if nodeId in self.nodes[pid].connections
                }
                candidates = {
                    rt: w for rt, w in weights.items()
                    if not (rt in NO_REPEAT_TYPES and rt in predecessorTypes)
                }
                if not candidates:
                    candidates = weights

                node.roomType = random.choices(list(candidates.keys()), weights=list(candidates.values()), k=1)[0]

    # -- drawing -- #
    def _x(self, column: int) -> int:
        """horizontal position of a column. Rooms sit CELL_WIDTH apart so a diagonal path has room to sit between two columns"""
        return 2 + column * CELL_WIDTH

    @staticmethod
    def _blankRow(length: int) -> list:
        return [(' ', '')] * length

    def _connectorRows(self, lowerFloor: int, length: int) -> list:
        """The two rows between a floor and the one above it. Top row: where each path travels (straight or diagonal).
        Bottom row, nearest the room: a stem leaving it, which becomes Y or T where the room's path splits."""
        arms = self._blankRow(length)
        stems = self._blankRow(length)

        for nodeId in self.floorNodeIds[lowerFloor]:
            node = self.nodes[nodeId]
            x = self._x(node.column)
            exits = len(node.connections)
            stems[x] = ('Y' if exits == 2 else 'T' if exits >= 3 else '│', CONNECTOR_STYLE)

            for targetId in node.connections:
                targetColumn = self.nodes[targetId].column
                if targetColumn == node.column:
                    arms[x] = ('│', CONNECTOR_STYLE)
                    continue
                glyph = '╱' if targetColumn > node.column else '╲'
                armX = x + (CELL_WIDTH // 2 if targetColumn > node.column else -(CELL_WIDTH // 2))
                existing = arms[armX][0]
                arms[armX] = ('╳' if existing not in (' ', glyph) else glyph, CONNECTOR_STYLE) # two paths crossing

        return [arms, stems]

    def render(self, currentNodeId: str = None, choices: Dict[str, str] = None, entranceNumbers: bool = False) -> Text:
        """Draws the map, boss at the top. `choices` puts a number beside the rooms the player can pick next, and
        `entranceNumbers` numbers the entrances underneath them, in the same order they are offered"""
        choices = choices or {}
        length = self.width * CELL_WIDTH + 2
        rows = []

        for floor in range(self.floorCount - 1, -1, -1):
            row = self._blankRow(length)
            for nodeId in self.floorNodeIds[floor]:
                node = self.nodes[nodeId]
                symbol, colour = ROOM_STYLES[node.roomType]
                x = self._x(node.column)

                if node.id == currentNodeId:
                    row[x] = (symbol, f"bold {colour} reverse")
                elif node.completed:
                    row[x] = (symbol, f"dim {colour}")
                else:
                    row[x] = (symbol, colour)

                for offset, char in enumerate(choices.get(node.id, ''), 1):
                    row[x + offset] = (char, "bold cyan")
            rows.append(row)

            if floor == 0 and entranceNumbers:
                numberRow = self._blankRow(length + 2)
                for number, nodeId in enumerate(self.startNodeIds, 1):
                    for offset, char in enumerate(str(number)):
                        numberRow[self._x(self.nodes[nodeId].column) + offset] = (char, "bold cyan")
                rows.append(numberRow)

            if floor > 0:
                rows.extend(self._connectorRows(floor - 1, length))

        text = Text()
        for row in rows:
            for char, style in row:
                text.append(char, style=style or None)
            text.append("\n")
        return text

    @staticmethod
    def renderKey() -> Text:
        text = Text()
        text.append("Rooms: ", style="bold")
        for roomType, label in ROOM_LABELS.items():
            symbol, colour = ROOM_STYLES[roomType]
            text.append(symbol, style=colour)
            text.append(f" {label}   ")
        text.append("\nPaths: ", style="bold")
        text.append("│ ╱ ╲", style=CONNECTOR_STYLE)
        text.append(" lead to the next room   ")
        text.append("Y", style=CONNECTOR_STYLE)
        text.append(" a room with two ways on   ")
        text.append("T", style=CONNECTOR_STYLE)
        text.append(" three ways on   ")
        text.append("╳", style=CONNECTOR_STYLE)
        text.append(" paths cross")
        return text
