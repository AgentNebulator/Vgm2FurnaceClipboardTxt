from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip
from furnacehelper import hzToNoteName

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# Divisors for MHz levels
DIV_64 = 28   # divisor for 1.78979 MHz clock to 63.9211 kHz
DIV_15 = 114  # divisor for 1.78979 MHz clock to 15.6999 kHz

# AUDCx
VOLUME_ONLY = 0x10

# AUDCTL bits, from MAME src/devices/sound/pokey.cpp:143-152
POLY9 = 0x80        # noise timbre, 9-bit vs 17-bit
CH1_HICLK = 0x40    # ch 0 clocks at 1.79 MHz
CH3_HICLK = 0x20    # ch 2 clocks at 1.79 MHz
CH12_JOINED = 0x10  # ch 0+1 become one 16-bit counter
CH34_JOINED = 0x08  # ch 2+3 become one 16-bit counter
CH1_FILTER = 0x04   # highpass on ch 0
CH2_FILTER = 0x02   # highpass on ch 1
CLK_15KHZ = 0x01    # base divider 114 instead of 28

# Pitch calculation
def pokeyHz(audioFrequency, clock, divider, offset):
    """Base 64 kHz mode. AUDCTL can change the divider (15 kHz) or the offset."""
    return (clock / divider) / (audioFrequency + offset)


class Pokey(Chip):
    NAME = "Pokey"
    FURNACE_CHIP_ID = 0x94

    CHIP_FURNACE_DEFAULT_EFFECTS = {
        "1005",  # square
        "1100",  # no high clock, no joining, 64 kHz
    }

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 4)

        # AUDF, indexed by Pokey channel 0-3
        self.freqs: list[int] = [0] * self.CHANNELS     # per-channel
        # AUDC: wave, volume-only flag, vol
        self.control: list[int] = [0] * self.CHANNELS   # per-channel
        # clock select and channel-joining flags
        self.audctl: list[int] = [0] * self.CHIP_COUNT  # per-chip

        # per-channel helper variables
        self.pendingNote: list[bool] = [False] * self.CHANNELS  # did we edit a register that affects this note?
        self.lastNote: list[str | None] = [None] * self.CHANNELS

    def clockFor(self, channel) -> tuple[int, int]:
        # Get divider and offset for a channel depending on current AUDCTL
        # source: https://github.com/mamedev/mame/blob/master/src/devices/sound/pokey.cpp

        localchannel = channel % self.BASE_CHANNELS
        dual = channel >= self.BASE_CHANNELS
        localaudctl = self.audctl[dual]

        if (localchannel == 0 and localaudctl & CH1_HICLK) or (localchannel == 2 and localaudctl & CH3_HICLK):
            divider = 1
            offset = 7 if self.isPairedLow(channel) else 4
        else:
            offset = 1

            if localaudctl & CLK_15KHZ:
                divider = DIV_15
            else:
                divider = DIV_64

        return divider, offset

    def isPairedLow(self, channel: int) -> bool:
        # Is this channel the low byte of a joined pair?
        local = channel % self.BASE_CHANNELS
        dual = channel >= self.BASE_CHANNELS
        audctl = self.audctl[dual]
        return ((local == 0 and bool(audctl & CH12_JOINED))
                or (local == 2 and bool(audctl & CH34_JOINED)))

    def isPairedHigh(self, channel: int) -> bool:
        # Is this channel just the high byte of a joined pair?
        local = channel % self.BASE_CHANNELS
        dual = channel >= self.BASE_CHANNELS
        audctl = self.audctl[dual]
        return ((local == 1 and bool(audctl & CH12_JOINED))
                or (local == 3 and bool(audctl & CH34_JOINED)))

    def periodFor(self, channel) -> int:
        # see MAME Pokey.cpp 692–775
        if self.isPairedLow(channel):
            return self.freqs[channel] + 256 * self.freqs[channel+1]
        assert (channel >= 0)
        return self.freqs[channel]

    def audcChannel(self, channel: int) -> int:
        # For a joined pair, the AUDC (wave and volume) lives in the high channel
        # source: MAME pokey.cpp:1209–1221, Furnace pokey.cpp:287–293
        return channel + 1 if self.isPairedLow(channel) else channel

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        data = operands[1]

        dual: bool = bool(register & 0x80)
        register = (register & ~0x80)

        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)

        # AUDF, one register per channel (0x00, 0x02, 0x04, 0x06)
        if register in (0x00, 0x02, 0x04, 0x06):
            channel = (register >> 1) + self.get_dual_offset(dual)
            self.freqs[channel] = data
            if self.isPairedHigh(channel):
                # We want to notify the low-paired channel instead
                channel -= 1
            self.pendingNote[channel] = True
        # AUDC, one register per channel (0x01, 0x03, 0x05, 0x07)
        elif register in (0x01, 0x03, 0x05, 0x07):
            channel = (register >> 1) + self.get_dual_offset(dual)
            self.control[channel] = data
            deFactoAUDC = self.control[  # For paired channels
                self.audcChannel(channel)
            ]
            deFactoVolume = deFactoAUDC & 0x0F
            if self.isPairedHigh(channel):
                channel -= 1
            self.pendingNote[channel] = True

            # AUDC bits 5-7 are the wave field, and Furnace's wave index
            # is that value directly (waveMap[8]={0,1,2,3,4,5,6,6} in
            # Furnace src/engine/platform/pokey.cpp:60, applied at :287)

            # 0b1110_0000

            wave = (deFactoAUDC >> 5) & 0b111
            print(f"{deFactoAUDC:0b}")
            self.writeVolume(channel, deFactoVolume, ctx)
            self.writeEffect(channel, 0x10, wave, ctx)

        # AUDCTL: clock select, 1.79 MHz channels, 16-bit channel pairs
        elif register == 0x08:
            self.audctl[dual] = data

            for channel in self.get_channel_range(dual):
                self.pendingNote[channel] = True
            self.place_effect(self.get_channel_range(dual), 0x11, data, ctx)
        else:
            self.reportUnknownRegister(register, data, ctx)

    def flushRow(self, ctx: ContextManager):
        for channel in range(self.CHANNELS):
            if not self.pendingNote[channel]:
                continue
            self.pendingNote[channel] = False

            if self.isPairedHigh(channel):
                # Merged channel just acting as upper byte for another.
                continue

            control = self.control[self.audcChannel(channel)]
            if control & VOLUME_ONLY:
                continue  # Volume only, not pitch (we already wrote volume dw)

            phz = pokeyHz(self.periodFor(channel),
                          self.CLOCK_SPEED,
                          *self.clockFor(channel))

            if phz > 0:
                noteName, detune = hzToNoteName(phz)
                self.applyDetune(channel, detune, ctx)
                if noteName != self.lastNote[channel]:
                    self.lastNote[channel] = noteName
                    self.writeNote(channel, noteName, ctx, -1, hz=phz)
                    #self.writeNoteFromHz(channel, phz, ctx)
