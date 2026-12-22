from __future__ import annotations

import enum
from typing import TYPE_CHECKING
from chips.base import Chip, bit
from furnacehelper import NOTE_NAMES
from math import log2

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# register id's
class ayReg(enum.IntEnum):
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

class CONFIG_T(enum.IntEnum):
    PSG_DEFAULT = 0x0,
    PSG_PIN26_IS_CLKSEL = 0x1,
    PSG_HAS_INTERNAL_DIVIDER = 0x2,
    PSG_EXTENDED_ENVELOPE = 0x4,
    PSG_HAS_EXPANDED_MODE = 0x8

AY_FEATURES = {
    0x00: 0,  # AY8910
    0x01: 0,  # AY8912
    0x02: 0,  # AY8913
    0x03: CONFIG_T.PSG_PIN26_IS_CLKSEL | CONFIG_T.PSG_HAS_EXPANDED_MODE,  # AY8930
    0x10: CONFIG_T.PSG_PIN26_IS_CLKSEL,  # YM2149
    0x11: CONFIG_T.PSG_PIN26_IS_CLKSEL,  # YM3439
}

AY_VARIANTS = {
        0x00: "AY-3-8910", 0x01: "AY-3-8912", 0x02: "AY-3-8913", 0x03: "AY8930",
        0x10: "YM2149",    0x11: "YM3439",    0x12: "YMZ284",    0x13: "YMZ294",
    }

    # structs
class tone_t:
    def __init__(self):
        self.volume      = 0
        self.duty        = 0
        self.fine        = 0
        self.coarse      = 0

    def set_fine(self, fine):
        self.fine = fine

    def set_coarse(self, coarse):
        self.coarse = coarse

    def set_period(self, fine, coarse):
        self.fine = fine
        self.coarse = coarse

    def get_period(self) -> int:
        return self.fine | (self.coarse << 8)

    def set_volume(self, val):
        self.volume = val

    def set_duty(self, val):
        self.duty = val

class AY8910(Chip):
    NAME = "AY8910" # aka AY-3-8910, AY-3-8912, etc.
    FURNACE_DEFAULT_EFFECTS = {"1200", "2000", "2100", "2200", "2300", "2400"}

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 3, dualChip)

        self.m_tone: list[tone_t] = [tone_t() for _ in range(self.CHANNELS)]
        self.m_regs = [0] * 32
        self.m_mode = 0
        self.m_feature = 0 # default
        self.clkSel = False

        self.touched: set[int] = set()

        self.PERSISTENT_EFFECTS = Chip.BASE_PERSISTENT_EFFECTS | {"12", "20", "21", "22", "23", "24"}

        self.lastNote: list[str | None] = [None] * self.CHANNELS
        self.lastShape: list[int | None] = [None] * self.CHANNELS


    def configureFromHeader(self, headers: bytes):
        if len(headers) <= 0x79:
            return  # in pre-1.51 VGM spec fields are absent
        chipType = headers[0x78]
        self.m_feature = AY_FEATURES.get(chipType, 0)
        self.clkSel = bool(headers[0x79] & 0x10)  # YM2149 pin 26
        self.variantName = AY_VARIANTS.get(chipType, self.NAME)

    def chipDivider(self) -> int:
        divided = (self.m_feature & CONFIG_T.PSG_HAS_INTERNAL_DIVIDER) or \
                  ((self.m_feature & CONFIG_T.PSG_PIN26_IS_CLKSEL) and self.clkSel)
        return 16 if divided else 8

    def freqToNote(self, period: int) -> int:
        if period < 1:
            period = 1
        base = self.CLOCK_SPEED / (self.chipDivider() * period)
        note = round(57 + 12 * log2(base / 27.5))
        return max(0, min(note - 60, len(NOTE_NAMES) - 1))

    def is_expanded_mode(self) -> bool:
        return bool(self.m_feature & CONFIG_T.PSG_HAS_EXPANDED_MODE) and (self.m_mode & 0xe) == 0xa

    def envBit(self):
        return 5 if self.is_expanded_mode() else 4

    def mode(self, ch) -> int:
        tone = not bit(self.m_regs[ayReg.AY_ENABLE], ch)
        noise = not bit(self.m_regs[ayReg.AY_ENABLE], 3 + ch)
        envelope = bit(self.m_regs[ayReg.AY_AVOL + ch], self.envBit())
        return int(tone) | (int(noise) << 1) | (int(envelope) << 2)

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        data = operands[1]

        dual: bool = bool(register & 0x80)
        register = (register & ~0x80)

        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)
        self.ay8910_write_reg(register, data, ctx)

    def ay8910_write_reg(self, r, v, ctx):
        self.touched.add(r)
        changed =  (self.m_regs[r] != v)
        self.m_regs[r] = v # write it to regs
        match r:
            case ayReg.AY_AFINE | ayReg.AY_ACOARSE:
                coarse = self.m_regs[ayReg.AY_ACOARSE] & (0xff if self.is_expanded_mode() else 0xf)
                self.m_tone[0].set_period(self.m_regs[ayReg.AY_AFINE], coarse)
                
            case ayReg.AY_BFINE | ayReg.AY_BCOARSE:
                coarse = self.m_regs[ayReg.AY_BCOARSE] & (0xff if self.is_expanded_mode() else 0xf)
                self.m_tone[1].set_period(self.m_regs[ayReg.AY_BFINE], coarse)
                
            case ayReg.AY_CFINE | ayReg.AY_CCOARSE:
                coarse = self.m_regs[ayReg.AY_CCOARSE] & (0xff if self.is_expanded_mode() else 0xf)
                self.m_tone[2].set_period(self.m_regs[ayReg.AY_CFINE], coarse)
                
            case ayReg.AY_NOISEPER:
                pass
                
            case ayReg.AY_AVOL:
                self.m_tone[0].set_volume(self.m_regs[ayReg.AY_AVOL])
                
            case ayReg.AY_BVOL:
                self.m_tone[1].set_volume(self.m_regs[ayReg.AY_BVOL])
                
            case ayReg.AY_CVOL:
                self.m_tone[2].set_volume(self.m_regs[ayReg.AY_CVOL])
                
            case ayReg.AY_EAFINE:
                self.m_envelope[0].set_fine(self.m_regs[ayReg.AY_EAFINE])

            case ayReg.AY_EACOARSE:
                self.m_envelope[0].set_coarse(self.m_regs[ayReg.AY_EACOARSE])
                
            case ayReg.AY_ENABLE:
                pass # Not used outside games
                
            case ayReg.AY_EASHAPE:
                # this also sets mode
                if self.m_feature & CONFIG_T.PSG_HAS_EXPANDED_MODE:
                    oldMode = self.m_mode
                    self.m_mode = (v >> 4) & 0xf
                    # entering or leaving expanded mode wipes the register file
                    if ((oldMode & 0xe) == 0xa) != ((self.m_mode & 0xe) == 0xa):
                        for i in range(ayReg.AY_EASHAPE):
                            self.ay8910_write_reg(i, 0, ctx)
                            self.ay8910_write_reg(i + 0x10, 0, ctx)
                # the shape nibble itself gets handled by flushRow so imout

            case ayReg.AY_PORTA | ayReg.AY_PORTB:
                pass

            case ayReg.AY_EBFINE | ayReg.AY_EBCOARSE | ayReg.AY_ECFINE | ayReg.AY_ECCOARSE:
                pass

            case ayReg.AY_EBSHAPE | ayReg.AY_ECSHAPE:
                pass

            case ayReg.AY_ADUTY:
                self.m_tone[0].set_duty(self.m_regs[ayReg.AY_ADUTY])
                
            case ayReg.AY_BDUTY:
                self.m_tone[1].set_duty(self.m_regs[ayReg.AY_BDUTY])
                
            case ayReg.AY_CDUTY:
                self.m_tone[2].set_duty(self.m_regs[ayReg.AY_CDUTY])
                
            case ayReg.AY_NOISEAND:
                if changed:
                    self.place_effect(range(self.CHANNELS),0x27, v, ctx)

            case ayReg.AY_NOISEOR:
                if changed:
                    self.place_effect(range(self.CHANNELS),0x28, v, ctx)
                
            case _:
                self.m_regs[r] = 0 # reserved, set as 0

    def flushRow(self, ctx: ContextManager):
        # all the writing is done here
        expanded = self.is_expanded_mode()
        volMask = 0x1f if expanded else 0x0f

        # chip global effects but they only get printed on channel 0
        if expanded:    # AY-8930
            noisePeriod = self.m_regs[ayReg.AY_NOISEPER] & 0xff
            self.writeEffect(0, 0x21, noisePeriod, ctx)
        else:           # all other variants
            # furnace is 31 - register noisefreq
            noisePeriod = self.m_regs[ayReg.AY_NOISEPER] & 0x1f
            self.writeEffect(0, 0x21, 31 - noisePeriod, ctx)
        self.writeEffect(0, 0x23, self.m_regs[ayReg.AY_EAFINE], ctx)
        self.writeEffect(0, 0x24, self.m_regs[ayReg.AY_EACOARSE], ctx)

        if expanded:
            self.writeEffect(0, 0x27, self.m_regs[ayReg.AY_NOISEAND], ctx)
            self.writeEffect(0, 0x28, self.m_regs[ayReg.AY_NOISEOR], ctx)

        for ch in range(self.CHANNELS):
            tone = self.m_tone[ch]
            mode = self.mode(ch)
            envOn = bool(mode & 4)
            volume = self.m_regs[ayReg.AY_AVOL + ch] & volMask

            # write tone / noise / envelope mode thing
            self.writeEffect(ch, 0x20, (mode - 1) & 7, ctx)

            if expanded:
                # write duty cycle
                duty = tone.duty
                self.writeEffect(ch, 0x12, 0x8 if (duty & 0x8) else (duty & 0xf), ctx)

            # 22xy: re-emit even on unchanged param cuz it retriggers note
            if expanded:
                shapeReg = (ayReg.AY_EASHAPE, ayReg.AY_EBSHAPE, ayReg.AY_ECSHAPE)[ch]
            else:
                shapeReg = ayReg.AY_EASHAPE
            if shapeReg in self.touched or self.lastShape[ch] is None: # if changed or first shape
                shape = self.m_regs[shapeReg] & 0x0f
                self.writeEffect(ch, 0x22, (shape << 4) | int(envOn), ctx)
                self.lastShape[ch] = shape

            # note on and off
            audible = (mode & 3) and (volume or envOn) # mode includes either tone or noise
            if audible:
                index = self.freqToNote(tone.get_period())
                noteName = NOTE_NAMES[index]
                if noteName != self.lastNote[ch]:
                    self.lastNote[ch] = noteName
                    self.writeNote(ch, noteName, ctx)
                self.writeVolume(ch, volume, ctx)
            elif self.lastNote[ch] is not None:
                self.writeNoteOff(ch, ctx)
                self.lastNote[ch] = None
        self.touched.clear()




        