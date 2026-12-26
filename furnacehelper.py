import math
import re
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


# superclass for polymorphism
class FurnaceCell():
    def __init__(self, string: str):
        self.string: str = string

    def __eq__(self, other) -> bool:
        return self.string == other.string


class FurnaceNote(FurnaceCell):
    def __init__(self, string: str, hz: int):
        # could make a regex for this one too but im not gonna bother rn
        assert len(string) == 3
        super().__init__(string)

        self.hz: int = hz


class FurnaceInstrument(FurnaceCell):
    def __init__(self, string: str):
        assert re.fullmatch("[0-9A-F]{2}", string)
        super().__init__(string)


class FurnaceVolume(FurnaceCell):
    def __init__(self, string: str):
        assert re.fullmatch("[0-9A-F]{2}", string)
        super().__init__(string)


class FurnaceEffect():
    def __init__(self, string: str, isInstrumentParam: bool = False):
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


class FurnaceChannel():
    def __init__(self):
        self.note: FurnaceNote | None = None
        self.instrument: FurnaceInstrument | None = None
        self.volume: FurnaceVolume | None = None
        self.effects: list[FurnaceEffect] = []

    def get(self, cell: Cell) -> list[FurnaceEffect] | FurnaceCell | None:
        match cell:
            case Cell.NOTE:
                return self.note
            case Cell.INSTRUMENT:
                return self.instrument
            case Cell.VOLUME:
                return self.volume
            case Cell.EFFECT:
                return self.effects

    def set(self, cell: Cell, new: FurnaceCell | None):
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

    def __getitem__(self, key: Cell) -> FurnaceCell | list[FurnaceEffect] | None:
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

    def getStringOf(self, ch: int, cell: Cell) -> FurnaceCell | None:
        match cell:
            case Cell.NOTE:
                return self[ch].note or BLANK_NOTE
            case Cell.INSTRUMENT:
                return self[ch].instrument or BLANK_INSTRUMENT
            case Cell.VOLUME:
                self[ch].volume or BLANK_VOLUME
            case Cell.EFFECT:
                raise SystemExit(
                    "Don't use getStringOf for effects, use getEffectStrings."
                )

    def getEffectStrings(self, ch: int) -> list[str]:
        effectsChannel = self.channels[ch][Cell.EFFECT]
        assert isinstance(effectsChannel, list)
        return [e.string for e in effectsChannel]

    def set(self, ch: int, cell: Cell, newCellValue: FurnaceCell):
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

    def getFullString(self, effectColumns: list[int]) -> str:
        # passes in effectColumns from context cuz the line doesn't know how many there are by itself
        output = ""
        for ch in range(len(self.channels)):
            note = self.getStringOf(ch, Cell.NOTE)
            inst = self.getStringOf(ch, Cell.INSTRUMENT)
            vol = self.getStringOf(ch, Cell.VOLUME)

            effects = self.getEffectStrings(ch)
            padded = effects + [BLANK_EFFECT] * \
                (effectColumns[ch] - len(effects))
            output += f"{note}{inst}{vol}{''.join(padded)}|"

        return output

    def debugString(self) -> str:
        return self.getFullString(self.effectCounts())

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
