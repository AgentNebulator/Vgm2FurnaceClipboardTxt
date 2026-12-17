from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# good sources:
# https://github.com/mamedev/mame/blob/master/src/devices/sound/saa1099.h
# https://github.com/mamedev/mame/blob/master/src/devices/sound/saa1099.cpp

def saa1099Hz(frequency, octave, clock):
    return clock / ((511 - frequency) * 2 ** (8 - octave))

class SAA1099(Chip):
    NAME = "SAA1099"

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 6, dualChip)

        self.freqs: list[int] = [0] * self.CHANNELS