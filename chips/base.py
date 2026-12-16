from __future__ import annotations
from furnacehelper import hzToNoteName, Cell
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager


class Chip:
    """Common interface for all the chip handlers."""

    Cell = Cell

    NAME: str
    BASE_CHANNELS: int
    CHANNELS: int

    def __init__(self, clockSpeed: int, dualChip: bool):
        self.CLOCK_SPEED: int = clockSpeed
        self.DUAL: bool = dualChip

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        raise NotImplementedError(
            f"{type(self).__name__} has no parse_command yet")

    def get_dual_offset(self, dual: bool) -> int:
        return dual*self.BASE_CHANNELS

    def get_channel_range(self, dual: bool) -> list[int]:
        dualChannels = self.BASE_CHANNELS * dual
        return [c for c in range(dualChannels, self.BASE_CHANNELS+dualChannels)]

    def write(self, channel: int, cell: Cell, data: str, ctx: ContextManager):
        match cell:
            case Cell.VOLUME:
                if len(data) != 2:
                    raise SystemExit(f"{self.NAME} ch{channel}: {cell} length {len(data):#x} is invalid (should be 2!")
            case Cell.EFFECT:
                if len(data) != 2 and len(data) != 4:
                    raise SystemExit(f"{self.NAME} ch{channel}: {cell} length {len(data):#x} is invalid (should be 2 or 4!")
            case _:
                pass

        ctx.writeCell((self.NAME, channel), cell, data)

    def writeNoteFromHz(self, channel: int, hz: float, ctx: ContextManager, instrument = 0):
        noteName, detune = hzToNoteName(hz)
        # Writes note plus instrument. Maybe change this logic later...
        self.write(channel, Cell.NOTE, f"{noteName}", ctx)

        # Could possibly put the instrument part into a different function, not sure if needed.
        self.write(channel, Cell.INSTRUMENT, f"{instrument:02X}", ctx)
        # TODO: Detune is currently discarded cuz the math isn't correct yet...
        #  it doesn't handle original chip deviation from standard tuning
        # self.write(channel, "effect", f"E5{detune:02X}", ctx)

    def writeEffect(self, channel: int, effectName: int, effectParameter: int, ctx: ContextManager):
        if effectName < 0:
            raise SystemExit(f"{self.NAME} ch{channel}: effect ID {effectName:#x} out of range")
        if effectParameter < 0:
            raise SystemExit(f"{self.NAME} ch{channel}: effect parameter {effectParameter:#x} out of range")
        self.write(channel, Cell.EFFECT, f"{effectName:02X}{effectParameter:02X}", ctx)

    def writeVolume(self, channel: int, volume: int, ctx: ContextManager):
        if volume < 0:
            raise SystemExit(f"{self.NAME} ch{channel}: volume {volume:#x} out of range!")
        elif volume == 0:
            # TODO: This inflates the collision count for some reason idk how to make it ignore that
            self.write(channel, Cell.NOTE, "OFF", ctx)
        self.write(channel, Cell.VOLUME, f"{volume:02X}", ctx)


    # Sorry duplication! gonna untangle in a sec
    def place_effect(self, value: str, channelRange: list[int], ctx: ContextManager) -> bool:
        ctx.debug.write(f"Attempting to place effect in one of {
                        channelRange}\n")
        for ch in channelRange:
            if ctx.currentLine[ch][Cell.EFFECT] is None:
                self.write(ch, Cell.EFFECT, value, ctx)
                return True

        # collision unavoidable, put it in the last one
        self.write(channelRange[-1], Cell.EFFECT, value, ctx)
        return False
