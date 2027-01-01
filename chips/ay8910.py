from __future__ import annotations

from enum import IntEnum
from typing import TYPE_CHECKING
from chips.base import Chip, bit
from furnacehelper import hzToNoteName

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# register id's
class ayReg(IntEnum):
    AY_AFINE    = 0x00,
    AY_ACOARSE  = 0x01,
    AY_BFINE    = 0x02,
    AY_BCOARSE  = 0x03,
    AY_CFINE    = 0x04,
    AY_CCOARSE  = 0x05,
    AY_NOISEPER = 0x06,
    AY_ENABLE   = 0x07,
    AY_AVOL     = 0x08,
    AY_BVOL     = 0x09,
    AY_CVOL     = 0x0a,
    AY_EAFINE   = 0x0b,
    AY_EACOARSE = 0x0c,
    AY_EASHAPE  = 0x0d,
    AY_PORTA    = 0x0e,
    AY_PORTB    = 0x0f,
    AY_EBFINE   = 0x10,
    AY_EBCOARSE = 0x11,
    AY_ECFINE   = 0x12,
    AY_ECCOARSE = 0x13,
    AY_EBSHAPE  = 0x14,
    AY_ECSHAPE  = 0x15,
    AY_ADUTY    = 0x16,
    AY_BDUTY    = 0x17,
    AY_CDUTY    = 0x18,
    AY_NOISEAND = 0x19,
    AY_NOISEOR  = 0x1a,
    AY_TEST     = 0x1f

# To allow Python 3.11 support
AY_REG_VALUES = {m.value for m in ayReg}

class CONFIG_T(IntEnum):
    PSG_DEFAULT = 0x0,
    PSG_PIN26_IS_CLKSEL = 0x1,
    PSG_HAS_INTERNAL_DIVIDER = 0x2,
    PSG_EXTENDED_ENVELOPE = 0x4,
    PSG_HAS_EXPANDED_MODE = 0x8

AY_FEATURES = {
    0x00: 0,  # AY-3-8910
    0x01: 0,  # AY-3-8912
    0x02: 0,  # AY-3-8913
    0x03: CONFIG_T.PSG_PIN26_IS_CLKSEL | CONFIG_T.PSG_HAS_EXPANDED_MODE,  # AY8930
    0x04: 0,  # AY-3-8914
    0x10: CONFIG_T.PSG_PIN26_IS_CLKSEL,  # YM2149
    0x11: CONFIG_T.PSG_PIN26_IS_CLKSEL,  # YM3439
}

AY_VARIANTS = {
    0x00: "AY-3-8910", 0x01: "AY-3-8912", 0x02: "AY-3-8913",
    0x03: "AY8930",    0x04: "AY-3-8914", 0x10: "YM2149",
    0x11: "YM3439",    0x12: "YMZ284",    0x13: "YMZ294"
}

# missing ones aren't in Furnace
AY_FURNACE_TYPES = {
    0x00: 0,   # AY-3-8910
    0x01: 0,   # AY-3-8912  - pin-reduced 8910
    0x02: 0,   # AY-3-8913  - pin-reduced 8910
    0x04: 3,   # AY-3-8914
    0x10: 1,   # YM2149
    0x11: 1,    # YM3439 is auditorily identical to YM2149
    0x12: 1,    0x13: 1 # YMZ284 and YMZ294 are the same but mono... the VGM won't write panning anyway, right?
}

def getShapeRegister(channel: int) -> int:
    # In expanded mode only. In non-expanded mode there's only one shape anyway.
    return (ayReg.AY_EASHAPE, ayReg.AY_EBSHAPE, ayReg.AY_ECSHAPE)[channel]

class AY8910(Chip):
    NAME = "AY8910" # aka AY-3-8910, AY-3-8912, etc.
    FURNACE_CHIP_ID = 0x80

    CHIP_FURNACE_DEFAULT_EFFECTS = {"1200", "2000", "2100", "2200", "2300", "2400"}

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 3)

        self.m_regs = [0] * 32
        self.m_mode = 0
        self.m_feature = 0 # default
        self.clkSel = False

        self.touched: set[int] = set()

        self.lastNote: list[str | None] = [None] * self.CHANNELS
        self.lastShape: list[int | None] = [None] * self.CHANNELS

    def configureFromHeader(self, headers: bytes, ctx: ContextManager):
        if len(headers) <= 0x79:
            return  # in pre-1.51 VGM spec the fields we want to look at are absent
        ayType = headers[0x78]
        self.m_feature = AY_FEATURES.get(ayType, 0)
        self.clkSel = bool(headers[0x79] & 0x10)  # YM2149 pin 26
        self.variantName = AY_VARIANTS.get(ayType, self.NAME)

        furnaceType = AY_FURNACE_TYPES.get(ayType)
        if furnaceType is not None:
            self.setChipType(furnaceType, self.variantName)


        if self.variantName == "AY8930":
            self.FURNACE_CHIP_ID = 0x9a # fully separate chip in Furnace!
            self.separateFurnaceChipWarning(ctx, "Microchip AY8930", "AY-3-8910")

    @property
    def hasInternalDivider(self) -> bool:
        return bool(self.m_feature & CONFIG_T.PSG_HAS_INTERNAL_DIVIDER)

    @property
    def hasClockSelectPin(self) -> bool:
        return bool(self.m_feature & CONFIG_T.PSG_PIN26_IS_CLKSEL)

    @property
    def chipDivider(self) -> int:
        divided = self.hasInternalDivider or (self.hasClockSelectPin and self.clkSel)
        return 16 if divided else 8

    @property
    def is_expanded_mode(self) -> bool:
        return bool(self.m_feature & CONFIG_T.PSG_HAS_EXPANDED_MODE) and (self.m_mode & 0xe) == 0xa

    @property
    def envBit(self):
        return 5 if self.is_expanded_mode else 4

    def freqToNote(self, period: int) -> tuple[str, int]:
        base = self.CLOCK_SPEED / (self.chipDivider * max(1, period))
        return hzToNoteName(base)

    def mode(self, ch) -> int:
        tone = not bit(self.m_regs[ayReg.AY_ENABLE], ch)
        noise = not bit(self.m_regs[ayReg.AY_ENABLE], 3 + ch)
        envelope = bit(self.m_regs[ayReg.AY_AVOL + ch], self.envBit)
        return int(tone) | (int(noise) << 1) | (int(envelope) << 2)

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        data = operands[1]

        dual: bool = bool(register & 0x80)
        register = (register & ~0x80)

        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)
        self.ay8910_write_reg(register, data, ctx)

    def get_period(self, channel: int):
        fine = self.m_regs[ayReg.AY_AFINE + channel * 2]
        coarse = self.m_regs[ayReg.AY_AFINE + channel * 2 + 1] & (
            0xff if self.is_expanded_mode else 0x0f)
        return fine | (coarse << 8)

    def get_duty(self, channel: int):
        if not self.is_expanded_mode:
            return 0x4  # hardwired 50% on plain AY-3-8910
        duty = self.m_regs[ayReg.AY_ADUTY + channel]
        return 0x8 if (duty & 0x8) else (duty & 0xf)

    def ay8910_write_reg(self, r, v, ctx):
        self.touched.add(r) # make a note that we touched the variable
        self.m_regs[r] = v # write it to regs

        if r == ayReg.AY_EASHAPE:
            # this also sets mode
            if self.m_feature & CONFIG_T.PSG_HAS_EXPANDED_MODE:
                oldMode = self.m_mode
                self.m_mode = (v >> 4) & 0xf
                # entering or leaving expanded mode wipes the register file
                if ((oldMode & 0xe) == 0xa) != ((self.m_mode & 0xe) == 0xa):
                    for i in range(ayReg.AY_EASHAPE):
                        self.ay8910_write_reg(i, 0, ctx)
                        self.ay8910_write_reg(i + 0x10, 0, ctx)
            # the shape nibble itself gets handled by flushRow so that's all

        elif r not in AY_REG_VALUES:
            self.m_regs[r] = 0 # reserved, set as 0

        # for all the others we don't need to do anything other than putting in the reg

    def flushRow(self, ctx: ContextManager):
        # all the writing is done here
        volMask = 0x1f if self.is_expanded_mode else 0x0f

        # chip global effects but they only get printed on channel 0
        if self.is_expanded_mode:    # AY-8930
            noisePeriod = self.m_regs[ayReg.AY_NOISEPER] & 0xff
            self.writeEffect(0, 0x21, noisePeriod, ctx)
        else:           # all other variants
            # Furnace and LL-tracker make it so you have to do 31 minus the register noisefreq
            noisePeriod = self.m_regs[ayReg.AY_NOISEPER] & 0x1f
            self.writeEffect(0, 0x21, 31 - noisePeriod, ctx)
        self.writeEffect(0, 0x23, self.m_regs[ayReg.AY_EAFINE], ctx)
        self.writeEffect(0, 0x24, self.m_regs[ayReg.AY_EACOARSE], ctx)

        if self.is_expanded_mode:
            self.writeEffect(0, 0x27, self.m_regs[ayReg.AY_NOISEAND], ctx)
            self.writeEffect(0, 0x28, self.m_regs[ayReg.AY_NOISEOR], ctx)

        for ch in range(self.CHANNELS):
            mode = self.mode(ch)
            envOn = bool(mode & 4)
            volume = self.m_regs[ayReg.AY_AVOL + ch] & volMask

            # write tone / noise / envelope mode thing
            self.writeEffect(ch, 0x20, (mode - 1) & 7, ctx)

            if self.is_expanded_mode:
                # write duty cycle
                duty = self.get_duty(ch)
                self.writeEffect(ch, 0x12, 0x8 if (duty & 0x8) else (duty & 0xf), ctx)

            # 22xy: re-emit even on unchanged param cuz it retriggers note
            if self.is_expanded_mode:
                shapeReg = getShapeRegister(ch)
            else:
                shapeReg = ayReg.AY_EASHAPE
            if shapeReg in self.touched or self.lastShape[ch] is None:
                # if changed or first shape
                shape = self.m_regs[shapeReg] & 0x0f
                self.writeEffect(ch, 0x22, (shape << 4) | int(envOn), ctx)
                self.lastShape[ch] = shape

            # note on and off
            audible = (mode & 3) and (volume or envOn) # mode includes either tone or noise
            if audible:
                noteName, detune = self.freqToNote(self.get_period(ch))
                if not (mode & 1):  # tone off: the "note" is noise, pitch is meaningless
                    detune = None
                if detune is not None:
                    self.applyDetune(ch, detune, ctx)
                if noteName != self.lastNote[ch]:
                    self.lastNote[ch] = noteName
                    self.writeNote(ch, noteName, ctx)
                self.writeVolume(ch, volume, ctx)
            elif self.lastNote[ch] is not None:
                # note off
                self.writeNoteOff(ch, ctx)
                self.lastNote[ch] = None
        self.touched.clear()




        
