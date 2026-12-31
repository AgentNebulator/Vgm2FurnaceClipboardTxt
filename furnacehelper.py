import math
import re
from enum import StrEnum, auto

# Documentation:
# https://github.com/tildearrow/furnace/blob/640c70db8f2b64b90b630b142c2ecc52aaa9f8ea/papers/clipboard-format.md


# Maximum pattern size in Furnace
PATTERN_SIZE: int = 256

# This was originally 103 in the nitrofurano code
DIV_ENGINE_VERSION = 260

PROJECT_FILE_FORMAT_VER = 232

# Define constants
CLIPBOARD_STRING: str = f"org.tildearrow.furnace - Pattern Data ({DIV_ENGINE_VERSION})"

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


class FurnaceCell:
    def __init__(self, string: str):
        self.string: str = string

    def __eq__(self, other) -> bool:
        if other is None:
            return False
        return self.string == other.string


def isBlank(value: FurnaceCell | None) -> bool:
    if value is None:
        return True
    else:
        return all([c == '.' for c in value.string])

class FurnaceNote(FurnaceCell):
    def __init__(self, string: str, hz: float | None = None):
        # could make a regex for this one too but im not gonna bother rn
        assert len(string) == 3
        super().__init__(string)

        self.hz: float | None = hz

class FurnaceRawNote(FurnaceNote):
    def __init__(self, rawValue: int):
        super().__init__(f"RAW") # placeholder for asserts for 3 chars long
        self.rawValue: int = rawValue

class FurnaceInstrument(FurnaceCell):
    def __init__(self, value: int):
        string = f"{value:02X}"
        assert re.fullmatch("[0-9A-F]{2}", string) # might be redundant idc
        super().__init__(string)
        self.value = value

    def getInt(self) -> int:
        return self.value


class FurnaceVolume(FurnaceCell):
    def __init__(self, value: int):
        string = f"{value:02X}"
        assert re.fullmatch("[0-9A-F]{2}", string)
        super().__init__(string)
        self.value = value

    def getInt(self) -> int:
        return self.value


class FurnaceEffect(FurnaceCell):
    def __init__(self, string: str, isInstrumentParam: bool = False):
        super().__init__(string)
        assert re.fullmatch("[0-9A-F]{4}", string)

        # this currently does nothing but I think it'll be useful
        # for chips which write instrument files
        self.isInstrumentParam: bool = isInstrumentParam

    def type(self) -> str:
        # This might seem inconsistent with wideParameter effects like 3XXX, but internally in a fur
        # the type of 3XXX is actually stored as 3X XX, same as any other effect. The only real
        # potential issue with this would be de-dupeing (ex: 3123 and 3321 get set on the same row
        # but not de-duped), and that is purely aesthetic.

        return self.string[0:2]

    def value(self) -> str:
        return self.string[2:4]

    def getInts(self) -> tuple[int, int]:
        return int(self.type(), 16), int(self.value(), 16)


class FurnaceChannel:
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

    def set(self, cell: Cell, new: FurnaceCell):
        match cell:
            case Cell.NOTE:
                assert isinstance(new, FurnaceNote)
                self.note = new
            case Cell.INSTRUMENT:
                assert isinstance(new, FurnaceInstrument)
                self.instrument = new
            case Cell.VOLUME:
                assert isinstance(new, FurnaceVolume)
                self.volume = new
            case Cell.EFFECT:
                raise SystemExit(
                    "Attempted to overwrite list of effects. Use addEffect instead!"
                )

    def __getitem__(self, key: Cell) -> FurnaceCell | list[FurnaceEffect] | None:
        return self.get(key)

    def __setitem__(self, key: Cell, new: FurnaceCell):
        self.set(key, new)

    def isBlank(self) -> bool:
        return (
            isBlank(self.note)
            and isBlank(self.instrument)
            and isBlank(self.volume)
            and not self.effects
        )

    def debug(self) -> str:
        return (
            f"note: {self.note.string if self.note is not None else 'blank'},"
            f"inst: {self.instrument.string if self.instrument is not None else 'blank'},"
            f"vol: {self.volume.string if self.volume is not None else 'blank'},"
            f"effects: {[e.string for e in self.effects]}"
        )


class FurnaceLine:
    def __init__(self, channels: int):
        assert channels > 0
        self.channels: list[FurnaceChannel] = [
            FurnaceChannel() for _ in range(channels)]

    def __getitem__(self, key: int) -> FurnaceChannel:
        return self.channels[key]

    def __setitem__(self, key: int, new: FurnaceChannel):
        self.channels[key] = new

    def get(self, ch: int, cell: Cell) -> FurnaceCell | None:
        # You shouldn't need this method most of the time
        # since the string one returns defaults
        # Especially don't use this for effects
        assert cell is not Cell.EFFECT, "use getEffects instead!"
        myCell = self[ch][cell]
        assert isinstance(myCell, FurnaceCell) or myCell is None
        return myCell

    def getStringOf(self, ch: int, cell: Cell) -> str:
        assert cell is not Cell.EFFECT, "use getEffectStrings instead!"
        channel = self[ch]
        match cell:
            case Cell.NOTE:
                return (
                    channel.note.string
                    if channel.note is not None
                    else BLANK_NOTE
                )
            case Cell.INSTRUMENT:
                return (
                    channel.instrument.string
                    if channel.instrument is not None
                    else BLANK_INSTRUMENT
                )
            case Cell.VOLUME:
                return (
                    channel.volume.string
                    if channel.volume is not None
                    else BLANK_VOLUME
                )

    def getEffects(self, ch: int) -> list[FurnaceEffect]:
        return self[ch].effects

    def getEffectStrings(self, ch: int) -> list[str]:
        return [e.string for e in self.getEffects(ch)]

    def set(self, ch: int, cell: Cell, newCellValue: FurnaceCell):
        """Please use this method instead of setting properties directly."""
        if cell == Cell.EFFECT:
            raise SystemExit(
                "Attempted to set effect. Use addEffect."
            )

        self[ch][cell] = newCellValue

    def effectTypeExistsInRow(self, ch: int, effect: FurnaceEffect) -> int:
        effectsChannel = self[ch].effects
        effectType = effect.type()
        for slot, existing in enumerate(effectsChannel):
            if effectType == existing.type():
                return slot
        return -1

    def removeEffectSlot(self, ch: int, slot: int) -> FurnaceEffect:
        # Find an effect and remove it.
        return self.getEffects(ch).pop(slot)

    def addEffect(self, ch: int, newEffect: FurnaceEffect) -> bool:
        # Effects can accumulate so column count gets decided at runtime.
        effectsChannel = self[ch].effects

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
        return [len(self.getEffects(i)) for i in range(len(self.channels))]


def hzToNoteName(hz) -> tuple[str, int]:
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


def patternHeader(patternIndex: int) -> str:
    return f"[Pattern{(hex(0x100 + patternIndex)[-2:]).upper()}]"
