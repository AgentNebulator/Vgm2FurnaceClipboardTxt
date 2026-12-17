from __future__ import annotations
import os
from furnacehelper import hzToNoteName, Cell, formatEffect
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager


class Instrument:
    def get_instrument_data(self, ctx: ContextManager) -> bytearray:
        raise NotImplementedError(
            f"{type(self).__name__} has no get_instrument_data yet")


class Chip:
    """Common interface for all the chip handlers."""

    Cell = Cell

    NAME: str  # name of the chip
    INSTRUMENT_OUTPUT: bool = False    # whether the chip makes .fui files
    WRITTEN_INSTRUMENTS: bool = False  # whether the chip has already made .fui files

    # Effects you don't need to place on row one cuz they match Furnace's default
    ROW_ONE_NOT_NEEDED = []

    def __init__(self, clock_speed: int, base_channels: int, dual_chip: bool):
        self.CLOCK_SPEED: int = clock_speed
        self.DUAL: bool = dual_chip  # if it's a dual chip
        self.BASE_CHANNELS: int = base_channels  # channels of a single chip
        self.CHANNELS: int = self.BASE_CHANNELS * (self.DUAL+1)

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        raise NotImplementedError(
            f"{type(self).__name__} has no parse_command yet")

    def get_dual_offset(self, dual: bool) -> int:
        return dual*self.BASE_CHANNELS

    def get_channel_range(self, dual: bool) -> list[int]:
        dualChannels = self.BASE_CHANNELS * dual
        return [c for c in range(dualChannels, self.BASE_CHANNELS+dualChannels)]

    def write(self, channel: int, cell: Cell, data: str, ctx: ContextManager):
        ctx.writeCell((self.NAME, channel), cell, data)

    def writeNoteFromHz(self, channel: int, hz: float, ctx: ContextManager, instrument=-1):
        noteName, detune = hzToNoteName(hz)
        # Writes note plus instrument. Maybe change this logic later...
        self.write(channel, Cell.NOTE, f"{noteName}", ctx)

        if instrument >= 0:
            # Could possibly put the instrument part into a different function, not sure if needed.
            self.write(channel, Cell.INSTRUMENT, f"{instrument:02X}", ctx)
        # TODO: Detune is currently discarded cuz the math isn't correct yet...
        #  it doesn't handle original chip deviation from standard tuning
        # self.write(channel, "effect", f"E5{detune:02X}", ctx)

    def writeNoteOff(self, channel: int, ctx: ContextManager):
        prev_collisions = ctx.collisions[Cell.NOTE]
        self.write(channel, Cell.NOTE, "OFF", ctx)

        # TODO bad janky hack to prevent note off from inflating collision count
        if ctx.collisions[Cell.NOTE] != prev_collisions:
            ctx.collisions[Cell.NOTE] -= 1

    def writeVolume(self, channel: int, volume: int, ctx: ContextManager):
        # TODO: It would be really cool if this and the effect writer could see when another
        #  write would be redundant by seeing which effects persist between notes
        if volume < 0:
            raise SystemExit(f"{self.NAME} ch{channel}: volume {
                             volume:#x} out of range!")
        elif volume == 0:
            self.writeNoteOff(channel, ctx)

        self.write(channel, Cell.VOLUME, f"{volume:02X}", ctx)

    def writeEffect(self, channel: int, effectName: int, effectParameter: int, ctx: ContextManager) -> bool:
        # Places an effect in a slot
        if effectName < 0:
            raise SystemExit(f"{self.NAME} ch{channel}: effect ID {
                             effectName:#x} out of range")
        if effectParameter < 0:
            raise SystemExit(f"{self.NAME} ch{channel}: effect parameter {
                             effectParameter:#x} out of range")


        value = formatEffect(effectName, effectParameter)
        effects = ctx.currentLine.getEffects(channel)
        if ctx.isFirstRow() and value in self.ROW_ONE_NOT_NEEDED:
            slot = ctx.currentLine.effectTypeExistsInRow(channel, value)
            if slot == -1:
                ctx.debug.write(f"Skipping effect {value} on channel {channel} row 1 since it matches default state in Furnace.\n")
                return False
            else:
                ctx.currentLine.removeEffectSlot(channel, slot)
                ctx.debug.write(
                    f"Clearing effect {value} on channel {channel} row 1 since it matches default state in Furnace.\n")
                return False



        self.write(channel, Cell.EFFECT, value, ctx)
        return True

    def place_effect(self, channelRange: list[int], effectName: int, effectParameter: int, ctx: ContextManager) -> bool:
        # Places an effect in any of a range of channels, opting for the least wide one

        value = formatEffect(effectName, effectParameter)

        for ch in channelRange:
            if value in ctx.currentLine.getEffects(ch):
                return True  # already placed somewhere in the range this row

        target = min(channelRange,
                     key=lambda ch: len(ctx.currentLine.getEffects(ch)))
        ctx.debug.write(f"Placing {value} on channel {target} of {channelRange}\n")
        self.writeEffect(target, effectName, effectParameter, ctx)
        return True

    def write_instrument_files(self, instruments: list[Instrument], ctx: ContextManager):
        ctx.debug.write("-=- Instrument Info -=-\n\n")

        for i, inst in enumerate(instruments):
            filepath = f"{
                ctx.instrument_dir}/{ctx.song_name} - {self.NAME}_{i:02}.fui"
            ctx.debug.write(f"Channel: {i}\n")
            data = inst.get_instrument_data(ctx)

            # overwrite previous instruments
            if os.path.exists(filepath):
                os.remove(filepath)

            with open(filepath, 'wb') as ifile:
                ifile.write(data)

        ctx.debug.write("-=- End Instrument Info -=-\n")

        self.WRITTEN_INSTRUMENTS = True
