from __future__ import annotations
from typing import TYPE_CHECKING
from enum import IntEnum
from chips.base import Chip, signed8
from furnacefiles import Instrument, macroBlock, macroFeature
from furnacehelper import hzToNoteName

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# https://github.com/tildearrow/furnace/blob/master/src/engine/platform/sound/lynx/Mikey.cpp

VOLMAX = 127


class MikeyInstrument(Instrument):

    TYPE = 23  # Lynx

    def displayName(self): return f"Mikey duty {self.duty}"

    def __init__(self, duty: int = 0):
        self.duty = duty

    def features(self, ctx: ContextManager) -> list[tuple[bytes, bytearray]]:
        # SOURCE: https://github.com/tildearrow/furnace/blob/master/papers/newIns.md
        # Lynx duty is (bizarrely) only reachable through a macro
        ctx.debug.write(f"Duty macro: {self.duty:#05x}\n")
        return [macroFeature(macroBlock(0x02, [self.duty]))]


class lynxReg(IntEnum):
    VOLCNTRL = 0x0,
    FEEDBACK = 0x1,
    OUTPUT = 0x2,
    SHIFT = 0x3,
    BACKUP = 0x4,
    CONTROL = 0x5,
    COUNTER = 0x6,
    OTHER = 0x7,

    ATTENREG0 = 0x40,
    ATTENREG1 = 0x41,
    ATTENREG2 = 0x42,
    ATTENREG3 = 0x43,
    MPAN = 0x44,
    MSTEREO = 0x50


class Channel:  # AudioChannel
    def __init__(self):
        self.volume: int = 0  # signed
        self.feedback: int = 0
        self.output: int = 0
        self.shift: int = 0
        self.backup: int = 0
        self.control: int = 0
        self.other: int = 0
        # removed "counter", not relevant to conversion

    @property
    def AUD_CNTEN(self):
        return self.control & 0x08

    @property
    def AUD_RELOAD(self):
        return self.control & 0x10

    @property
    def clockSelect(self):
        return self.control & 0x07

    @property
    def duty(self) -> int:
        duty = self.feedback & 0x3F  # taps f0-f5
        duty |= (self.feedback & 0xC0) << 1  # feedback 6-7 -> f10, f11
        duty |= (self.control & 0x80) >> 1  # control bit 7 -> f7
        duty |= (self.control & 0x20) << 4  # control bit 5 -> integrate
        return duty


class Mikey(Chip):
    NAME = "Mikey"  # Lynx
    FURNACE_CHIP_ID = 0xA8

    INSTRUMENT_OUTPUT = True

    CHIP_FURNACE_DEFAULT_EFFECTS = {"08FF"}

    # This is so hacky lol...
    CHIP_NON_PERSISTENT_EFFECTS = {f"3{nybble:X}" for nybble in range(16)}

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 4)

        self.mAudioChannels: list[Channel] = [
            Channel() for _ in range(self.CHANNELS)]
        self.mAttenuationLeft = [0x3c] * self.CHANNELS
        self.mAttenuationRight = [0x3c] * self.CHANNELS
        self.mPan = [0xff] * (1 + dualChip)
        self.mStereo = [0x00] * (1 + dualChip)

        # removed "mRegisterPool", not necessary for conversion

        # helpers
        self.lastNote: list[str | None] = [None] * self.CHANNELS
        self.lfsrWritten: list[bool] = [False] * self.CHANNELS

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        address = operands[0]
        data = operands[1]

        dual: bool = bool(address & 0x80)
        address = (address & ~0x80)

        self.debugPrintCommand(address, data, dual, ctx)
        self.dualSanityCheck(address, dual)

        value = data

        if address < 0x20:
            self.reportUnknownRegister(address, data, ctx)
        elif address < 0x40:
            idx = ((address >> 3) & 3) + self.get_dual_offset(dual)
            match address & 0x7:
                case lynxReg.VOLCNTRL:
                    self.mAudioChannels[idx].volume = signed8(value)
                case lynxReg.FEEDBACK:
                    if value != self.mAudioChannels[idx].feedback:
                        self.WRITTEN_INSTRUMENTS[idx] = False
                    self.mAudioChannels[idx].feedback = value
                case lynxReg.OUTPUT:
                    self.mAudioChannels[idx].output = value
                    self.reportOnce(idx, "dac",
                                    f"{self.variantName} ch{idx}: "
                                    f"OUTPUT written directly — "
                                    f"channel may be playing PCM, derived notes will be wrong\n", ctx)
                case lynxReg.SHIFT:
                    self.mAudioChannels[idx].shift = value
                    self.lfsrWritten[idx] = True
                case lynxReg.BACKUP:
                    self.mAudioChannels[idx].backup = value
                case lynxReg.CONTROL:
                    if (value & 0xA0) != (self.mAudioChannels[idx].control & 0xA0):
                        self.WRITTEN_INSTRUMENTS[idx] = False
                    self.mAudioChannels[idx].control = value
                case lynxReg.COUNTER:
                    pass  # Not relevant to conversion
                case lynxReg.OTHER:  # high nibble -> shift register bits 8-11, low nibble -> timer
                    self.mAudioChannels[idx].other = value
                    self.lfsrWritten[idx] = True
        else:
            idx = (address & 3) + self.get_dual_offset(dual)
            match address:
                case lynxReg.ATTENREG0 | lynxReg.ATTENREG1 | lynxReg.ATTENREG2 | lynxReg.ATTENREG3:
                    self.mAttenuationRight[idx] = (value & 0x0f) << 2
                    self.mAttenuationLeft[idx] = (value & 0xf0) >> 2
                case lynxReg.MPAN:
                    self.mPan[dual] = value
                case lynxReg.MSTEREO:
                    self.mStereo[dual] = value
                case _:
                    self.reportUnknownRegister(address, data, ctx)

    def freqToNote(self, channel: Channel) -> tuple[str | None, int | None]:
        if not channel.AUD_CNTEN:  # ENABLE_COUNT clear so timer halted
            return None, None
        elif channel.clockSelect == 0x07:  # AUD_LINK: clocked by the previous timer
            return None, None
        frequency = (channel.backup + 1) << channel.clockSelect
        hz = self.CLOCK_SPEED / (64 * frequency)
        return hzToNoteName(hz)

    def sideLevel(self, ch: int, dual: bool, left: bool):
        stBit = (0x10 if left else 0x01) << ch  # ch is 0-3, within the chip
        if self.mStereo[dual] & stBit:
            return 0  # this side is silenced
        if self.mPan[dual] & stBit:
            off = self.get_dual_offset(dual)
            if left:
                atten = self.mAttenuationLeft[ch + off]
            else:
                atten = self.mAttenuationRight[ch + off]
            return atten >> 2
        return 0x0F

    def flushRow(self, ctx: ContextManager):
        for ch in range(self.CHANNELS):
            channel = self.mAudioChannels[ch]

            if channel.backup == 0 and channel.clockSelect == 0:
                self.reportOnce(ch, "maxrate",
                                f"{self.variantName} ch{ch}: "
                                f"backup 0 at fastest clock — LFSR at max rate, "
                                f"probably noise; emitted note is nominal\n", ctx)

            if channel.AUD_CNTEN and not channel.AUD_RELOAD:
                self.reportOnce(ch, "oneshot",
                                f"{self.variantName} ch{ch}: "
                                "counting without reload — one-shot, "
                                f"emitted as a sustained note\n", ctx)

            noteName, detune = self.freqToNote(channel)
            self.applyDetune(ch, detune, ctx)

            if noteName != self.lastNote[ch]:
                self.lastNote[ch] = noteName
                if noteName is None:
                    self.writeNoteOff(ch, ctx)
                else:
                    inst = self.currentInstrument(
                        ch, MikeyInstrument(channel.duty), ctx)
                    self.writeNote(ch, noteName, ctx, inst)

            if self.lfsrWritten[ch]:
                lfsr = channel.shift | ((channel.other & 0xF0) << 4)
                # one character name, three character parameter
                self.writeEffect(ch, 0x3, lfsr, ctx, wideParameter=True)
                self.lfsrWritten[ch] = False

            volume = self.mAudioChannels[ch].volume
            self.writeVolume(ch, min(abs(volume), VOLMAX), ctx)

            isDual = ch >= self.BASE_CHANNELS
            local = ch - self.get_dual_offset(isDual)
            panning = (self.sideLevel(local, isDual, True) <<
                       4) | self.sideLevel(local, isDual, False)
            self.writeEffect(ch, 0x08, panning, ctx)
