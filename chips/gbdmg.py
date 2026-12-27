from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip, bit, Wavetable
from enum import IntEnum

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# useful docs:
# furnace gb docs with effects list https://github.com/tildearrow/furnace/blob/master/doc/7-systems/game-boy.md
# furnace gb instrument editor https://github.com/tildearrow/furnace/blob/master/doc/4-instrument/game-boy.md
# Pan Docs register explanations https://gbdev.io/pandocs/Audio_Registers.html
# libvgm core: https://github.com/ValleyBell/libvgm/blob/master/emu/cores/gb_mame.c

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

GB_MAX_PANNING = 0xF # 0x11 and 0xFF (and everything in-between) sound the same, it's just a matter of taste. You can change this to 0x1.

class GBDMG(Chip):
    NAME = "GBDMG"  # Game Boy DMG
    WAVETABLE_OUTPUT = True

    CHIP_PERSISTENT_EFFECTS = {"10", "11", "12", "13", "14"}

    @property
    def AUD1SWEEP(self) -> int:
        return self.snd_regs[gbReg.NR10]

    @property
    def AUDTERM(self) -> int:
        return self.snd_regs[gbReg.NR51]

    @property
    def AUDENA(self) -> int:
        return self.snd_regs[gbReg.NR52]

    @property
    def audioOn(self) -> bool:
        # snd_control.on in libvgm
        return bool(self.AUDENA & 0x80)

    def channelPanning(self, channel) -> tuple[int | None, int | None]:
        assert channel < self.CHANNELS
        left = GB_MAX_PANNING if bit(self.AUDTERM, 4 + channel) else 0
        right = GB_MAX_PANNING if bit(self.AUDTERM, channel) else 0
        if not (left or right):
            return None, None  # silence will happen via volume 0
        return left, right

    def getChannelControl(self, channel: int, attribute: int) -> int:
        assert self.BASE_CHANNELS > channel >= 0, "channel out of bounds!"
        return self.snd_regs[channel * 5 + attribute]

    def lengthTimer(self, channel):
        # AUD*LEN
        # "<base> + 1 controls the length timer"
        AUDXLEN = self.getChannelControl(channel, 1)
        if channel == 2:
            return AUDXLEN
        else:
            # everything except the wavetable only has 5 bits
            return AUDXLEN & 0b0011_1111

    def duty(self, channel):
        assert channel < 2, "only the first and second channels have duty!"
        AUDXLEN = self.getChannelControl(channel, 1)
        return (AUDXLEN & 0b1100_0000) >> 6 # only the top two bits

    def volume(self, ch: int) -> int:
        if ch == 2:                      # wave: NR32 bits 5-6 are a SHIFT
            AUD3LEVEL = self.getChannelControl(2,2)
            outputLevelShift = (AUD3LEVEL & 0b0110_0000) >> 5 # We only want bits 5 and 6
            if outputLevelShift == 0b00:
                return 0x0 # "Mute (No sound)"
            else:
                # remaining cases are 01, 10, and 11.

                # 01: "100% volume (use samples read from Wave RAM as-is)"
                # 10: "50% volume (shift samples read from Wave RAM right once)"
                # 11: "25% volume (shift samples read from Wave RAM right twice)"
                # This can be condensed down to just this expression, where 100% volume in Furnace is 0xF:
                return 0xF >> (outputLevelShift - 1)
        else:
            AUDXENV = self.getChannelControl(ch, 2)
            return AUDXENV >> 4  # only the top 4 bits

    def dacOn(self, ch: int) -> bool:
        if ch == 2:
            AUD3ENA = self.getChannelControl(2, 0)
            return bool(AUD3ENA & 0x80)  # only bit 7
        else:
            AUDXENV = self.getChannelControl(ch, 2)
            # "Setting bits 3-7 of this register all to 0
            # (initial volume = 0, envelope = decreasing) turns the DAC off"
            return bool(AUDXENV & 0x1111_1000)

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 4)
        # I don't think there are any actual existent Game Boy soundtracks that are dual chip...
        # but TECHNICALLY there could be a modern chiptune song by some guy that uses dual GB.
        # I'm not gonna go crazy making sure that's implemented right, since that's a crazy
        # niche hypothetical situation where you only have the .vgm for a song like that.

        # full chip state stored here
        self.snd_regs = [0] * 0x30

        # helper variables
        self.pendingNote = [False] * self.CHANNELS
        self.lastNote: list[str | None] = [None] * self.CHANNELS



    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        # 0xB3 aa dd : GameBoy DMG, write value dd to register aa
        # Note: Register 00 equals GameBoy address FF10.
        register = operands[0]
        data = operands[1]  # value

        dual = bool(register & 0x80)
        register &= ~0x80
        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)

        if register is in ()

        if register == gbReg.NR52:
            if not data & 0x80:
                # We're powering off...
                self.snd_regs[0x00:0x17] = [0] * 0x17  # ...most stuff gets cleared but wave RAM survives

            self.snd_regs[gbReg.NR52] = data & 0x80  # only bit 7 of NR52 is writable
            return

        if not self.audioOn:
            return  # libvgm: all other writes are discarded while powered off

        if 0x17 <= register <= 0x1F:
            self.reportUnknownRegister(register, data, ctx)
            return

        self.snd_regs[register] = data

        localChannel, field = divmod(register, 5)
        if localChannel < self.BASE_CHANNELS and field == 4 and data & 0x80:
            # "channel" is not necessarily always valid here, so have to check that we're in-bounds.
            channel = localChannel + self.get_dual_offset(dual) # ultra niche dual case
            self.pendingNote[channel] = True    # we triggered a note!

    def flushRow(self, ctx: ContextManager):
        for ch in range(self.CHANNELS):
            # TODO write note

            # TODO write volume

            # write panning
            left, right = self.channelPanning(ch)
            if left is not None and right is not None:
                # If volume is zero, there's no point in writing any panning effects.
                self.writeEffect(ch, 0x08, (left << 4) | right, ctx)

            # TODO write all other effects: 10xx, 11xx, 12xx, 13xy, 14xx.


    def finishUp(self, ctx: ContextManager):
        pass