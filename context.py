import os

from vgmtables import VGM_TO_FURNACE, CHIP_CLOCKS
from furnacehelper import CLIPBOARD_STRING, CHANNEL_TEMPLATE, patternHeader

try:
    import gzip
except ImportError:
    gzip = None


CURRENTLY_HANDLED_CHIPS = {"YM2203", "Pokey"}


class ContextManager():
    def __init__(self, inputPath: str, outputPath: str, debugPath: str):
        self.using_vgz = (gzip is not None) and inputPath.endswith(".vgz")

        # this ensures gzip is present
        if gzip is None and inputPath.endswith(".vgz"):
            raise SystemExit(
                "Your Python environment does not have gzip. "
                "Decompress the .vgz file to .vgm first and try again."
            )

        if self.using_vgz:
            assert gzip is not None
            self.input = gzip.open(inputPath)
        else:
            self.input = open(inputPath, "rb")

        self.output = open(outputPath, "w")
        self.debug = (
            open(debugPath, "w")
            if debugPath
            else open(os.devnull, "w")
        )

        self.headers = self.input.read(256)

        if bytes(self.headers[0:4]) != b"Vgm ":
            raise SystemExit(
                f"{inputPath} is not a VGM file "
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
            rawClocks[chipName] = rawClock

        self.chips = loadChips(rawClocks)
        self.channelColumn, self.lineTemplate = generateChannels(self.chips)

        for chip in self.chips.values():
            if chip.DUAL:
                print(
                    f"WARNING {chip} is a dual-chip. \n"
                    f"Dual chips aren't supported yet, so only the first chip will be transcribed!"
                )

        unhandled = [c for c in self.chips if c not in CURRENTLY_HANDLED_CHIPS]
        if unhandled:
            print("detected but not transcribed:", ", ".join(unhandled))

        self.totalSamples = int.from_bytes(self.headers[0x18:0x1B], "little")

        self.currentLine = self.lineTemplate

        self.rowNotes = {}  # notes already written in a current row
        self.droppedNotes: int = 0  # notes collided

    def writeCell(self, channel: tuple[str, int], cell: str, value: str):
        # Add value (pitch or volume) to the current row at position "index"
        index = 12 * self.channelColumn[channel]

        match cell:
            case "note":
                pass
            case "volume":
                index += 5
            case "effect":
                # TODO: what about multiple effects?
                index += 7
            case _:
                raise SystemExit(f"Invalid Furnace cell: {cell}")

        column, field = divmod(index, 12)
        if field == 0:
            oldValue = self.rowNotes.get(column, value)
            if oldValue != value:
                self.droppedNotes += 1  # overwriting a different note
                self.debug.write(f"WARNING: Overwrote {oldValue} with {value}!\n")
                # TODO: would be nice to output the location of the overwriting
            self.rowNotes[column] = value

        preview = self.lineTemplate[:index] + value + \
            self.lineTemplate[index + len(value):]
        self.currentLine = self.currentLine[:index] + \
            value + self.currentLine[index + len(value):]
        self.debug.write(preview + "\n")

    def writeNewPattern(self, index: int):
        self.output.write(f"{patternHeader(index)}\n")
        self.output.write(" \n")

        self.output.write(CLIPBOARD_STRING+"\n")
        self.output.write("0\n")

    def close(self):
        self.input.close()
        self.output.close()
        self.debug.close()


def loadChips(rawClocks: dict[str, int]):
    # avoids recursive import
    import chips

    chipData = {}

    for name, clock in rawClocks.items():
        # Might use this somewhere idk
        clockSpeed = clock & 0x3FFFFFFF
        dualChip = bool(clock & 0x40000000)

        if 1_000_000 <= clockSpeed <= 100_000_000:

            match name:
                case "YM2203":
                    chipData[name] = chips.ym2203.YM2203(clockSpeed, dualChip)
                case "Pokey":
                    chipData[name] = chips.pokey.Pokey(clockSpeed, dualChip)
                case unknown:
                    raise SystemExit(
                        f"Attempted to load unknown chip: {unknown}"
                    )

    return chipData


def generateChannels(chips) -> tuple[dict[tuple[str, int], int], str]:
    lineTextTemplate: str = ""

    # one column per Furnace channel, chips laid out in a stable order
    channelColumn: dict[tuple[str, int], int] = {}
    nextColumn: int = 0
    worthContinuing: bool = False
    for chipName, chip in chips.items():

        furnaceChipInfo = VGM_TO_FURNACE.get(chipName)
        if furnaceChipInfo is None:
            print(f"{chipName} is not supported by Furnace! It will be skipped.")
            continue  # Furnace has no equivalent; it gets no columns
        else:
            worthContinuing = True
            furnaceEnum, furnaceId, channelCount = furnaceChipInfo
            for chipChannel in range(channelCount):
                channelColumn[(chipName, chipChannel)] = nextColumn
                nextColumn += 1
            lineTextTemplate += CHANNEL_TEMPLATE * channelCount

    if not worthContinuing:
        raise SystemExit("None of these chips are supported by Furnace!")

    return channelColumn, lineTextTemplate
