from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

class VSU(Chip):
    NAME = "VSU" # aka Virtual Boy Sound Unit. This is the name in the source code of the apps we use

    WAVETABLE_OUTPUT = True

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 6, dualChip)

        self.intervalControl: list[int] = [0] * self.CHANNELS
        self.leftLevel: list[int] = [0]* self.CHANNELS
        self.rightLevel: list[int] = [0] * self.CHANNELS
        self.frequency: list[int] = [0] * self.CHANNELS
        self.envelopeControl: list[int] = [0] * self.CHANNELS
        self.ramAddress: list[int] = [0] * self.CHANNELS
        self.sweepControl: int = 0
        self.waveData: list[list[int]] = [[0] * 32 for _ in range(5)]
        self.modData: list[int] = [0] * 32
        self.envelope = [0] * self.CHANNELS

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = (operands[0] << 8) | operands[1]
        data = operands[2]

        dual: bool = False

        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)

        A: int = (register & 0x7FFF) * 4 # VSU_WRITE format
        V = data

        if A > 0x7FF:
            ctx.debug.write(
                f"VSU write outside the 2 KiB window: word {register & 0x7FFF:04X}\n")
        A &= 0x7FF  # the chip only decodes 11 address bits, so higher writes mirror

        #print(f"{A:02X} {V:02X}")

        # https://github.com/vgmrips/vgmplay-legacy/blob/master/VGMPlay/chips/vsu.c
        # Removed variables that only exist to do stuff that Furnace does for us:
        # counter effects, effFreq, etc
        if A < 0x280:
            self.waveData[A >> 7][(A >> 2) & 0x1F] = V & 0x3F
        elif A < 0x400:
            self.modData[(A >> 2) & 0x1F] = V
        elif A < 0x600:
            ch: int = (A >> 6) & 0xF

            if ch > 5:
                if A == 0x580 and (V & 1):
                    for i in range(6):
                       self.intervalControl[i] &= ~0x80
            else:
                match ((A >> 2) & 0xF):
                    case 0x0:
                        self.intervalControl[ch] = V & ~0x40

                    case 0x1:
                        self.leftLevel[ch] = (V >> 4) & 0xF
                        self.rightLevel[ch] = (V >> 0) & 0xF

                    case 0x2:
                        self.frequency[ch] &= 0xFF00
                        self.frequency[ch] |= V << 0
                        print(self.frequency[ch])

                    case 0x3:
                        self.frequency[ch] &= 0x00FF
                        self.frequency[ch] |= (V & 0x7) << 8

                    case 0x4:
                        self.envelopeControl[ch] &= 0xFF00   # clear lower half
                        self.envelopeControl[ch] |= V << 0
                        self.envelope[ch] = (V >> 4) & 0xF

                    case 0x5:
                        self.envelopeControl[ch] &= 0x00FF
                        if ch == 4 or ch == 5:
                            self.envelopeControl[ch] |= (V & 0x73) << 8
                        else:
                            self.envelopeControl[ch] |= (V & 0x03) << 8

                    case 0x6:
                        self.ramAddress[ch] = V & 0xF

                    case 0x7:
                        if ch == 4:
                            self.sweepControl = V
                    case _:
                        ctx.debug.write(f"VSU write to unmapped address {A:04X}\n")