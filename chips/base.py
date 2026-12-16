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
    CHANNELS: int

    def __init__(self, clockSpeed: int, dualChip: bool):
        self.CLOCK_SPEED: int = clockSpeed
        self.DUAL: bool = dualChip

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        raise NotImplementedError(
            f"{type(self).__name__} has no parse_command yet")

    def write(self, channel: int, cell: Cell, data: str, ctx: ContextManager):
        match cell:
            case Cell.VOLUME:
                assert len(data) == 2
            case Cell.EFFECT:
                assert len(data) == 2 or len(data) == 4
            case _:
                pass

        ctx.writeCell((self.NAME, channel), cell, data)

    def writeNoteFromHz(self, channel: int, hz: float, ctx: ContextManager, instrument = 0):
        noteName, detune = hzToNoteName(hz)
        self.write(channel, Cell.NOTE, f"{noteName}{instrument:02X}", ctx)
        # TODO: Detune is currently discarded cuz the math isn't correct yet...
        #  it doesn't handle original chip deviation from standard tuning
        # self.write(channel, "effect", f"E5{detune:02X}", ctx)

    def writeEffect(self, channel: int, effectName: int, effectParameter: int, ctx: ContextManager):
        self.write(channel, Cell.EFFECT, f"{effectName:02X}{effectParameter:02X}", ctx)

    def writeVolume(self, channel: int, volume: int, ctx: ContextManager):
        self.write(channel, Cell.VOLUME, f"{volume:02X}", ctx)