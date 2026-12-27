from __future__ import annotations
import os
import io
import wave
from furnacehelper import hzToNoteName, Cell, formatEffect, DIV_ENGINE_VERSION, isBlank, FurnaceCell, FurnaceNote, FurnaceInstrument, FurnaceVolume, FurnaceEffect
from furnacefiles import Sample, Instrument, Wavetable
from typing import TYPE_CHECKING, Sequence
from collections.abc import Hashable

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# This clutters up the debug like crazy, disabling it
SHOULD_REPORT_ALL_REGISTER_WRITES_TO_DEBUG = False


def signed8(data: int) -> int:
    # reinterpret an unsigned byte as signed, like an (int8_t) cast in C
    return (data ^ 0x80) - 0x80


def bit(data: int, bitIndex: int) -> int:
    # Helper method based off a similar one from MAME
    return (data >> bitIndex) & 1


DIV_INSTRUMENT_VERSION = 232


def macroBlock(code: int, values: list[int], wordSize: int = 2,
               loop: int = 0xFF, release: int = 0xFF, speed: int = 1) -> bytearray:
    # code, length, loop, release, mode, flags, delay, speed, then length*wordSize of data
    # 8-bit unsigned, 16-bit signed, 32-bit signed
    sizeBits = {1: 0, 2: 2, 4: 3}[wordSize]
    block = bytes([code, len(values), loop, release,
                   0x00,  # mode: 0 normal, 1 ADSR, 2 LFO
                   sizeBits << 6,  # bits 6-7 word size, 1-2 type, 0 open in editor
                   0x00,  # delay
                   speed])
    for v in values:
        block += v.to_bytes(wordSize, "little", signed=(wordSize > 1))
    return bytearray(block)


def macroFeature(*blocks: bytearray) -> tuple[bytes, bytearray]:
    payload = bytearray()
    for block in blocks:
        payload += block
    payload += bytes([0xFF])
    return b"MA", payload


def sampleFeature(sampleIndex: int) -> tuple[bytes, bytearray]:
    payload = bytearray()
    payload += sampleIndex.to_bytes(2, "little")   # initSample
    payload += bytes([0b010])                      # useSample, bit 1
    # waveLen, unused without useWave
    payload += bytes([0])
    return b"SM", payload


class Instrument:
    TYPE: int  # .fui instrument type number
    MAGIC: bytes = b"FINS"  # mainline Furnace compatibility
    VERSION: int = DIV_INSTRUMENT_VERSION

    def features(self, ctx: ContextManager) -> list[tuple[bytes, bytearray]]:
        """Each feature block as (2-char code, payload)."""
        raise NotImplementedError(
            f"{type(self).__name__} has no features yet!")

    def key(self) -> Hashable:
        # Identity for dedupe. equal keys must mean interchangeable instruments.
        # Basically just every attribute
        return tuple(
            (name, tuple(value) if isinstance(value, list) else value)
            for name, value in sorted(self.__dict__.items()))

    def get_instrument_data(self, ctx: ContextManager) -> bytearray:
        # SOURCE: https://github.com/tildearrow/furnace/blob/master/papers/newIns.md
        data = bytearray(self.MAGIC)
        data += self.VERSION.to_bytes(2, "little")
        data += self.TYPE.to_bytes(2, "little")
        for code, payload in self.features(ctx):
            data += code
            data += len(payload).to_bytes(2, "little")
            data += payload
        return data


class Wavetable:
    def __init__(self, samples: list[int], maximum: int, name: str = ""):
        self.samples = list(samples)    # make a copy
        self.maximum = maximum          # chip-specific
        self.name = name

    def get_wavetable_data(self) -> bytearray:
        # get the data to write to a file from the raw samples
        length = len(self.samples)
        body = bytearray()
        body += self.name.encode("utf-8") + b"\x00"
        body += length.to_bytes(4, "little")  # len
        body += (0).to_bytes(4, "little")  # minimum amplitude, is always zero
        body += self.maximum.to_bytes(4, "little")  # maximum amplitude
        for sample in self.samples:
            body += sample.to_bytes(4, "little")  # one 4-byte int each
        data = bytearray()  # the data to write
        data += b"-Furnace waveta-"  # 16-byte magic
        data += DIV_ENGINE_VERSION.to_bytes(2, "little")
        data += (0).to_bytes(2, "little")  # reserved
        data += b"WAVE"
        data += len(body).to_bytes(4, "little")  # block size
        data += body
        return data


class Sample:
    def __init__(self, data: bytes, name: str, rate: int = 26320):
        self.data = data
        self.name = name
        self.rate = rate

    def get_sample_data(self) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wfile:
            wfile.setnchannels(1)
            # 8-bit, which the WAV spec defines as unsigned
            wfile.setsampwidth(1)
            wfile.setframerate(self.rate)
            wfile.writeframes(self.data)
        return buffer.getvalue()


BASE_FURNACE_DEFAULT_EFFECTS: set[str] = {"E580"}
BASE_PERSISTENT_EFFECTS: set[str] = {"08", "E5"}  # Effects for de-dupeing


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

    # redefine these in chip subclasses as needed
    CHIP_FURNACE_DEFAULT_EFFECTS: set[str] = set()
    # redefine these in chip subclasses as needed
    CHIP_PERSISTENT_EFFECTS: set[str] = set()

    # I THINK this is safe? If you get bad detuning turn this off
    SHOULD_APPLY_DETUNE = True

    @property
    def FURNACE_DEFAULT_EFFECTS(self) -> set[str]:
        return BASE_FURNACE_DEFAULT_EFFECTS | self.CHIP_FURNACE_DEFAULT_EFFECTS

    @property
    def PERSISTENT_EFFECTS(self) -> set[str]:
        return BASE_PERSISTENT_EFFECTS | self.CHIP_PERSISTENT_EFFECTS

    @property
    def CHIP_COUNT(self) -> int:
        return 1 + self.DUAL

    def __init__(self, clock_speed: int, dual_chip: bool, base_channels: int = 0):
        self.CLOCK_SPEED: int = clock_speed
        self.DUAL: bool = dual_chip  # if it's a dual chip
        self.BASE_CHANNELS: int = base_channels  # channels of a single chip
        self.CHANNELS: int = self.BASE_CHANNELS * self.CHIP_COUNT
        # chips with variants can override in configureFromHeader()
        self.variantName = self.NAME

        # helper variables for writing panning to furnace without dupes
        # not used for chips without panning obviously
        self.overallVolume = [-1] * self.CHANNELS
        self.effectPanL = [-1] * self.CHANNELS
        self.effectPanR = [-1] * self.CHANNELS

        self.lastVolume: list[int | None] = [None] * self.CHANNELS

        self.reported: list[set[str]] = [set() for _ in range(self.CHANNELS)]

        # instrument file tracking
        self.WRITTEN_INSTRUMENTS: list[bool] = [
            False for _ in range(self.CHANNELS)]

        self.INSTRUMENT_NUMS: list[int] = [-1] * self.CHANNELS
        self.INSTRUMENT_CACHE: dict[Hashable, int] = {}

        self.SAMPLE_CACHE: dict[Hashable, int] = {}
        self.samples: list[Sample] = []

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        # TODO: There's a lot of reused code in the subclass implementations, maybe there could be a shared wrapper
        #  that calls stuff like dualSanityCheck and gets the register and data from operands?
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
            instrumentClass = FurnaceInstrument(f"{instrument:02X}")
            self.write(channel, Cell.INSTRUMENT, instrumentClass, ctx, line)

    def applyDetune(self, channel: int, detune: int | None, ctx: ContextManager):
        if detune is None:
            return
        if self.SHOULD_APPLY_DETUNE:
            self.writeEffect(channel, 0xE5, detune, ctx)
        else:
            ctx.debug.write(f"Warning: discarded {self.variantName} detune E5{
                detune:02X} on channel {channel} because detune isn't implemented "
                f"for this chip!!\n")

    def writeNoteFromHz(self, channel: int, hz: float, ctx: ContextManager, instrument=-1):
        noteName, detune = hzToNoteName(hz)
        # Writes note plus instrument. Maybe change this logic later...
        self.writeNote(channel, noteName, ctx, instrument, hz=hz)
        self.applyDetune(channel, detune, ctx)

    def writeNoteOff(self, channel: int, ctx: ContextManager):
        prev_collisions = ctx.collisions[Cell.NOTE]
        self.write(channel, Cell.NOTE, "OFF", ctx)

        # TODO: bad janky hack to prevent note off from inflating collision count
        if ctx.collisions[Cell.NOTE] != prev_collisions:
            ctx.collisions[Cell.NOTE] -= 1

    def writeVolume(self, channel: int, volume: int, ctx: ContextManager, force: bool = False):
        if not force and volume == self.lastVolume[channel]:
            return
        self.lastVolume[channel] = volume
        if volume < 0:
            raise SystemExit(f"{self.variantName} ch{channel}: volume {
                             volume:#x} out of range!")
        # Commented out because it breaks things:
        # sometimes a VGM will set a note, set volume to 0, and then
        # bring the volume back up, expecting the note to continue

        # elif self.VOLUME_ZERO_IS_NOTE_OFF and volume == 0:
        #     # extra check to ensure off doesn't overwrite an actual note
        #     currentNote = ctx.currentLine[channel].note
        #     if currentNote is None or isBlank(currentNote):
        #         self.writeNoteOff(channel, ctx)

        volumeClass = FurnaceVolume(f"{volume:02X}")
        self.write(channel, Cell.VOLUME, volumeClass, ctx)

    def writeEffect(self, channel: int, effectName: int, effectParameter: int, ctx: ContextManager, wideParameter=False) -> bool:
        # Places an effect in a slot
        if effectName < 0:
            raise SystemExit(f"{self.variantName} ch{channel}: effect ID {
                             effectName:#x} out of range")
        if effectParameter < 0:
            raise SystemExit(f"{self.variantName} ch{channel}: effect parameter {
                             effectParameter:#x} out of range")

        value = formatEffect(effectName, effectParameter,
                             wideParameter=wideParameter)
        effectClass = FurnaceEffect(value)
        self.write(channel, Cell.EFFECT, effectClass, ctx)
        return True

    def place_effect(self, channelRange: Sequence[int], effectName: int, effectParameter: int, ctx: ContextManager, wideParameter=False) -> bool:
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
        ctx.debug.write(f"Placing {value} on channel {
                        target} of {channelRange}\n")
        self.writeEffect(target, effectName, effectParameter, ctx)
        return False  # new value placed

    def write_instrument_file(self, inst: int, instrument: Instrument, ctx: ContextManager):
        ctx.debug.write(f"-=- Instrument {inst} -=-\n\n")

        filepath = f"{
            ctx.instrument_dir}/{ctx.song_name} - {self.variantName}_{inst:02}.fui"
        data = instrument.get_instrument_data(ctx)

        # overwrite previous files
        if os.path.exists(filepath):
            os.remove(filepath)

        with open(filepath, 'wb') as ifile:
            ifile.write(data)

        ctx.debug.write(f"-=- End Instrument {inst} -=-\n")

    def flushRow(self, ctx: ContextManager):
        """Call right before the end of a row."""
        pass

    def finishUp(self, ctx: ContextManager):
        """Call after whole VGM is parsed, for anything that needs wrapping up,
        such as writing instrument or wavetable files."""
        pass

    def write_wavetable_files(self, wavetables: list[Wavetable], ctx: ContextManager):
        ctx.debug.write("-=- Wavetable Info -=-\n")
        for i, inst in enumerate(wavetables):
            filepath = f"{
                ctx.instrument_dir}/{ctx.song_name} - {self.NAME}_{i:02}.fuw"
            ctx.debug.write(f"Wavetable: {i}\n")
            data = inst.get_wavetable_data()

            # overwrite previous files
            if os.path.exists(filepath):
                os.remove(filepath)

            with open(filepath, 'wb') as wfile:
                wfile.write(data)

        ctx.debug.write("-=- End Wavetable Info -=-\n")

    def dualSanityCheck(self, register: int, isDualCommand: bool):
        if isDualCommand and not self.DUAL:
            raise SystemExit(
                f"Malformed!!! {self.variantName} is not a dual chip,"
                f"but writing to register {register:02X}."
            )

    def write_sample_files(self, ctx: ContextManager):
        ctx.debug.write("-=- Sample Info -=-\n")
        for i, sample in enumerate(self.samples):
            filepath = f"{
                ctx.instrument_dir}/{ctx.song_name} - {self.NAME}_{i:02}.wav"
            ctx.debug.write(f"Sample {i}: {sample.name}, {
                            len(sample.data)} bytes\n")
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
        ctx.debug.write(f"unknown {self.variantName} register {
            register:02X} (data written was {data:02X})")

    def configureFromHeader(self, headers: bytes):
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

    def separateFurnaceChipWarning(self, variant: str | None = None,
                                   generalName: str | None = None):
        # This can be removed when we implement the fur writer
        if variant is None:
            variant = self.variantName
        if generalName is None:
            generalName = self.NAME
        print(f"Warning: {variant} is a separate chip from {
              generalName} in Furnace!")
