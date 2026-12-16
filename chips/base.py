from __future__ import annotations
from furnacehelper import Cell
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
        ctx.writeCell((self.NAME, channel), cell, data)

    def place_effect(self, value: str, ctx: ContextManager, channelRange: list[int] | None = None) -> bool:
        # assume all are valid if not provided
        if channelRange is None:
            channelRange = [i for i in range(self.CHANNELS)]

        for ch in channelRange:
            if ctx.currentLine[ch][Cell.EFFECT] is None:
                self.write(ch, Cell.EFFECT, value, ctx)
                return True

        # collision unavoidable, put it in the last one
        self.write(channelRange[-1], Cell.EFFECT, value, ctx)
        return False
