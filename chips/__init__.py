from chips.base import Chip
from chips.pokey import Pokey
from chips.ym2203 import YM2203
from chips.saa1099 import SAA1099

CHIP_CLASSES: dict[str, type[Chip]] = {
    cls.NAME: cls for cls in (YM2203, Pokey, SAA1099)
}
