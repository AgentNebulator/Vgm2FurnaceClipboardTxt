import os
from typing import TextIO

from chips import CHIP_CLASSES
from chips.base import Chip
from vgmtables import VGM_TO_FURNACE, CHIP_CLOCKS
from furnacehelper import CLIPBOARD_STRING, patternHeader, FurnaceLine, Cell, FurnaceCell, isBlank, PATTERN_SIZE, \
    FurnaceEffect

try:
    import gzip
except ImportError:
    gzip = None


class ContextManager:
    def __init__(
        self,
        inputPath: str, outputPath: str, debugOn: bool, isPal: bool, isLegacy: bool
    ):

        # the chips will handle this
        self.assetDir: str = outputPath + "_assets"
        debugPath: str = (outputPath + "_debug.txt") if debugOn else ""
        clipboardPath: str = outputPath + ".txt"
        self.furFilePath: str = outputPath + ".fur"

        if not os.path.isfile(inputPath):
            raise SystemExit(f"ERROR: input file not found: {inputPath}")

        for label, outputPath in (
                ("asset directory", self.assetDir),
                ("fur file", self.furFilePath),
                ("debug log", debugPath),
                ("clipboard text", clipboardPath),
        ):
            if outputPath and os.path.exists(outputPath) and os.path.samefile(outputPath, inputPath):
                raise SystemExit(
                    f"ERROR: the {label} path ({outputPath}) is the input file"
                    f" and would overwrite it!"
                )

        self.song_name = os.path.splitext(os.path.split(inputPath)[1])[0]

        with open(inputPath, "rb") as probe:
            INPUT_HAS_VGZ_EXTENSION = inputPath.endswith(".vgz")
            INPUT_IS_ZIPPED = probe.read(
                2) == b"\x1f\x8b"   # gzip magic, RFC 1952
            if INPUT_IS_ZIPPED and not INPUT_HAS_VGZ_EXTENSION:  # yes this actually happened once while testing
                print("Warning: This is a gzipped VGM file, but it does not have the proper VGM extension! "
                      "This program will account for that, but if your file doesn't get properly parsed by "
                      "other programs, that's probably why. You should rename your file to have the extension "
                      ".vgz")
            elif INPUT_HAS_VGZ_EXTENSION and not INPUT_IS_ZIPPED:
                print("Warning: This file has the extension .vgz, but it is not a gzipped VGM! "
                      "This program will account for that, but if your file doesn't get properly parsed by "
                      "other programs, that's probably why. You should rename your file to have the extension "
                      ".vgm")

        self.inputIsCompressed = (gzip is not None) and INPUT_IS_ZIPPED

        # this ensures gzip is present
        if gzip is None and INPUT_IS_ZIPPED:
            raise SystemExit(
                "Your Python environment does not have gzip. "
                "Decompress the .vgz file to .vgm first and try again."
            )

        if self.inputIsCompressed:
            assert gzip is not None
            self.input = gzip.open(inputPath)
        else:
            self.input = open(inputPath, "rb")

        # void clipboard output if not legacy mode
        # (there shouldn't be writes to it anyway)
        self.clipboardOutput: TextIO = open(
            clipboardPath, "w") if isLegacy else open(os.devnull, "w")

        self.debug: TextIO = open(
            debugPath, "w") if debugPath else open(os.devnull, "w")


        # other output configuration
        self.pal: bool = isPal
        self.legacy: bool = isLegacy

        self.headers = self.input.read(256)

        startingBytes = bytes(self.headers[0:4])
        if startingBytes != b"Vgm ":
            raise SystemExit(
                f"{inputPath} is not a valid VGM file "
                f"(it does not start with the magic bytes \"Vgm \")."
            )

        # the header size is dependent on the version of the VGM
        rawDataOffset = int.from_bytes(self.headers[0x34:0x38], "little")

        # i don't know why this is the case,
        # but it's in the documentation,
        # and it's true in a vgm file i found
        if rawDataOffset == 0xC:
            self.headerSize = 0x40
        elif rawDataOffset:
            self.headerSize = 0x34 + rawDataOffset
        else:
            self.headerSize = 0x40

        extraOffset = int.from_bytes(self.headers[0xBC:0xC0], "little")
        # how far it's safe to read clock fields
        headerEnd = min(
            self.headerSize, 0xBC + extraOffset if extraOffset else self.headerSize
        )

        # Scan to see what chips are in the VGM file.
        rawClocks: dict[str, int] = {}

        for chipOffset, chipName in CHIP_CLOCKS.items():
            if chipOffset + 4 > headerEnd:
                continue
            rawClock = int.from_bytes(
                self.headers[chipOffset:chipOffset+4], "little")

            if 1_000_000 <= (rawClock & 0x3FFFFFFF) <= 100_000_000:
                if chipName == "PSG" and rawClock & 0x80000000:
                    # Split off T6 into its own chip
                    chipName = "T6W28"
                    rawClock &= ~0x40000000  # the "dual" is two halves of one chip
                rawClocks[chipName] = rawClock

        self.chips = self.loadChips(rawClocks, self.headers)
        self.channelColumn, self.totalChannels = generateChannels(rawClocks)

        for chip in self.chips.values():
            if chip.DUAL and self.legacy:
                print(
                    f"Note: {chip.variantName} is a dual-chip! "
                    f"Make sure to account for this in Furnace "
                    f"(eg: by creating multiple instances of the chip)."
                )
            kindsOfFileOutput = [name for flag, name in (
                (chip.INSTRUMENT_OUTPUT, "instruments"),
                (chip.WAVETABLE_OUTPUT, "wavetables"),
                (chip.SAMPLE_OUTPUT, "samples")) if flag]
            if kindsOfFileOutput and self.legacy:
                print(f"{chip.variantName} {' and '.join(kindsOfFileOutput)} may need to be generated. "
                      "Load them into your Furnace file by filename order when you make the rip.")
                if not os.path.exists(self.assetDir):
                    os.mkdir(self.assetDir)

        self.samplePosition = 0
        self.totalSamples = int.from_bytes(self.headers[0x18:0x1C], "little")

        self.currentLine = FurnaceLine(self.totalChannels)
        self.lines: list[FurnaceLine] = []  # ALL ROWS!

        self.collisions: dict[Cell, int] = {
            Cell.NOTE: 0,
            Cell.INSTRUMENT: 0,
            Cell.VOLUME: 0
        }

        self.lastEffect: dict[tuple[int, str], str] = {}
        self.defaultEffects: dict[tuple[int, str], str] = {}
        self.seedDefaultEffects()
        # keeps track of the last time an effect was triggered in a channel,
        #  and what the argument was. for the sake of de-duplication!

        # for project files
        self.instruments: list[bytearray] = []
        self.wavetables: list[bytearray] = []
        self.samples: list[bytearray] = []

    def seedDefaultEffects(self):
        """Furnace starts each chip in a known state, so effects matching that
                state are redundant til something else changes them."""
        self.lastEffect.clear()
        for (chipName, _), column in self.channelColumn.items():
            chip = self.chips.get(chipName)
            if chip is None:
                continue  # Furnace-supported but not transcribed by us
            for default in chip.FURNACE_DEFAULT_EFFECTS:
                self.defaultEffects[(column, default[0:2])] = default
                self.lastEffect[(column, default[0:2])] = default

    def writeCell(self, channel: tuple[str, int], cell: Cell, value: FurnaceCell, line: FurnaceLine = None):
        # Add value to the current row at a given position
        index = self.channelColumn[channel]

        if line is None:
            line = self.currentLine

        if cell is Cell.EFFECT:
            assert isinstance(value, FurnaceEffect)
            chipName, _ = channel
            if value.type() not in self.chips[chipName].NON_PERSISTENT_EFFECTS:
                key = (index, value.type())
                if self.lastEffect.get(key) == value.string:
                    self.debug.write(f"Skipping redundant "
                                     f"{value.string} on ch{index}\n")
                    return
                self.lastEffect[key] = value.string

            line.addEffect(index, value)
            return

        oldValue = line.get(index, cell)

        if oldValue != value and not isBlank(oldValue):
            assert oldValue is not None
            self.collisions[cell] += 1
            self.debug.write(f"WARNING: Overwrote {cell}: "
                             f"{oldValue.string} with {value.string}!\n")

        line.set(index, cell, value)
        self.debug.write(line.debugString() + "\n")

    @property
    def isFirstRow(self) -> bool:
        return len(self.lines) == 0

    def writeNewPattern(self, index: int):
        self.clipboardOutput.write(f"\n{patternHeader(index)}\n")
        self.clipboardOutput.write(" \n")

        self.clipboardOutput.write(CLIPBOARD_STRING+"\n")
        self.clipboardOutput.write("0\n")

    def render(self) -> list[int]:
        effectColumns = [1] * self.totalChannels

        for line in self.lines:
            for channel, count in enumerate(line.effectCounts()):
                # Find maximum effect-column count in ALL the rows.
                effectColumns[channel] = max(effectColumns[channel], count)

        if max(effectColumns) > 8:
            print(f"WARNING: {max(effectColumns)} effect columns needed, "
                  f"but Furnace allows only 8. Extra effects will be dropped.")
        effectColumns = [min(c, 8)
                         for c in effectColumns]  # drop extra columns

        if self.legacy:
            # legacy output file writing behavior
            for rowIndex, line in enumerate(self.lines):
                if rowIndex % PATTERN_SIZE == 0:
                    self.writeNewPattern(rowIndex // PATTERN_SIZE)
                self.clipboardOutput.write(
                    line.getFullString(effectColumns) + "\n")

        return effectColumns

    def endRow(self):
        for chip in self.chips.values():
            chip.flushRow(self)

        lineNum = len(self.lines) + 1

        if self.currentLine.isEmpty():
            self.debug.write(f"Line {lineNum} written (empty).\n")
        else:
            self.debug.write(f"Line {lineNum} written.\n")

        if self.isFirstRow:
            self.stripDefaultEffects(self.currentLine)

        self.lines.append(self.currentLine)
        self.currentLine = FurnaceLine(self.totalChannels)

    def stripDefaultEffects(self, line: FurnaceLine):
        """On the first row, an effect whose net value equals Furnace's
        post-reset state gives us nothing and just takes up column space."""
        for (column, _), default in self.defaultEffects.items():
            effects = line.getEffects(column)
            for effect in effects:
                if effect.string == default:
                    effects.remove(effect)
                    self.debug.write(f"Stripped default "
                                     f"{default} from ch{column} on row 0\n")
                    break

    def close(self):
        self.input.close()
        self.clipboardOutput.close()
        self.debug.close()

    def loadChips(self, rawClocks: dict[str, int], headers: bytes) -> dict[str, Chip]:
        chipData = {}

        untranscribed = []
        for name, clock in rawClocks.items():
            # Might use this somewhere idk
            clockSpeed = clock & 0x3FFFFFFF
            dualChip = bool(clock & 0x40000000)

            chipClass = CHIP_CLASSES.get(name)
            if chipClass is None:
                untranscribed.append(name)  # detected, but we have no handler
                continue
            chip = chipClass(clockSpeed, dualChip)
            chip.configureFromHeader(headers, self)
            chipData[name] = chip
        if not chipData:
            raise SystemExit(
                "None of the chips in this file can be transcribed by this tool: "
                + ", ".join(sorted(untranscribed))
            )
        elif untranscribed:
            # If some but not all are transcribable
            print("detected but not transcribed:",
                  ", ".join(sorted(untranscribed)))
        return chipData


def generateChannels(rawClocks: dict[str, int]) -> tuple[dict[tuple[str, int], int], int]:
    # one column per Furnace channel, chips laid out in a stable order
    channelColumn: dict[tuple[str, int], int] = {}
    nextColumn: int = 0
    for chipName in sorted(rawClocks):

        furnaceChipInfo = VGM_TO_FURNACE.get(chipName)
        if furnaceChipInfo is None:
            print(f"{chipName} is not supported by Furnace! It will be skipped.")
            continue  # Furnace has no equivalent; it gets no columns
        if furnaceChipInfo.fork is not None:
            print(f"{chipName} is not supported by mainline Furnace, but the fork "
                  f"{furnaceChipInfo.fork} supports it. See the README for details and a link!")

        channelCount = furnaceChipInfo.channels
        if rawClocks[chipName] & 0x40000000:  # bit 30 marks a dual chip
            channelCount *= 2

        for chipChannel in range(channelCount):
            channelColumn[(chipName, chipChannel)] = nextColumn
            nextColumn += 1

    if nextColumn == 0:
        raise SystemExit("None of these chips are supported by Furnace!")

    return channelColumn, nextColumn
