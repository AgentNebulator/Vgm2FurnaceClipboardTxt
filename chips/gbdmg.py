from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip, bit, Wavetable
from furnacehelper import hzToNoteName
from furnacefiles import Instrument
from enum import IntEnum

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# useful docs:
# furnace gb docs with effects list https://github.com/tildearrow/furnace/blob/master/doc/7-systems/game-boy.md
# furnace gb instrument editor https://github.com/tildearrow/furnace/blob/master/doc/4-instrument/game-boy.md
# Pan Docs register explanations https://gbdev.io/pandocs/Audio_Registers.html
# libvgm core: https://github.com/ValleyBell/libvgm/blob/master/emu/cores/gb_mame.c

class GBInstrument(Instrument):

    TYPE = 2  # Game Boy

    def displayName(self): return "Default Game Boy"

    # Just sets software envelope on

    def features(self, ctx: ContextManager) -> list[tuple[bytes, bytearray]]:
        # SOURCE: Furnace src/engine/instrument.cpp:1285 writeFeatureGB
        payload = bytearray()
        payload += bytes([(0 << 5) | (0 << 4) | 15])  # envLen=0, envDir=down, envVol=15
        payload += bytes([255])                        # soundLen (255 = unused)
        payload += bytes([8 | 1])                      # soundLenInfinite | softEnv
        payload += bytes([0])                          # hwSeqLen
        return [(b"GB", payload)]

class gbReg(IntEnum):
    NR10 = 0x00,
    NR11 = 0x01,
    NR12 = 0x02,
    NR13 = 0x03,
    NR14 = 0x04,
    # 0x05      # channel 2 has no sweep register
    NR21 = 0x06,
    NR22 = 0x07,
    NR23 = 0x08,
    NR24 = 0x09,
    NR30 = 0x0A,
    NR31 = 0x0B,
    NR32 = 0x0C,
    NR33 = 0x0D,
    NR34 = 0x0E,
    # 0x0F          # channel 4 has no sweep register
    NR41 = 0x10,
    NR42 = 0x11,
    NR43 = 0x12,
    NR44 = 0x13,
    NR50 = 0x14,
    NR51 = 0x15,    # AUDTERM (FF25): sound panning
    NR52 = 0x16,    # AUDENA (FF26): audio master control
    # 0x17 - 0x1F unused
    # Wave RAM:
    AUD3W0 = 0x20,
    AUD3W1 = 0x21,
    AUD3W2 = 0x22,
    AUD3W3 = 0x23,
    AUD3W4 = 0x24,
    AUD3W5 = 0x25,
    AUD3W6 = 0x26,
    AUD3W7 = 0x27,
    AUD3W8 = 0x28,
    AUD3W9 = 0x29,
    AUD3WA = 0x2A,
    AUD3WB = 0x2B,
    AUD3WC = 0x2C,
    AUD3WD = 0x2D,
    AUD3WE = 0x2E,
    AUD3WF = 0x2F

# from Furnace source code... this is crazy lossy though so we should only use it for clipboard legacy format
NOISE_NOTE_LEGACY = {
    0x00: "G#5", 0x01: "G-5", 0x02: "F#5", 0x03: "F-5", 0x04: "E-5", 0x05: "D#5", 0x06: "D-5", 0x07: "C#5",
    0x10: "G-5", 0x11: "F#5", 0x12: "E-5", 0x13: "D-5", 0x14: "C-5", 0x15: "B-4", 0x16: "A#4", 0x17: "A-4",
    0x20: "F#5", 0x21: "E-5", 0x22: "C-5", 0x23: "A#4", 0x24: "G#4", 0x25: "G-4", 0x26: "F#4", 0x27: "F-4",
    0x30: "E-5", 0x31: "C-5", 0x32: "G#4", 0x33: "F#4", 0x34: "E-4", 0x35: "D#4", 0x36: "D-4", 0x37: "C#4",
    0x40: "C-5", 0x41: "G#4", 0x42: "E-4", 0x43: "D-4", 0x44: "C-4", 0x45: "B-3", 0x46: "A#3", 0x47: "A-3",
    0x50: "G#4", 0x51: "E-4", 0x52: "C-4", 0x53: "A#3", 0x54: "G#3", 0x55: "G-3", 0x56: "F#3", 0x57: "F-3",
    0x60: "E-4", 0x61: "C-4", 0x62: "G#3", 0x63: "F#3", 0x64: "E-3", 0x65: "D#3", 0x66: "D-3", 0x67: "C#3",
    0x70: "C-4", 0x71: "G#3", 0x72: "E-3", 0x73: "D-3", 0x74: "C-3", 0x75: "B-2", 0x76: "A#2", 0x77: "A-2",
    0x80: "G#3", 0x81: "E-3", 0x82: "C-3", 0x83: "A#2", 0x84: "G#2", 0x85: "G-2", 0x86: "F#2", 0x87: "F-2",
    0x90: "E-3", 0x91: "C-3", 0x92: "G#2", 0x93: "F#2", 0x94: "E-2", 0x95: "D#2", 0x96: "D-2", 0x97: "C#2",
    0xA0: "C-3", 0xA1: "G#2", 0xA2: "E-2", 0xA3: "D-2", 0xA4: "C-2", 0xA5: "B-1", 0xA6: "A#1", 0xA7: "A-1",
    0xB0: "G#2", 0xB1: "E-2", 0xB2: "C-2", 0xB3: "A#1", 0xB4: "G#1", 0xB5: "G-1", 0xB6: "F#1", 0xB7: "F-1",
    0xC0: "E-2", 0xC1: "C-2", 0xC2: "G#1", 0xC3: "F#1", 0xC4: "E-1", 0xC5: "D#1", 0xC6: "D-1", 0xC7: "C#1",
    0xD0: "C-2", 0xD1: "G#1", 0xD2: "E-1", 0xD3: "D-1", 0xD4: "C-1", 0xD5: "B-0", 0xD6: "A#0", 0xD7: "A-0",
    0xE0: "G#1", 0xE1: "E-1", 0xE2: "C-1", 0xE3: "A#0", 0xE4: "G#0", 0xE5: "G-0", 0xE6: "F#0", 0xE7: "F-0",
    0xF0: "E-1", 0xF1: "C-1", 0xF2: "G#0", 0xF3: "F#0", 0xF4: "E-0", 0xF5: "D#0", 0xF6: "D-0", 0xF7: "C#0",
}

GB_MAX_PANNING = 0xF
# 0811 and 08FF (and everything in between) sound the same, it's just a matter of taste for how they look
# I like 08FF better because it matches all other chips and is most visually obvious.
# You can change this to 0x1 if you want in your build.

class GBDMG(Chip):
    NAME = "GBDMG"  # Game Boy DMG
    FURNACE_CHIP_ID = 0x04
    WAVETABLE_OUTPUT = True

    CHIP_FURNACE_DEFAULT_EFFECTS = {f"08{GB_MAX_PANNING:X}{GB_MAX_PANNING:X}",
                                    "1100", "1200", "1300", "1400"}

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 4)
        # yes, GB dual chip really exists:
        # https://vgmrips.net/packs/pack/heiankyo-alien-game-boy

        # full chip state stored here
        self.snd_regs = [[0] * 0x30 for _ in range(self.CHIP_COUNT)] # two banks

        # helper variables
        self.pendingNote = [False] * self.CHANNELS
        self.lastNote: list[str | int | None] = [None] * self.CHANNELS # int is there for raw freq noise

        self.waves: list[bytes] = []  # distinct wave RAM contents, in order (intentionally not per-chip)
        self.waveDirty = [False] * self.CHIP_COUNT  # wave RAM written since the last settle
        self.waveIndex: list[int | None] = [None] * self.CHIP_COUNT  # which wavetable is loaded right now

    def AUD1SWEEP(self, whichChip: int) -> int:
        return self.snd_regs[whichChip][gbReg.NR10]

    def AUDTERM(self, whichChip: int) -> int:
        return self.snd_regs[whichChip][gbReg.NR51]

    def AUDENA(self, whichChip: int) -> int:
        return self.snd_regs[whichChip][gbReg.NR52]

    def audioOn(self, whichChip: int) -> bool:
        # snd_control.on in libvgm
        return bool(self.AUDENA(whichChip) & 0x80)

    def AUD4POLY(self, whichChip: int) -> int:
        return self.snd_regs[whichChip][gbReg.NR43]

    def noiseRaw(self, whichChip) -> int:
        # strip bit 3 which is LFSR width
        return self.AUD4POLY(whichChip) & 0xF7

    def channelPanning(self, channel) -> tuple[int | None, int | None]:
        whichChip, localChannel = divmod(channel, self.BASE_CHANNELS)
        left = GB_MAX_PANNING if bit(self.AUDTERM(whichChip), 4 + localChannel) else 0
        right = GB_MAX_PANNING if bit(self.AUDTERM(whichChip), localChannel) else 0
        if not (left or right):
            return None, None  # silence will be produced via volume 0
        return left, right

    def getChannelControl(self, channel: int, attribute: int) -> int:
        assert self.CHANNELS > channel >= 0, "channel out of bounds!"
        whichChip, localChannel = divmod(channel, self.BASE_CHANNELS)
        return self.snd_regs[whichChip][localChannel * 5 + attribute]

    def lengthTimer(self, channel):
        # AUD*LEN
        # "<base> + 1 controls the length timer"
        AUDXLEN = self.getChannelControl(channel, 1)
        if (channel % self.BASE_CHANNELS) == 2:
            return AUDXLEN
        else:
            # everything except the wavetable only has 6 bits
            return AUDXLEN & 0b0011_1111

    def duty(self, channel):
        assert (channel % self.BASE_CHANNELS) < 2, "only the first and second channels have duty!"
        AUDXLEN = self.getChannelControl(channel, 1)
        return (AUDXLEN & 0b1100_0000) >> 6  # only the top two bits

    def volume(self, ch: int) -> int:
        if (ch % self.BASE_CHANNELS) == 2:  # wave: NR32 bits 5-6 are a SHIFT
            AUD3LEVEL = self.getChannelControl(ch, 2)
            outputLevelShift = (AUD3LEVEL & 0b0110_0000) >> 5  # We only want bits 5 and 6
            return (0, 15, 11, 7)[outputLevelShift]  # need to manually map it cuz thats how furnace goes
        else:
            AUDXENV = self.getChannelControl(ch, 2)
            return AUDXENV >> 4  # only the top 4 bits

    def dacOn(self, ch: int) -> bool:
        if (ch % self.BASE_CHANNELS) == 2:
            AUD3ENA = self.getChannelControl(ch, 0)
            return bool(AUD3ENA & 0x80)  # only bit 7
        else:
            AUDXENV = self.getChannelControl(ch, 2)
            # "Setting bits 3-7 of this register all to 0
            # (initial volume = 0, envelope = decreasing) turns the DAC off"
            return bool(AUDXENV & 0b1111_1000)

    def period(self, channel: int) -> int:
        # for first, second, and third channels only
        assert (channel % self.BASE_CHANNELS) < 3, "noise doesn't have a period!"
        AUDXLOW = self.getChannelControl(channel, 3)
        AUDXHIGH = self.getChannelControl(channel, 4)
        highPeriod = AUDXHIGH & 0b0000_0111  # only the low 3 bits are the period
        return (highPeriod << 8) | AUDXLOW  # concatenate the low to the high

    def hz(self, period) -> float: # for the tonal channels
        return self.CLOCK_SPEED / (16 * (2048 - period))

    def noiseNote(self, whichChip) -> str:
        # remove bit 3 which is LFSR width
        return NOISE_NOTE_LEGACY[self.noiseRaw(whichChip)]

    def settleWave(self, whichChip: int):
        """Drivers clear the DAC, rewrite wave RAM with commands, then
        switch the DAC back on. DAC-enable is the moment the waveform has
        settled."""
        self.waveDirty[whichChip] = False
        wave = bytes(self.snd_regs[whichChip][gbReg.AUD3W0:gbReg.AUD3WF + 1]) # We already have the whole wave in memory!
        if wave not in self.waves:
            self.waves.append(wave)
        self.waveIndex[whichChip] = self.waves.index(wave)

    def parse_command(self, _cmd: int, operands: list[int], ctx: ContextManager):
        # 0xB3 aa dd : GameBoy DMG, write value dd to register aa
        # Note: Register 00 equals GameBoy address FF10.
        register = operands[0]
        data = operands[1]  # value

        dual = bool(register & 0x80)
        register &= ~0x80
        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)

        if register == gbReg.NR52:
            if not data & 0x80:
                # We're powering off...
                self.snd_regs[int(dual)][0x00:0x17] = [0] * 0x17  # ...most stuff gets cleared but wave RAM survives

            self.snd_regs[int(dual)][gbReg.NR52] = data & 0x80  # only bit 7 of NR52 is writable
            return

        if not self.audioOn(dual):
            return  # libvgm: all other writes are discarded while powered off

        if 0x17 <= register <= 0x1F:
            self.reportUnknownRegister(register, data, ctx)
            return

        self.snd_regs[int(dual)][register] = data

        if gbReg.AUD3W0 <= register <= gbReg.AUD3WF:    # Wrote to the wave registers
            self.waveDirty[int(dual)] = True  # Mark that
        elif register == gbReg.NR30 and data & 0x80 and self.waveDirty[int(dual)]:
            # Wave is switching back on and wave RAM changed in the meantime.
            self.settleWave(dual)

        localChannel, field = divmod(register, 5)
        if localChannel < self.BASE_CHANNELS and field == 4 and data & 0x80:
            # "channel" is not necessarily always valid here, so have to check that we're in-bounds.
            channel = localChannel + self.get_dual_offset(dual) # ultra niche dual case
            self.pendingNote[channel] = True    # we triggered a note!

    def flushRow(self, ctx: ContextManager):
        for ch in range(self.CHANNELS):
            whichChip, localCh = divmod(ch, self.BASE_CHANNELS)
            # Note
            if localCh < 3: # tones (pulses and wave)
                period = self.period(ch)
                hz = self.hz(period)
                noteValue, detune = hzToNoteName(hz)
            else:
                detune = None # noise has no detune
                if ctx.legacy: # legacy noise mode
                    noteValue = self.noiseNote(whichChip) # noise has no detune
                else:
                    noteValue = self.noiseRaw(whichChip)

            if self.dacOn(ch) and self.volume(ch):  # Don't do anything unless we can actually play
                self.applyDetune(ch, detune, ctx)   # Always apply detune
                if self.pendingNote[ch] or noteValue != self.lastNote[ch]:
                    inst = self.currentInstrument(ch, GBInstrument(), ctx)
                    self.lastNote[ch] = noteValue
                    if localCh == 3 and not ctx.legacy:
                        # noise needs to be raw frequency cuz of lossy furnace weirdness
                        assert isinstance(noteValue, int)
                        self.writeRawNote(ch, noteValue, ctx, inst)
                    else:
                        assert isinstance(noteValue, str)
                        self.writeNote(ch, noteValue, ctx, inst)
            self.pendingNote[ch] = False    # Note trigger has been done

            # Volume
            self.writeVolume(ch, self.volume(ch), ctx)

            # Panning
            left, right = self.channelPanning(ch)
            if left is not None and right is not None:
                # If volume is zero, there's no point in writing any panning effects.
                self.writeEffect(ch, 0x08, (left << 4) | right, ctx)

            if localCh < 2: # pulses 1 and 2
                if localCh == 0: # pulse 1 only
                    # setup sweep, sweep direction
                    AUD1SWEEP = self.getChannelControl(ch, 0)
                    sweepTime = (AUD1SWEEP >> 4) & 0b0000_0111
                    sweepShift = AUD1SWEEP  & 0b0000_0111
                    sweepDirection = bit(AUD1SWEEP, 3)

                    self.writeEffect(ch, 0x13, (sweepTime << 4) | sweepShift, ctx)
                    self.writeEffect(ch, 0x14, sweepDirection, ctx)

                # duty
                self.writeEffect(ch, 0x12, self.duty(ch), ctx)
            elif localCh == 2:
                index = self.waveIndex[whichChip]
                if index is not None:
                    self.writeEffect(ch, 0x10, index, ctx)
            elif localCh == 3: # Noise-exclusive effects
                lsfrWidth = (self.AUD4POLY(whichChip) >> 3) & 1 # 0 = long, 1 = short
                self.writeEffect(ch, 0x11, lsfrWidth, ctx)


    def finishUp(self, ctx: ContextManager):
        print("WARNING: The Game Boy noise is written in raw frequency notes, which you will need a developer Furnace "
              "build for. Also you may need to export to VGM then render that in foobar2000 to be accurate. "
              "Use your ears!")
        if not self.waves:
            # Wave RAM loaded but the channel never switched on. Some Super Mario Land
            # tracks apparently do this. Just emit nothing.
            return
        wavetables = []
        for index, wave in enumerate(self.waves):
            # get the samples from each waveram dump
            samples = []
            for byte in wave:
                samples.append((byte >> 4) & 0xF)   # high nibble plays first
                samples.append(byte & 0xF)          # then low
            wavetables.append(
                Wavetable(samples, 15, f"{self.NAME} wave {index:02}"))
        self.write_wavetable_files(wavetables, ctx)