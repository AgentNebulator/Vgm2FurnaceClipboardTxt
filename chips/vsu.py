from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager


class VSU(Chip):
    NAME = "VSU"

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 6, dualChip)

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        data = operands[1]

        dual: bool = False

        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)

        # AUDF, one register per channel (0x00, 0x02, 0x04, 0x06)
        match register:
            case _:
                self.reportUnknownRegister(register, data, ctx)
                print(register)