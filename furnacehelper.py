import math
import re
import struct
from enum import StrEnum, auto

# Documentation: https://github.com/tildearrow/furnace/blob/640c70db8f2b64b90b630b142c2ecc52aaa9f8ea/papers/clipboard-format.md?plain=1#L4


# Maximum pattern size in Furnace
PATTERN_SIZE: int = 256

# This was originally 103 in the nitrofurano code
DIV_ENGINE_VERSION = 260

PROJECT_FILE_FORMAT_VER = 232

# Define constants
CLIPBOARD_STRING: str = f"org.tildearrow.furnace - Pattern Data ({
    DIV_ENGINE_VERSION})"

CHROMATIC_SCALE = "C-", "C#", "D-", "D#", "E-", "F-", "F#", "G-", "G#", "A-", "A#", "B-"

# Furnace note names
NOTE_NAMES = [
    f"{n}{o}" for o in range(0, 10)
    for n in CHROMATIC_SCALE
]

BLANK_NOTE = "..."
BLANK_INSTRUMENT = ".."
BLANK_VOLUME = ".."
BLANK_EFFECT = "...."


def isBlank(string: str) -> bool:
    return all([c == '.' for c in string])


class Cell(StrEnum):
    """Which field to write"""
    NOTE = auto()
    INSTRUMENT = auto()
    VOLUME = auto()
    EFFECT = auto()


def formatEffect(effectName: int, effectParameter: int, wideParameter=False):
    # Both hex, capital letters
    if not wideParameter:
        return f"{effectName:02X}{effectParameter:02X}"
    else:
        # some effects are like this, giving three characters to the param
        # and only one to the name
        return f"{effectName:01X}{effectParameter:03X}"


class FurnaceEffect():
    def __init__(self, string: str, isInstrumentParam: bool = False):
        assert len(string) == 4
        assert re.fullmatch("[0-9A-F]{4}", string)

        self.string = string
        # this currently does nothing but I think it'll be useful
        # for chips which write instrument files
        self.isInstrumentParam: bool = isInstrumentParam

    def __eq__(self, other) -> bool:
        return self.string == other.string

    def type(self) -> str:
        return self.string[0:2]

    def value(self) -> str:
        return self.string[2:4]

    def channelInRange(self, ch: int) -> bool:
        return ch in self.validChannels


class FurnaceChannel():
    def __init__(self):
        self.note: str | None = None
        self.instrument: str | None = None
        self.volume: str | None = None
        self.effects: list[FurnaceEffect] | None = []

    def get(self, cell: Cell) -> list[FurnaceEffect] | str | None:
        match cell:
            case Cell.NOTE:
                return self.note
            case Cell.INSTRUMENT:
                return self.instrument
            case Cell.VOLUME:
                return self.volume
            case Cell.EFFECT:
                return self.effects

    def set(self, cell: Cell, new: str | None):
        match cell:
            case Cell.NOTE:
                assert len(new) == 3
                self.note = new
            case Cell.INSTRUMENT:
                assert len(new) == 2
                self.instrument = new
            case Cell.VOLUME:
                assert len(new) == 2
                self.volume = new
            case Cell.EFFECT:
                raise SystemExit(
                    "Attempted to overwrite list of effects. Use addEffect."
                )

    def __getitem__(self, key: Cell) -> list[str] | str | None:
        return self.get(key)

    def __setitem__(self, key, new):
        self.set(key, new)

    def isBlank(self) -> bool:
        return (
            self.note is None
            and self.instrument is None
            and self.volume is None
            and len(self.effects) == 0
        )


class FurnaceLine():
    def __init__(self, channels: int):
        assert channels > 0
        self.channels: list[FurnaceChannel] = [
            FurnaceChannel() for _ in range(channels)]

    def __getitem__(self, key) -> dict[Cell, None]:
        return self.channels[key]

    def __setitem__(self, key, new):
        self.channels[key] = new

    def get(self, ch: int, cell: Cell) -> str | None:
        # Don't use this for effects
        return self[ch][cell]

    def getEffectStrings(self, ch: int) -> list[str]:
        effectsChannel = self.channels[ch][Cell.EFFECT]
        assert isinstance(effectsChannel, list)
        return [e.string for e in effectsChannel]

    def set(self, ch: int, cell: Cell, newCellValue: str):
        """Please use this method instead of setting properties directly."""
        if cell == Cell.EFFECT:
            raise SystemExit(
                "Attempted to set effect. Use addEffect."
            )

        self[ch][cell] = newCellValue

    def effectTypeExistsInRow(self, ch: int, effect: FurnaceEffect) -> int:
        effectsChannel = self[ch][Cell.EFFECT]
        effectType = effect.type()
        for slot, existing in enumerate(effectsChannel):
            if effectType == existing.type():
                return slot
        return -1

    def removeEffectSlot(self, ch: int, slot: int):
        # Find an effect and remove it.
        effectsChannel = self.getEffectStrings(ch)
        effectsChannel.pop(slot)

    def addEffect(self, ch: int, newEffect: FurnaceEffect) -> bool:
        # Effects can accumulate so column count gets decided at runtime.
        effectsChannel = self[ch][Cell.EFFECT]

        slot = self.effectTypeExistsInRow(ch, newEffect)
        if any([existingEffect == newEffect for existingEffect in effectsChannel]):
            return False
        elif slot > -1:  # overwrite effect of the same type
            effectsChannel[slot] = newEffect
            return True
        else:
            effectsChannel.append(newEffect)
            # Technically this could break stuff if the effects count goes over 8
            # But this shouldn't happen for actual VGM files... I think.
            return True

    def getString(self, effectColumns: list[int]) -> str:
        # passes in effectColumns from context cuz the line doesn't know how many there are by itself
        output = ""
        for ch, channel in enumerate(self.channels):
            note = channel[Cell.NOTE] or BLANK_NOTE
            inst = channel[Cell.INSTRUMENT] or BLANK_INSTRUMENT
            vol = channel[Cell.VOLUME] or BLANK_VOLUME

            effects = self.getEffectStrings(ch)
            padded = effects + [BLANK_EFFECT] * \
                (effectColumns[ch] - len(effects))
            output += f"{note}{inst}{vol}{''.join(padded)}|"

        return output

    def debugString(self) -> str:
        return self.getString(self.effectCounts())

    def isUnchanged(self) -> bool:
        return all(channel.isBlank() for channel in self.channels)

    def effectCounts(self) -> list[int]:
        return [len(self[i][Cell.EFFECT]) for i in range(len(self.channels))]


def hzToNoteName(hz) -> tuple[str, int]:
    # TODO: bruh this totally throws out the fine pitch, we gotta add that somewhere
    if hz > 0:
        # semitones relative to A4
        exactSemitones = 12 * (math.log(hz / 440) / math.log(2))
        rawNoteValue: int = round(exactSemitones)
        rawDetune: float = exactSemitones - rawNoteValue  # -0.5 .. +0.5 semitones
        furnaceDetune: int = min(0xFF, round(0x80 + 0x7F * rawDetune))
        # Furnace uses a weird way of storing octaves, this should be correct
        noteIndex = rawNoteValue + 46
        noteIndex = max(noteIndex, 1)
        noteIndex = min(noteIndex, len(NOTE_NAMES))
        return NOTE_NAMES[noteIndex - 1], furnaceDetune

    return BLANK_NOTE, 0x80  # blank initialized state


def patternHeader(patternIndex: int):
    return f"[Pattern{(hex(0x100 + patternIndex)[-2:]).upper()}]"


def getProjectHeaders(
    ntsc: bool = True,
    chipsList: list[int] = [0x96],
    channelsNum: int = 4,
    ordersNum: int = 1,
    instrumentsNum: int = 0,
    wavetablesNum: int = 0,
    samplesNum: int = 0,
    effectColumnsList: list[int] = [1, 1, 1, 1]
) -> bytearray:
    # source https://github.com/tildearrow/furnace/blob/master/papers/format.md
    # and manually analyzing a project file i made

    patternCount = channelsNum * ordersNum
    SPEED = 1

    # FILE HEADER
    fileHeaderSize = 32
    headerData = bytearray(b"-Furnace module-")
    headerData += PROJECT_FILE_FORMAT_VER.to_bytes(2, "little")
    headerData += (b"\x00" * 2)  # reserved
    # pointer to song info (relative to start of file)
    headerData += (32).to_bytes(2, "little")
    headerData += (b"\x00" * 8)  # reserved
    # extra offset i found in an example project file
    # would have to update the pointers to remove it
    headerData += (b"\x00" * 2)

    # SONG INFO
    # having to use the old format here for compatibility

    # TODO: calculate this correctly!
    songInfoSize = 100
    headerData += b"INFO"
    headerData += songInfoSize.to_bytes(4, "little")

    headerData += (0).to_bytes(1, "little")      # time base
    headerData += (SPEED).to_bytes(1, "little")  # speed 1
    headerData += (SPEED).to_bytes(1, "little")  # speed 2
    headerData += (1).to_bytes(1, "little")      # initial arp time (ignored?)

    # ticks per second, packed as floating-point num
    # TODO: What Does This Even Do? (dj-khaled.jpg)
    # i tried changing base tempo to PAL 125 and this stayed the same
    # maybe it should always be the ntsc value?
    if ntsc:
        tps = struct.pack('<f', 60.0)
    else:
        tps = struct.pack('<f', 50.0)

    headerData += tps
    headerData += (256).to_bytes(2, "little")      # pattern length
    headerData += ordersNum.to_bytes(2, "little")
    headerData += (4).to_bytes(1, "little")        # highlight A
    headerData += (16).to_bytes(1, "little")       # highlight B
    headerData += instrumentsNum.to_bytes(2, "little")
    headerData += wavetablesNum.to_bytes(2, "little")
    headerData += samplesNum.to_bytes(2, "little")
    headerData += patternCount.to_bytes(4, "little")

    # list of chips
    # need to write 32 bytes, no matter how many chips
    chipsNum = len(chipsList)
    for i in range(32):
        if i < chipsNum:
            # TODO: determine chip byte from existing data
            chipByte = chipsList[i]
            headerData += chipByte.to_bytes(1, "little")
        else:
            headerData += b"\x00"

    # list of volumes and pannings (for compatibilty with old furnace)
    # setting all to 100% volume and central panning
    headerData += b"\x40" * 32
    headerData += b"\x00" * 32

    # sound chip flag pointers
    # we might have to modify this in the future but for now thankfully not
    headerData += b"\x00" * 128

    headerData += b"\x00"  # song name
    headerData += b"\x00"  # song author
    headerData += struct.pack('<f', 440.0)  # A4 tuning

    # a bunch of flags to enable deprecated features
    # i didn't want to bother so i grabbed the bytes from a modern project file
    # and copied them straight in
    headerData += b"\x00\x02\x02\x01\x00\x00\x00\x00\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x01"

    # TODO: lots of stuff unhandled here!

    pointerOffset = fileHeaderSize + songInfoSize + 1

    # pointers to instruments
    for i in range(instrumentsNum):
        pass
    # pointers to wavetables
    for i in range(wavetablesNum):
        pass
    # pointers to samples
    for i in range(samplesNum):
        pass

    PATTERN_BLOCK_SIZE = 14
    # pointers to patterns
    for i in range(patternCount):
        print(i, pointerOffset)
        headerData += (pointerOffset).to_bytes(4, "little")
        pointerOffset += PATTERN_BLOCK_SIZE

    # specify pattern names
    # we name each one same as its order
    # order 00 filled with 00 patterns, 01 with 01, and so forth
    for order in range(ordersNum):
        for _ in range(channelsNum):
            headerData += order.to_bytes(1, "little")

    # effect column width
    for width in effectColumnsList:
        headerData += width.to_bytes(1, "little")

    # channel hide
    headerData += b"\x03" * channelsNum
    # channel collapse
    headerData += b"\x00" * channelsNum
    # channel names
    headerData += b"\x00" * channelsNum
    # channel short names
    headerData += b"\x00" * channelsNum

    # song comment
    headerData += b"\x00"

    # master volume
    headerData += struct.pack('<f', 1.0)

    # more compatibility flags copied from a modern project file
    headerData += b"\x00\x00\x00\x00\x00\x01\x01\x00\x00\x01\x00\x00\x01\x04\x00\x00\x01\x01\x00\x00\x00\x00\x02\x00\x00\x00\x00\x00"

    # virtual tempo numerator and denominator
    headerData += (150).to_bytes(2, "little")
    headerData += (150).to_bytes(2, "little")

    # subsong name, comment, number of other subsongs
    headerData += b"\x00"
    headerData += b"\x00"
    headerData += (0).to_bytes(1, "little")

    # reserved
    headerData += b"\x00" * 3

    # skip over pointers to subsongs bc we have none

    headerData += b"\x00"  # system name
    headerData += b"\x00"  # album name
    headerData += b"\x00"  # song name (JP Version)
    headerData += b"\x00"  # song author (JP Version)
    headerData += b"\x00"  # system name (JP Version)
    headerData += b"\x00"  # album name (JP Version)

    # per chip volume, panning, front/rear balance
    for _ in range(chipsNum):
        headerData += struct.pack('<f', 1.0)
        headerData += b"\x00" * 4
        headerData += b"\x00" * 4

    # patchbay
    # WHY is this so complicated
    defaultConnections = 32
    totalConnections = defaultConnections + (2 * chipsNum)
    headerData += totalConnections.to_bytes(4, "little")

    for chip in range(chipsNum):
        # follows the hex format xxxy, where xxx is the chip num
        # and y is the connection (0 for left ch 1 for right ch)
        headerData += (chip << 4).to_bytes(2, "little")
        headerData += (0x0000).to_bytes(2, "little")
        headerData += ((chip << 4) + 1).to_bytes(2, "little")
        headerData += (0x0001).to_bytes(2, "little")

    # hidden wave preview connections
    for conn in range(defaultConnections//2):
        headerData += (0xFFD0 + conn).to_bytes(4, "little")

    # hidden metronome connections
    for conn in range(defaultConnections//2):
        headerData += (0xFFE0 + conn).to_bytes(4, "little")

    # automatic patchbay on
    headerData += (1).to_bytes(1, "little")

    # more compat flags which should be off
    headerData += b"\x00\x00\x00\x00\x00\x00\x00\x00"

    # speed pattern (1 long, speed of 1)
    headerData += (1).to_bytes(1, "little")
    headerData += (SPEED).to_bytes(1, "little")
    # speed pattern section is 16 long so pad out the rest
    for _ in range(16-SPEED):
        # padding 6 because thats the default speed
        headerData += b"\x06"

    # 0 grooves, skip writing groove data
    headerData += b"\x00"

    headerData += b"\x00" * 12
    print(headerData)
    print(len(headerData))

    with open("test.fur", 'wb') as testfile:
        testfile.write(headerData)
