from chips.base import Chip
from chips.pokey import Pokey
from chips.ym2203 import YM2203
from chips.saa1099 import SAA1099
from chips.huc6280 import HuC6280
from chips.ay8910 import AY8910
from chips.wswan import WSwan
from chips.vsu import VSU
from chips.k051649 import K051649
from chips.mikey import Mikey
from chips.es5503 import ES5503
from chips.sn76489 import SN76489, T6W28
from chips.gbdmg import GBDMG

CHIP_CLASSES: dict[str, type[Chip]] = {
    cls.NAME: cls for cls in (
      YM2203,
      Pokey,
      SAA1099,
      HuC6280,
      VSU,
      AY8910,
      WSwan,
      K051649,
      Mikey,
      ES5503,
      SN76489, T6W28,  # closely related chips in the same file
      GBDMG
    )
}
