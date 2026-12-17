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

    def writeEffect(self, channel: int, effectName: int, effectParameter: int, ctx: ContextManager):
        # Places an effect in a slot
        if effectName < 0:
            raise SystemExit(f"{self.NAME} ch{channel}: effect ID {
                             effectName:#x} out of range")
        if effectParameter < 0:
            raise SystemExit(f"{self.NAME} ch{channel}: effect parameter {
                             effectParameter:#x} out of range")
        self.write(channel, Cell.EFFECT, formatEffect(
            effectName, effectParameter), ctx)

    def place_effect(self, channelRange: list[int], effectName: int, effectParameter: int, ctx: ContextManager) -> bool:
        # Tries to place an effect in a range of channels,
        # opting for one that doesn't overwrite existing effects if possible
        # Relevant for chip-wide effects where it doesn't matter which channel it gets placed in

        # Returns True if it successfully placed the effect without a problem
        # Returns False if it had to overwrite another effect
        ctx.debug.write(f"Attempting to place effect in one of {
            channelRange}\n")
        for ch in channelRange:
            existingEffect = ctx.currentLine[ch][Cell.EFFECT]
            if existingEffect is None:
                self.writeEffect(ch, effectName, effectParameter, ctx)
                return True
            elif existingEffect == formatEffect(effectName, effectParameter):
                # No need to do anything!
                return True
            elif existingEffect[0:2] == formatEffect(effectName, effectParameter)[0:2]:
                # I don't know if this ever happens but if this is happening on the same row anyway
                # it should probably consolidate
                self.writeEffect(ch, effectName, effectParameter, ctx)
                return False

        # collision unavoidable, put it in the last one
        self.writeEffect(channelRange[-1], effectName, effectParameter, ctx)
        return False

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
