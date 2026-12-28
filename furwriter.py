import struct
import math
from typing import TYPE_CHECKING
from furnacehelper import PROJECT_FILE_FORMAT_VER, PATTERN_SIZE, CHROMATIC_SCALE, FurnaceChannel, Cell

if TYPE_CHECKING:
    from context import ContextManager

try:
    import zlib
except:
    zlib = None

# specify little-endianness
# need this a LOT in here especially
LE = "little"

# the note int corresponding to C-0
NOTE_OFFSET = 60


class ProjectFileWriter():
    # source https://github.com/tildearrow/furnace/blob/master/papers/format.md
    # and manually analyzing a project file i made
    # having to use mostly the old formats here for compatibility with non-dev version

    FILE_HEADER_SIZE = 32
    SPEED = 1

    def __init__(self, effectColumns: list[int], ctx: ContextManager):
        self.pal: bool = ctx.pal
        self.chipIds: list[int] = [
            chip.FURNACE_CHIP_ID for chip in ctx.chips.values()
        ]

        self.channelsNum: int = len(effectColumns)
        self.ordersNum: int = math.ceil(len(ctx.lines) / PATTERN_SIZE)
        self.instruments: list[bytearray] = ctx.instruments
        self.wavetables: list[bytearray] = ctx.wavetables
        self.samples: list[bytearray] = ctx.samples
        self.effectColumnsList: list[int] = effectColumns

        self.ctx: ContextManager = ctx
        self.furPath = ctx.furFilePath

    def makeFileHeader(self) -> bytearray:
        headerData = bytearray(b"-Furnace module-")
        headerData += PROJECT_FILE_FORMAT_VER.to_bytes(2, LE)
        headerData += b"\x00" * 2  # reserved
        # pointer to song info (relative to start of file)
        headerData += (32).to_bytes(4, LE)
        headerData += b"\x00" * 8  # reserved

        assert len(headerData) == self.FILE_HEADER_SIZE

        return headerData

    def makeAssetDir(self, assetsNum: int) -> bytearray:
        assetDirData = bytearray(b"ADIR")
        dirSize = 4  # default size of the block, holds dirsNum only
        if assetsNum != 0:
            # we don't actually make any dirs other than the uncategorized one
            dirSize = 3 + assetsNum

        assetDirData += dirSize.to_bytes(4, LE)
        dirsNum = 0 if assetsNum == 0 else 1
        assetDirData += dirsNum.to_bytes(4, LE)

        if dirsNum > 0:
            assetDirData += b"\x00"  # name (leave blank)
            assetDirData += assetsNum.to_bytes(2, LE)
            for asset in range(assetsNum):
                assetDirData += asset.to_bytes(1, LE)

        return assetDirData

    def patternHelper(self, patternLines: list[FurnaceChannel]) -> bytearray:
        patternData = bytearray()
        for line in patternLines:
            # print(line.debug())

            if line.isBlank():
                # write an empty row
                # not using the "skip x rows" value for simplicity
                # at the slight cost of file size
                patternData += b"\x00"
                continue

            noteBit = 0b0000_0001 * (line[Cell.NOTE] is not None)
            instBit = 0b0000_0010 * (line[Cell.INSTRUMENT] is not None)
            volBit = 0b0000_0100 * (line[Cell.VOLUME] is not None)
            # grouping together effect bits because in this program
            # the command and value will always be written together
            effectsNum = len(line[Cell.EFFECT])
            anyEffectsPresent = effectsNum > 0

            baseEffectBits = 0b0001_1000 * (anyEffectsPresent)
            lowExtEffectBit = 0b0010_0000 * \
                (anyEffectsPresent and effectsNum > 1)
            hiExtEffectBit = 0b0100_0000 * \
                (anyEffectsPresent and effectsNum > 4)

            combinedBits = (
                noteBit | instBit | volBit
                | baseEffectBits | lowExtEffectBit | hiExtEffectBit
            )
            patternData += combinedBits.to_bytes(1, LE)

            # extra writes for low and high effect bits
            if lowExtEffectBit:
                effect0Bits = 0b0000_0011 * anyEffectsPresent
                effect1Bits = 0b0000_1100 * (effectsNum >= 2)
                effect2Bits = 0b0011_0000 * (effectsNum >= 3)
                effect3Bits = 0b1100_0000 * (effectsNum >= 4)
                lowExtBits = effect0Bits | effect1Bits | effect2Bits | effect3Bits
                patternData += lowExtBits.to_bytes(1, LE)
            if hiExtEffectBit:
                effect4Bits = 0b0000_0011 * (effectsNum >= 5)
                effect5Bits = 0b0000_1100 * (effectsNum >= 6)
                effect6Bits = 0b0011_0000 * (effectsNum >= 7)
                effect7Bits = 0b1100_0000 * (effectsNum >= 8)
                hiExtBits = effect4Bits | effect5Bits | effect6Bits | effect7Bits
                patternData += hiExtBits.to_bytes(1, LE)

            if noteBit:
                # TODO: we should do something with raw frequency mode maybe
                patternData += getIntOfNoteName(
                    line[Cell.NOTE].string).to_bytes(1, LE)

            if instBit:
                patternData += line[Cell.INSTRUMENT].getInt().to_bytes(1, LE)
            if volBit:
                patternData += line[Cell.VOLUME].getInt().to_bytes(1, LE)

            for effect in line[Cell.EFFECT]:
                effectType, effectValue = effect.getInts()
                patternData += effectType.to_bytes(1, LE)
                patternData += effectValue.to_bytes(1, LE)

        # indicate the end of a pattern
        patternData += b"\xff"

        return patternData

    def makeAllPatterns(self) -> list[bytearray]:
        allPatternsData: list[bytearray] = []
        patternsNum = 0

        # this is a bit hard to understand
        # basically i'm inverting the list
        # so channels are the outside arrays, containing lines
        # rather than the lines containing channels
        channels = [
            [line[i] for line in self.ctx.lines]
            for i in range(len(self.ctx.lines[0].channels))
        ]

        for ch, channelLines in enumerate(channels):
            chunkedLines = [
                channelLines[i:i + PATTERN_SIZE]
                for i in range(0, len(channelLines), PATTERN_SIZE)
            ]

            for index, patternLines in enumerate(chunkedLines):
                # print("channel", ch, "pattern", index)
                patternsNum += 1
                patternData = self.patternHelper(patternLines)

                newPattern = bytearray(b"PATN")
                newPattern += (5 + len(patternData)
                               ).to_bytes(4, LE)     # size
                newPattern += b"\x00"                # subsong (first one)
                newPattern += ch.to_bytes(1, LE)     # channel
                newPattern += index.to_bytes(2, LE)  # pattern index
                newPattern += b"\x00"                # name (empty obvs)
                newPattern += patternData

                allPatternsData.append((newPattern))

        return allPatternsData

    def write(self):
        # counts for convenience
        chipsNum = len(self.chipIds)
        instrumentsNum = len(self.instruments)
        wavetablesNum = len(self.wavetables)
        samplesNum = len(self.samples)

        # pattern data
        patternsNum = self.channelsNum * self.ordersNum
        patternsData: list[bytearray] = self.makeAllPatterns()
        assert patternsNum == len(patternsData)

        # asset directories
        instDirBlock = self.makeAssetDir(instrumentsNum)
        waveDirBlock = self.makeAssetDir(wavetablesNum)
        sampDirBlock = self.makeAssetDir(samplesNum)

        instDirSize, waveDirSize, sampDirSize = (
            len(instDirBlock), len(waveDirBlock), len(sampDirBlock))

        # start constructing file
        fileData = bytearray()
        headerData = self.makeFileHeader()
        fileData += headerData

        # SONG INFO
        # this section doesn't get its own helper method
        # because it has pointers to all the other helper methods in it
        # so it would be inconvenient

        songInfoSize = (
            514 +  # manually calculated
            (patternsNum * 5) + (self.channelsNum * 5) + (chipsNum * 8) +
            (instrumentsNum * 4) + (wavetablesNum * 4)  # + (samplesNum * 4)
        )

        assetPointerOffset = (
            self.FILE_HEADER_SIZE +
            songInfoSize + instDirSize + waveDirSize + sampDirSize
        )

        fileData += b"INFO"
        fileData += songInfoSize.to_bytes(4, LE)

        fileData += (0).to_bytes(1, LE)           # time base
        fileData += (self.SPEED).to_bytes(1, LE)  # speed 1
        fileData += (self.SPEED).to_bytes(1, LE)  # speed 2
        # initial arp time (ignored?)
        fileData += (1).to_bytes(1, LE)

        # ticks per second
        # expressed as Base Tempo in GUI,
        # but stores the float Hz value next to it
        if self.pal:
            tps = struct.pack('<f', 50.0)  # 50Hz, 125 Base Tempo
        else:
            tps = struct.pack('<f', 60.0)  # 60Hz, 150 Base Tempo
        fileData += tps

        fileData += (256).to_bytes(2, LE)      # pattern length
        fileData += self.ordersNum.to_bytes(2, LE)
        fileData += (4).to_bytes(1, LE)        # highlight A
        fileData += (16).to_bytes(1, LE)       # highlight B
        fileData += instrumentsNum.to_bytes(2, LE)
        fileData += wavetablesNum.to_bytes(2, LE)
        fileData += samplesNum.to_bytes(2, LE)
        fileData += patternsNum.to_bytes(4, LE)

        # list of chips
        # need to write 32 bytes, no matter how many chips
        for i in range(32):
            if i < chipsNum:
                chipByte = self.chipIds[i]
                fileData += chipByte.to_bytes(1, LE)
            else:
                fileData += b"\x00"

        # list of volumes and pannings
        # setting all to 100% volume and central panning
        fileData += b"\x40" * 32
        fileData += b"\x00" * 32

        # sound chip flag pointers
        # we might have to modify this in the future but for now thankfully not
        fileData += b"\x00" * 128

        assert len(fileData) == self.FILE_HEADER_SIZE + 256

        fileData += b"\x00"  # song name
        fileData += b"\x00"  # song author
        fileData += struct.pack('<f', 440.0)  # A4 tuning

        # a bunch of flags to support deprecated features
        # i grabbed the values from a modern project file and copied them in so it should be right
        fileData += b"\x00\x02\x02\x01\x00\x00\x00\x00\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x01"

        # pointers to instruments
        for i in range(instrumentsNum):
            fileData += (assetPointerOffset).to_bytes(4, LE)
            assetPointerOffset += len(self.instruments[i])
        # pointers to wavetables
        for i in range(wavetablesNum):
            fileData += (assetPointerOffset).to_bytes(4, LE)
            assetPointerOffset += len(self.wavetables[i])
        # pointers to samples
        # TODO: sample support!
        for i in range(samplesNum):
            pass

        # pointers to patterns
        for i in range(patternsNum):
            fileData += (assetPointerOffset).to_bytes(4, LE)
            assetPointerOffset += len(patternsData[i])

        # specify pattern names
        # we name each one same as its order
        # order 00 filled with 00 patterns, 01 with 01, and so forth
        for _ in range(self.channelsNum):
            for order in range(self.ordersNum):
                fileData += order.to_bytes(1, LE)

        # effect column width
        for width in self.effectColumnsList:
            fileData += width.to_bytes(1, LE)

        # channel hide
        fileData += b"\x03" * self.channelsNum
        # channel collapse
        fileData += b"\x00" * self.channelsNum
        # channel names
        fileData += b"\x00" * self.channelsNum
        # channel short names
        fileData += b"\x00" * self.channelsNum

        # song comment
        fileData += b"\x00"

        # master volume
        fileData += struct.pack('<f', 1.0)

        # more compatibility flags copied from a modern project file
        fileData += b"\x00\x00\x00\x00\x00\x01\x01\x00\x00\x01\x00\x00\x01\x04\x00\x00\x01\x01\x00\x00\x00\x00\x02\x00\x00\x00\x00\x00"

        # virtual tempo numerator and denominator
        fileData += (150).to_bytes(2, LE)
        fileData += (150).to_bytes(2, LE)

        # subsong name, comment, number of other subsongs
        fileData += b"\x00"
        fileData += b"\x00"
        fileData += (0).to_bytes(1, LE)

        # reserved
        fileData += b"\x00" * 3

        # skip over pointers to subsongs bc we have none

        fileData += b"\x00"  # system name
        fileData += b"\x00"  # album name
        fileData += b"\x00"  # song name (JP Version)
        fileData += b"\x00"  # song author (JP Version)
        fileData += b"\x00"  # system name (JP Version)
        fileData += b"\x00"  # album name (JP Version)

        # per chip volume, panning, front/rear balance
        for _ in range(chipsNum):
            fileData += struct.pack('<f', 1.0)
            fileData += b"\x00" * 4
            fileData += b"\x00" * 4

        # patchbay
        # WHY is this so complicated
        defaultConnections = 32
        totalConnections = defaultConnections + (2 * chipsNum)
        fileData += totalConnections.to_bytes(4, LE)

        for chip in range(chipsNum):
            # follows the hex format xxxy, where xxx is the chip num
            # and y is the connection (0 for left ch, 1 for right ch)
            fileData += (chip << 4).to_bytes(2, LE)
            fileData += (0x0000).to_bytes(2, LE)
            fileData += ((chip << 4) + 1).to_bytes(2, LE)
            fileData += (0x0001).to_bytes(2, LE)

        # hidden wave preview connections
        for conn in range(defaultConnections//2):
            fileData += (0xFFD0 + conn).to_bytes(4, LE)

        # hidden metronome connections
        for conn in range(defaultConnections//2):
            fileData += (0xFFE0 + conn).to_bytes(4, LE)

        # automatic patchbay on
        fileData += (1).to_bytes(1, LE)

        # more compat flags which should be off
        fileData += b"\x00\x00\x00\x00\x00\x00\x00\x00"

        # speed pattern (1 entry long, constant speed)
        fileData += (1).to_bytes(1, LE)
        fileData += (self.SPEED).to_bytes(1, LE)
        # speed pattern section is 16 long so pad out the rest
        for _ in range(15):
            # padding is 6 because thats the default speed
            fileData += b"\x06"

        # 0 grooves, skip writing groove data
        fileData += b"\x00"

        # pointers to asset directories
        dirPointerOffset = self.FILE_HEADER_SIZE + songInfoSize
        fileData += dirPointerOffset.to_bytes(4, LE)
        dirPointerOffset += instDirSize
        fileData += dirPointerOffset.to_bytes(4, LE)
        dirPointerOffset += waveDirSize
        fileData += dirPointerOffset.to_bytes(4, LE)
        dirPointerOffset += sampDirSize

        assert len(fileData) == (self.FILE_HEADER_SIZE + songInfoSize)

        # ASSET DIRECTORIES
        fileData += self.makeAssetDir(instrumentsNum)
        fileData += self.makeAssetDir(wavetablesNum)
        fileData += self.makeAssetDir(samplesNum)

        # ASSETS
        for inst in self.instruments:
            fileData += inst
        for wave in self.wavetables:
            fileData += wave
        # TODO: sample support!
        if samplesNum > 0:
            print(
                f"{samplesNum} samples skipped when writing Furnace project file."
                "Please load them in manually."
            )

        # PATTERNS
        for pattern in patternsData:
            fileData += pattern

        # optional compression because we can
        # and it reduced the size of a test file by 85%
        if zlib is None:
            print(
                "Your Python environment does not have zlib. This is fine,  "
                "but be aware your .fur files are uncompressed and larger."
            )
        else:
            fileData = zlib.compress(fileData)

        with open(self.furPath, 'wb') as outputFile:
            outputFile.write(fileData)


def getIntOfNoteName(name: str) -> int:
    # special cases
    if name == "OFF":
        return 180
    elif name == "===":
        return 181
    elif name == "REL":
        return 182

    # note below C-0, not supported at the minute
    if name[0].islower():
        return NOTE_OFFSET

    octave = int(name[2])
    note = CHROMATIC_SCALE.index(name[0:2])

    return NOTE_OFFSET + (octave * 12) + note


# quick helper method
def makeFurFile(effectColumns: list[int], ctx: ContextManager):
    writer = ProjectFileWriter(effectColumns, ctx)
    writer.write()
