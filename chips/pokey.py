from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip
from furnacehelper import hzToNoteName, Cell

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager


def pokeyHz(audioFrequency, clock, divider=28, offset=1):
    """Base 64 kHz mode. AUDCTL can change the divider (15 kHz) or the offset."""
    return (clock / divider) / (2 * (audioFrequency + offset))


class Pokey(Chip):
    NAME = "Pokey"

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip)
        self.BASE_CHANNELS: int = 4
        self.CHANNELS: int = 4 * (self.DUAL+1)

        # AUDF, indexed by Pokey channel 0-3
        self.freqs: list[int] = [0, 0, 0, 0]
        # AUDC: distortion, volume-only flag, vol
        self.control: list[int] = [0, 0, 0, 0]
        # clock select and channel-joining flags
        self.audctl: int = 0

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        data = operands[1]

        dual: bool = bool(register & 0x80)

        ctx.debug.write(f"Pokey write: reg {register:#02x}, "
                        f"data {data:08b}\n")

        # AUDF, one register per channel (0x00, 0x02, 0x04, 0x06)
        if register in (0x00, 0x02, 0x04, 0x06):
            channel = register >> 1
            self.freqs[channel] = data
            self.emit_note(channel, ctx)
        # AUDC, one register per channel (0x01, 0x03, 0x05, 0x07)
        elif register in (0x01, 0x03, 0x05, 0x07):
            channel = register >> 1
            self.control[channel] = data
            self.emit_note(channel, ctx)
            self.write(channel, Cell.VOLUME,
                       (hex(0x100 + (data & 0x0F))[-2:]).upper(), ctx)

        # AUDCTL: clock select, 1.79 MHz channels, 16-bit channel pairs
        elif register == 0x08:
            self.audctl = data
            self.place_effect(
                f"11{data:02x}", self.get_channel_range(dual), ctx)

    def emit_note(self, channel: int, ctx: ContextManager):
        """Pokey needs BOTH AUDF and AUDC before a pitch means anything, and songs
        write them in either order, so this is called on every write to either."""
        control = self.control[channel]
        if (control & 0b10100000) != 0b10100000:
            ctx.debug.write(
                "Pokey noise not currently supported, skipped note!\n")
            return                          # noise not pitch
        if control & 0b00010000:
            return                          # just volume level (?)
        phz = pokeyHz(self.freqs[channel], self.CLOCK_SPEED)
        if phz > 0:
            noteName, detune = hzToNoteName(phz)
            self.write(channel, Cell.NOTE, noteName, ctx)
            if noteName != "...":
                self.write(channel, Cell.INSTRUMENT, "00", ctx)
            # self.write(channel, "effect", f"E5{detune:02X}", ctx)
