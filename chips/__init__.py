from chips.base import Chip
from furnacehelper import Cell
from chips.pokey import Pokey
from chips.ym2203 import YM2203

CHIP_CLASSES: dict[str, type[Chip]] = {cls.NAME: cls for cls in (YM2203, Pokey)}