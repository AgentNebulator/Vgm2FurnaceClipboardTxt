from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

DIV_64 = 28       # divisor for 1.78979 MHz clock to 63.9211 kHz
DIV_15 = 114      #divisor for 1.78979 MHz clock to 15.6999 kHz

def pokeyHz(audioFrequency, clock, divider, offset):
    """Base 64 kHz mode. AUDCTL can change the divider (15 kHz) or the offset."""
    return (clock / divider) / (2 * (audioFrequency + offset))

class Pokey(Chip):
    NAME = "Pokey"

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip)
        self.BASE_CHANNELS: int = 4
        self.CHANNELS: int = 4 * (self.DUAL+1)

        # AUDF, indexed by Pokey channel 0-3
        self.freqs: list[int] = [0] * self.CHANNELS
        # AUDC: distortion, volume-only flag, vol
        self.control: list[int] = [0] * self.CHANNELS
        # clock select and channel-joining flags
        self.audctl: int = 0
        self.audctl_dual: int = 0

    @property
    def POLY9(self) -> bool:
        # noise timbre, 9bit vs 17bit
        # /selects POLY9 or POLY17
        return bool(self.audctl & 0x80)

    @property
    def CH1_HICLK(self) -> bool:
        # ch 0 clocks at 1.79
        return bool(self.audctl & 0x40)

    @property
    def CH3_HICLK(self) -> bool:
        # ch 2 clocks at 1.79 MHz
        return bool(self.audctl & 0x20)

    @property
    def CH12_JOINED(self) -> bool:
        # ch 0+1 become one 16-bit counter
        return bool(self.audctl & 0x10)

    @property
    def CH34_JOINED(self) -> bool:
        # ch 2+3 become one 16-bit counter
        return bool(self.audctl & 0x08)

    @property
    def CH1_FILTER(self) -> bool:
        # highpass on ch 0
        return bool(self.audctl & 0x04)

    @property
    def CH2_FILTER(self) -> bool:
        # highpass on ch 1
        return bool(self.audctl & 0x02)

    @property
    def CLK_15KHZ(self) -> bool:
        # base divider will be 114 instead of 28
        return bool(self.audctl & 0x01)

    def clockFor(self, channel) -> tuple[int, int]:
        # Get divider and offset for a channel depending on current AUDCTL
        # source: https://github.com/mamedev/mame/blob/master/src/devices/sound/pokey.cpp

        if (channel == 0 and self.CH1_HICLK) or (channel == 2 and self.CH3_HICLK):
            divider = 1
            offset = 7 if self.isPairedLow(channel) else 4
        else:
            offset = 1

            if self.CLK_15KHZ:
                divider = DIV_15
            else:
                divider = DIV_64

        return divider, offset

    def isPairedLow(self, channel: int) -> bool:
        # Is this channel the low byte of a joined pair?
        return (channel == 0 and self.CH12_JOINED) or (channel == 2 and self.CH34_JOINED)


    def isPairedHigh(self, channel: int) -> bool:
        # Is this channel just the high byte of a joined pair?
        return (channel == 1 and self.CH12_JOINED) or (channel == 3 and self.CH34_JOINED)

    def periodFor(self, channel) -> int:
        # see MAME Pokey.cpp 692–775
        if self.CH12_JOINED and channel == 0:
            return self.freqs[0] + 256 * self.freqs[1]
        elif self.CH34_JOINED and channel == 2:
            return self.freqs[2] + 256 * self.freqs[3]
        else:
            # every unjoined case
            return self.freqs[channel]

    def audcChannel(self, channel: int) -> int:
        # For a joined pair, the AUDC (distortion and volume) lives in the high channel
        # source: MAME pokey.cpp:1209–1221, Furnace pokey.cpp:287–293
        return channel + 1 if self.isPairedLow(channel) else channel

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        data = operands[1]

        dual: bool = bool(register & 0x80)
        register = (register & ~0x80)

        ctx.debug.write(f"Pokey write: reg {register:#02x}, "
                        f"data {data:08b} (dual: {dual})\n")

        if dual and not self.DUAL:
            raise SystemExit(
                f"Malformed!!! Not dual chip, but writing to register {
                    register}."
            )

        # AUDF, one register per channel (0x00, 0x02, 0x04, 0x06)
        if register in (0x00, 0x02, 0x04, 0x06):
            channel = (register >> 1) + self.get_dual_offset(dual)
            self.freqs[channel] = data
            if self.isPairedHigh(channel):
                channel -= 1
            self.emit_note(channel, ctx)
        # AUDC, one register per channel (0x01, 0x03, 0x05, 0x07)
        elif register in (0x01, 0x03, 0x05, 0x07):
            channel = (register >> 1) + self.get_dual_offset(dual)
            self.control[channel] = data
            deFactoAUDC = self.control[self.audcChannel(channel)] # For paired channels
            deFactoVolume = deFactoAUDC & 0x0F
            if self.isPairedHigh(channel):
                channel -= 1
            self.emit_note(channel, ctx)
            waveforms = (
                0b0000,
                0b0010,
                0b0100,
                0b0110,
                0b1000,
                0b1110,  # second bit doesn't matter
                0b1100,
                0b1111   # first three bits don't matter
            )

            wave = data >> 4

            # get matching waveform
            wave_index = list(
                (w & wave) == wave for w in waveforms
            ).index(True)

            self.writeEffect(channel, 0x10, wave_index, ctx)
            self.writeVolume(channel, deFactoVolume, ctx)

        # AUDCTL: clock select, 1.79 MHz channels, 16-bit channel pairs
        elif register == 0x08:
            if dual:
                self.audctl_dual = data
            else:
                self.audctl = data
            for channel in range(len(self.control)): # Unsure if generalizable to dual chip
                self.emit_note(channel, ctx)
            self.writeEffect(0, 0x11, self.audctl, ctx)
            self.place_effect(
                f"11{data:02X}", self.get_channel_range(dual), ctx)
        else:
            ctx.debug.write("Unsupported register write!\n")

    def emit_note(self, channel: int, ctx: ContextManager):
        """Pokey needs BOTH AUDF and AUDC before a pitch means anything, and songs
        write them in either order, so this is called on every write to either."""
        control = self.control[self.audcChannel(channel)]
        if self.isPairedHigh(channel):
            # Merged channel just acting as upper byte for the other.
            return
        if (control & 0b10100000) != 0b10100000:
            ctx.debug.write(f"Pokey noise not currently supported, note was skipped!\n")
            return                          # noise not pitch
        if control & 0b00010000:
            return                          # just volume level (?)

        phz = pokeyHz(self.periodFor(channel), self.CLOCK_SPEED, *self.clockFor(channel))
        if phz > 0:
            self.writeNoteFromHz(channel, phz, ctx)
