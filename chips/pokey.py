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
        self.freqs: list[int] = [0] * self.CHANNELS
        # AUDC: distortion, volume-only flag, vol
        self.control: list[int] = [0] * self.CHANNELS
        # clock select and channel-joining flags
        self.audctl: int = 0
        self.audctl_dual: int = 0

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
            self.emit_note(channel, ctx)
        # AUDC, one register per channel (0x01, 0x03, 0x05, 0x07)
        elif register in (0x01, 0x03, 0x05, 0x07):
            channel = (register >> 1) + self.get_dual_offset(dual)
            self.control[channel] = data
            self.emit_note(channel, ctx)

            # waveform code, commented out because i couldn't tell if it worked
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

            self.write(channel, Cell.EFFECT, f"10{wave_index:02}", ctx)

            volume = data & 0x0F
            volume_text = f"{volume:02X}"
            self.write(channel, Cell.VOLUME, volume_text, ctx)

        # AUDCTL: clock select, 1.79 MHz channels, 16-bit channel pairs
        elif register == 0x08:
            if dual:
                self.audctl_dual = data
            else:
                self.audctl = data
            self.place_effect(
                f"11{data:02X}", self.get_channel_range(dual), ctx)
        else:
            ctx.debug.write("Unsupported register write!\n")

    def emit_note(self, channel: int, ctx: ContextManager):
        """Pokey needs BOTH AUDF and AUDC before a pitch means anything, and songs
        write them in either order, so this is called on every write to either."""
        control = self.control[channel]

        if control & 0b00010000:
            return                          # just volume level (?)

        # if (control & 0b10100000) != 0b10100000:
        #     ctx.debug.write(
        #         "Pokey noise not currently supported, skipped note!\n")
        #     return                          # noise not pitch

        hz = pokeyHz(self.freqs[channel], self.CLOCK_SPEED)
        if hz > 0:
            noteName, detune = hzToNoteName(hz)
            self.write(channel, Cell.NOTE, noteName, ctx)
            # if noteName != "...":
            #     self.write(channel, Cell.INSTRUMENT, "00", ctx)
            # self.write(channel, Cell.EFFECT, f"E5{detune:02X}", ctx)
