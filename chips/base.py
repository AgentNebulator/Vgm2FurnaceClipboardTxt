from __future__ import annotations
import os
from furnacehelper import (hzToNoteName, Cell, formatEffect,
                           FurnaceCell, FurnaceNote, FurnaceInstrument, FurnaceVolume, FurnaceEffect, FurnaceRawNote)
from furnacefiles import Sample, Instrument, Wavetable
from typing import TYPE_CHECKING, Sequence
from collections.abc import Hashable

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# Enable this if you are doing debugging, just revert it before you commit
SHOULD_REPORT_ALL_REGISTER_WRITES_TO_DEBUG = False


class Flag:
    def __init__(self, value: str, legacyFallbackMessage: str):
        self.value: str = value
        self.legacyFallbackMessage: str = legacyFallbackMessage
        # we print legacyFallbackMessage in legacy mode


def signed8(data: int) -> int:
    # reinterpret an unsigned byte as signed, like an (int8_t) cast in C
    return (data ^ 0x80) - 0x80


def bit(data: int, bitIndex: int) -> int:
    # Helper method based off a similar one from MAME
    return (data >> bitIndex) & 1


# BASE_FURNACE_DEFAULT_EFFECTS: Furnace's initial state is equal to these, so we don't need to write them on row 1
BASE_FURNACE_DEFAULT_EFFECTS: set[str] = {"E580"}

# BASE_NON_PERSISTENT_EFFECTS: The vast majority of effects are continuous (see Furnace effects.md) but there
# are a couple that aren't. We don't emit many of these anyway currently, but it's worth setting up.
BASE_NON_PERSISTENT_EFFECTS: set[str] = {
    "F1", "F2", "F8", "F9",  # single-tick pitch up/down, volume up/down
    "DC",                    # delayed mute
    "E6", "E8", "E9",        # quick legato (compat / up / down)
    "EC", "ED",              # note cut, note delay
    "0B", "0D",              # jump to order, pattern break
    "0C",                    # retrigger
    "09",                    # set sample offset (re-applied per note)
    "03",                    # portamento: technically continuous... but self-cancels on arrival
}

PCM_REFERENCE_NOTE = "C-4"  # Verified against Furnace VGM export

class Chip:
    """Common interface for all the chip handlers."""

    Cell = Cell

    NAME: str  # name of the chip
    INSTRUMENT_OUTPUT: bool = False    # whether the chip makes .fui files
    WAVETABLE_OUTPUT: bool = False     # whether the chip makes .fuw files
    SAMPLE_OUTPUT: bool = False    # whether the chip makes .wav files

    VOLUME_ZERO_IS_NOTE_OFF: bool = True  # most but not all chips

    # get this from https://github.com/tildearrow/furnace/blob/master/papers/format.md
    # used in writing furnace project files
    # stored in the class instead of a table because some chips have multiple
    # and might want to change theirs at runtime
    FURNACE_CHIP_ID: int

    # chip-specific, redefine these in chip subclasses as needed
    CHIP_FURNACE_DEFAULT_EFFECTS: set[str] = set()
    # chip-specific, redefine these in chip subclasses as needed
    CHIP_NON_PERSISTENT_EFFECTS: set[str] = set()

    # I THINK this is safe? If you get bad detuning turn this off
    SHOULD_APPLY_DETUNE = True

    @property
    def FURNACE_DEFAULT_EFFECTS(self) -> set[str]:
        return BASE_FURNACE_DEFAULT_EFFECTS | self.CHIP_FURNACE_DEFAULT_EFFECTS

    @property
    def NON_PERSISTENT_EFFECTS(self) -> set[str]:
        return BASE_NON_PERSISTENT_EFFECTS | self.CHIP_NON_PERSISTENT_EFFECTS

    @property
    def CHIP_COUNT(self) -> int:
        return 1 + self.DUAL

    def __init__(self, clock_speed: int, dual_chip: bool, base_channels: int = 0):
        self.CLOCK_SPEED: int = clock_speed
        self.DUAL: bool = dual_chip  # if it's a dual chip
        self.BASE_CHANNELS: int = base_channels  # channels of a single chip
        self.CHANNELS: int = self.BASE_CHANNELS * self.CHIP_COUNT   # total channels
        # chips with variants can override in configureFromHeader()
        self.variantName = self.NAME

        # flags that need to be written into a .fur (like custom clock)
        self.flags: dict[str, Flag] = {}
        # This assumes that the flags are the same for both halves of the dual chip which is hopefully true

        # last-written volume, for de-dupeing
        self.lastVolume: list[int | None] = [None] * self.CHANNELS
        self.reported: list[set[str]] = [set() for _ in range(
            self.CHANNELS)]   # whether a warning has been reported

        # instrument file tracking
        self.WRITTEN_INSTRUMENTS: list[bool] = [
            False for _ in range(self.CHANNELS)]

        self.INSTRUMENT_NUMS: list[int] = [-1] * self.CHANNELS
        self.INSTRUMENT_CACHE: dict[Hashable, int] = {}

        self.SAMPLE_CACHE: dict[Hashable, int] = {}
        self.samples: list[Sample] = []

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        raise NotImplementedError(
            f"{type(self).__name__} has no parse_command yet")

    def get_dual_offset(self, dual: bool) -> int:
        return dual*self.BASE_CHANNELS

    def get_channel_range(self, dual: bool) -> list[int]:
        dualChannels = self.BASE_CHANNELS * dual
        return [c for c in range(dualChannels, self.BASE_CHANNELS+dualChannels)]

    def write(self, channel: int, cell: Cell, cellValue: FurnaceCell, ctx: ContextManager, line=None):
        ctx.writeCell((self.NAME, channel), cell, cellValue, line)

    def writeNote(
            self, channel: int, noteName: str, ctx: ContextManager,
            instrument=-1, hz: float | None = None, line=None
    ):
        noteClass = FurnaceNote(noteName, hz=hz)
        # Writes a note manually
        self.write(channel, Cell.NOTE, noteClass, ctx, line)
        if instrument >= 0:
            # Could possibly put the instrument part into a different function, not sure if needed.
            self.write(channel, Cell.INSTRUMENT, FurnaceInstrument(instrument), ctx, line)

    def writeRawNote(self, channel: int, rawValue, ctx, instrument=-1, line=None):
        """For writing raw frequency notes."""
        self.write(channel, Cell.NOTE, FurnaceRawNote(rawValue), ctx, line)
        if instrument >= 0:
            self.write(channel, Cell.INSTRUMENT,
                       FurnaceInstrument(instrument), ctx, line)

    def applyDetune(self, channel: int, detune: int | None, ctx: ContextManager):
        if detune is None:
            return
        if self.SHOULD_APPLY_DETUNE:
            self.writeEffect(channel, 0xE5, detune, ctx)
        else:
            ctx.debug.write(f"Warning: discarded {self.variantName} detune "
                f"E5{detune:02X} on channel {channel} because detune "
                f"isn't implemented yet for this chip!!\n")

    def writeNoteFromHz(self, channel: int, hz: float, ctx: ContextManager, instrument=-1):
        noteName, detune = hzToNoteName(hz)
        # Writes note plus instrument. Maybe change this logic later...
        self.writeNote(channel, noteName, ctx, instrument, hz=hz)
        self.applyDetune(channel, detune, ctx)

    def writeNoteOff(self, channel: int, ctx: ContextManager):
        prev_collisions = ctx.collisions[Cell.NOTE]
        noteClass = FurnaceNote("OFF")
        self.write(channel, Cell.NOTE, noteClass, ctx)

        # TODO: bad janky hack to prevent note off from inflating collision count
        if ctx.collisions[Cell.NOTE] != prev_collisions:
            ctx.collisions[Cell.NOTE] -= 1

    def writeVolume(self, channel: int, volume: int, ctx: ContextManager, force: bool = False):
        if not force and volume == self.lastVolume[channel]:
            return
        self.lastVolume[channel] = volume
        if volume < 0:
            raise SystemExit(f"{self.variantName} ch{channel}: volume"
                             f"{volume:#x} out of range!")
        # Commented out because it breaks things:
        # sometimes a VGM will set a note, set volume to 0, and then
        # bring the volume back up, expecting the note to continue

        # elif self.VOLUME_ZERO_IS_NOTE_OFF and volume == 0:
        #     # extra check to ensure off doesn't overwrite an actual note
        #     currentNote = ctx.currentLine[channel].note
        #     if currentNote is None or isBlank(currentNote):
        #         self.writeNoteOff(channel, ctx)

        volumeClass = FurnaceVolume(volume)
        self.write(channel, Cell.VOLUME, volumeClass, ctx)

    def writeEffect(self, channel: int, effectName: int, effectParameter: int,
                    ctx: ContextManager, wideParameter=False) -> bool:
        # Places an effect in a slot
        if effectName < 0:
            raise SystemExit(f"{self.variantName} ch{channel}: effect ID "
                             f"{effectName:#x} out of range")
        if effectParameter < 0:
            raise SystemExit(f"{self.variantName} ch{channel}: effect parameter "
                             f"{effectParameter:#x} out of range")

        value = formatEffect(effectName, effectParameter,
                             wideParameter=wideParameter)
        effectClass = FurnaceEffect(value)
        self.write(channel, Cell.EFFECT, effectClass, ctx)
        return True

    def place_effect(self, channelRange: Sequence[int], effectName: int, effectParameter: int,
                     ctx: ContextManager, wideParameter=False) -> bool:
        # Places an effect in any of a range of channels, opting for the least wide one
        value = formatEffect(effectName, effectParameter,
                             wideParameter=wideParameter)

        for ch in channelRange:
            for existingEffect in ctx.currentLine.getEffectStrings(ch):
                if existingEffect[:2] == value[:2]:
                    # equivalent effect placed somewhere in the range this row
                    # so can just update it in-place
                    self.writeEffect(ch, effectName, effectParameter, ctx)
                    return True  # just wrote over an existing effect so no new space taken

        target = min(channelRange,
                     key=lambda c: len(ctx.currentLine.getEffectStrings(c)))
        ctx.debug.write(f"Placing {value} on channel "
                        f"{target} of {channelRange}\n")
        self.writeEffect(target, effectName, effectParameter, ctx)
        return False  # new value placed

    def write_instrument_file(self, inst: int, instrument: Instrument, ctx: ContextManager):
        ctx.debug.write(f"-=- Instrument {inst} -=-\n\n")

        # asset file writing behavior
        if ctx.legacy:
            filepath = f"{ctx.assetDir}/{ctx.song_name} - {self.variantName}_{inst:02}.fui"
            fileData = instrument.get_instrument_data(ctx, file=True)

            # overwrite previous files
            if os.path.exists(filepath):
                os.remove(filepath)

            with open(filepath, 'wb') as ifile:
                ifile.write(fileData)

        furData = instrument.get_instrument_data(ctx, file=False)
        ctx.instruments.append(furData)

        ctx.debug.write(f"-=- End Instrument {inst} -=-\n")

    def flushRow(self, ctx: ContextManager):
        """Called right before the end of a row."""
        pass

    def finishUp(self, ctx: ContextManager):
        """Call after whole VGM is parsed, for anything that needs wrapping up,
        such as writing instrument, wavetable, or sample files."""
        pass

    def write_wavetable_files(self, wavetables: list[Wavetable], ctx: ContextManager):
        ctx.debug.write("-=- Wavetable Info -=-\n")
        for i, wavetable in enumerate(wavetables):
            # asset file writing behavior
            if ctx.legacy:
                filepath = f"{ctx.assetDir}/{ctx.song_name} - {self.NAME}_{i:02}.fuw"
                ctx.debug.write(f"Wavetable: {i}\n")
                fileData = wavetable.get_wavetable_data(file=True)

                # overwrite previous files
                if os.path.exists(filepath):
                    os.remove(filepath)

                with open(filepath, 'wb') as wfile:
                    wfile.write(fileData)

            furData = wavetable.get_wavetable_data(file=False)
            ctx.wavetables.append(furData)

        ctx.debug.write("-=- End Wavetable Info -=-\n")

    def dualSanityCheck(self, register: int, isDualCommand: bool):
        if isDualCommand and not self.DUAL:
            raise SystemExit(
                f"Malformed!!! {self.variantName} is not a dual chip,"
                f"but writing to register {register:02X}."
            )

    def write_sample_files(self, ctx: ContextManager):
        if not self.samples:
            return
        os.makedirs(ctx.assetDir, exist_ok=True)
        print(
            f"{self.variantName}: {len(self.samples)} sample(s) written to "
            f"{ctx.assetDir} as .wav. These are NOT included in the .fur - "
            "import them manually. They might sound wrong too: loop points "
            "aren't written yet, so Furnace treats each one as a one-shot by default."
        )
        ctx.debug.write("-=- Sample Info -=-\n")
        for i, sample in enumerate(self.samples):
            # don't care about legacy behavior here until samples are properly imported
            filepath = f"{ctx.assetDir}/{ctx.song_name} - {self.NAME}_{i:02}.wav"
            ctx.debug.write(f"Sample {i}: {sample.name}, {len(sample.data)} bytes\n")

            if os.path.exists(filepath):
                os.remove(filepath)

            with open(filepath, "wb") as wfile:
                wfile.write(sample.get_sample_data())

        ctx.debug.write("-=- End Sample Info -=-\n")

    def debugPrintCommand(self, register: int, data: int, dual: bool, ctx: ContextManager):
        if SHOULD_REPORT_ALL_REGISTER_WRITES_TO_DEBUG:
            ctx.debug.write(f"{self.variantName} write: reg {register:#02x}, "
                            f"data {data:08b} (dual: {dual})\n")

    def reportUnknownRegister(self, register: int, data: int, ctx: ContextManager):
        ctx.debug.write(f"unknown {self.variantName} register "
                        f"{register:02X} (data written was {data:02X})")

    def configureFromHeader(self, headers: bytes, ctx: ContextManager):
        # Chips needing header fields beyond the clock can override this.
        pass

    def reportOnce(self, ch: int, key: str, message: str, ctx: ContextManager):
        if key not in self.reported[ch]:
            self.reported[ch].add(key)
            ctx.debug.write(message)

    def currentInstrument(self, channel: int, instrument: Instrument,
                          ctx: ContextManager) -> int:
        # This channel's instrument number. Write a new file if its params changed
        # and no identical instrument exists yet.
        if not self.WRITTEN_INSTRUMENTS[channel]:
            key = instrument.key()
            inst = self.INSTRUMENT_CACHE.get(key)
            if inst is None:
                inst = len(self.INSTRUMENT_CACHE)
                if inst > 0xFF:
                    raise SystemExit(
                        f"{self.variantName} needs more than 256 distinct instruments, "
                        f"which Furnace's instrument column can't address!")
                self.INSTRUMENT_CACHE[key] = inst
                self.write_instrument_file(inst, instrument, ctx)
            self.INSTRUMENT_NUMS[channel] = inst
            self.WRITTEN_INSTRUMENTS[channel] = True
        return self.INSTRUMENT_NUMS[channel]

    def currentSample(self, key: Hashable, data: bytes, name: str,
                      rate: int = 26320) -> int:
        number = self.SAMPLE_CACHE.get(key)
        if number is None:
            number = len(self.samples)
            self.SAMPLE_CACHE[key] = number
            self.samples.append(Sample(data, name, rate))
        return number

    def parse_data_block(self, blockType: int, payload: bytes, ctx: ContextManager):
        """Called for every VGM data block. Chips that use data blocks can override this."""
        pass

    def separateFurnaceChipWarning(self, ctx: ContextManager, variant: str | None = None,
                                   generalName: str | None = None):
        if variant is None:
            variant = self.variantName
        if generalName is None:
            generalName = self.NAME
        if ctx.legacy:
            print(f"Warning: {variant} is a separate chip from "
                  f"{generalName} in Furnace!")

    def addFlag(self, key: str, value: str, legacyFallbackMessage: str = ""):
        if legacyFallbackMessage == "":
            legacyFallbackMessage = f"Set {key} to {value} in the Chip Manager."
        self.flags[key] = Flag(value, legacyFallbackMessage)

    def setChipType(self, chipType: int, name: str = ""):
        if name == "":
            name = f"option #{chipType}"
        else:
            self.variantName = name
        self.addFlag("chipType", str(chipType),
     f"Set chip type to {name} (option #{chipType}) in the Chip Manager if the option exists "
     f"(if it doesn't exist, don't worry about it because it's probably not audibly different anyway).")
