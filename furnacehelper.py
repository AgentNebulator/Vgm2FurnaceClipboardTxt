import math
from enum import StrEnum, auto

# Documentation: https://github.com/tildearrow/furnace/blob/640c70db8f2b64b90b630b142c2ecc52aaa9f8ea/papers/clipboard-format.md?plain=1#L4


# Maximum pattern size in Furnace
PATTERN_SIZE: int = 256

# This was originally 103 in the nitrofurano code
DIV_ENGINE_VERSION = 260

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


def isBlank(string: str) -> bool:
    for c in string:
        if c != '.':
            return False
    return True


class Cell(StrEnum):
    """Which field to write"""
    NOTE = auto()
    INSTRUMENT = auto()
    VOLUME = auto()
    EFFECT = auto()


def formatEffect(effectName: int, effectParameter: int):
    # Both hex, capital letters
    return f"{effectName:02X}{effectParameter:02X}"


def blankChannel() -> dict[Cell, str | None | list[str]]:
    return {
        Cell.NOTE: None,
        Cell.INSTRUMENT: None,
        Cell.VOLUME: None,
        Cell.EFFECT: [],
    }


class FurnaceLine():
    def __init__(self, channels: int):
        assert channels > 0
        self.channels = [blankChannel() for _ in range(channels)]

    def __getitem__(self, key) -> dict[Cell, None]:
        return self.channels[key]

    def get(self, ch: int, cell: Cell) -> str | None:
        # Don't use this for effects
        return self[ch][cell]

    def getEffects(self, ch: int) -> list[str]:
        effectsChannel = self.channels[ch][Cell.EFFECT]
        assert isinstance(effectsChannel, list)
        return effectsChannel

    def set(self, ch: int, cell: Cell, newCellValue: str):
        """Please use this method instead of setting properties directly."""
        match cell:
            case Cell.NOTE:
                assert len(newCellValue) == 3
            case Cell.INSTRUMENT:
                assert len(newCellValue) == 2
            case Cell.VOLUME:
                assert len(newCellValue) == 2
            case Cell.EFFECT:
                self.addEffect(ch, newCellValue)
                return

        self[ch][cell] = newCellValue

    def effectTypeExistsInRow(self, ch: int, effect: str) -> int:
        effectsChannel = self.getEffects(ch)
        for slot, existing in enumerate(effectsChannel):
            if existing[0:2] == effect[0:2]:
                return slot
        return -1

    def removeEffectSlot(self, ch: int, slot: int):
        # Find an effect and remove it.
        effectsChannel = self.getEffects(ch)
        effectsChannel.pop(slot)

    def addEffect(self, ch: int, newEffectValue: str) -> bool:
        # Effects can accumulate so column count gets decided at runtime.
        assert len(newEffectValue) == 4
        effectsChannel = self.getEffects(ch)

        slot = self.effectTypeExistsInRow(ch, newEffectValue)
        if newEffectValue in effectsChannel:
            return False
        elif slot > -1:
            effectsChannel[slot] = newEffectValue
            return True
        else:
            effectsChannel.append(newEffectValue)
            # Technically this could break stuff if the effects count goes over 8
            # But this shouldn't happen for actual VGM files... I think.
            return True

    def get_string(self, effectColumns: list[int]) -> str:
        # passes in effectColumns from context cuz the line doesn't know how many there are by itself
        output = ""
        for ch, channel in enumerate(self.channels):
            note = channel[Cell.NOTE] or BLANK_NOTE
            inst = channel[Cell.INSTRUMENT] or ".."
            vol = channel[Cell.VOLUME] or ".."

            effects = self.getEffects(ch)
            padded = effects + ["...."] * (effectColumns[ch] - len(effects))
            output += f"{note}{inst}{vol}{''.join(padded)}|"

        return output

    def debug_string(self) -> str:
        return self.get_string(self.effectCounts())

    def is_unchanged(self) -> bool:
        return all(channel == blankChannel() for channel in self.channels)

    def effectCounts(self) -> list[int]:
        return [len(self.getEffects(i)) for i in range(len(self.channels))]


def hzToNoteName(hz) -> tuple[str, int]:
    # TODO: bruh this totally throws out the fine pitch, we gotta add that somewhere
    if hz > 0:
        # semitones relative to A4
        exactSemitones = 12 * (math.log(hz / 440) / math.log(2))
        rawNoteValue: int = round(exactSemitones)
        rawDetune: float = exactSemitones - rawNoteValue  # -0.5 .. +0.5 semitones
        furnaceDetune: int = min(0xFF, round(0x80 + 0x7F * rawDetune))
        noteIndex = rawNoteValue + 46 # Furnace uses a weird way of storing octaves, this should be correct
        noteIndex = max(noteIndex, 1)
        noteIndex = min(noteIndex, len(NOTE_NAMES))
        return NOTE_NAMES[noteIndex - 1], furnaceDetune

    return BLANK_NOTE, 0  # blank initialized state


def patternHeader(patternIndex: int):
    return f"[Pattern{(hex(0x100 + patternIndex)[-2:]).upper()}]"
