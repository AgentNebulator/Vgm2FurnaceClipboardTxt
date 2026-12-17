import math
from enum import StrEnum, auto

# Documentation: https://github.com/tildearrow/furnace/blob/640c70db8f2b64b90b630b142c2ecc52aaa9f8ea/papers/clipboard-format.md?plain=1#L4


# Maximum pattern size in Furnace
PATTERN_SIZE: int = 256

# This was originally 103 in the nitrofurano code
DIV_ENGINE_VERSION = 260

# Define constants
CLIPBOARD_STRING: str = f"org.tildearrow.furnace - Pattern Data ({DIV_ENGINE_VERSION})"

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


class FurnaceLine():
    def __init__(self, channels: int):
        self.template = {
            Cell.NOTE: None,
            Cell.INSTRUMENT: None,
            Cell.VOLUME: None,
            Cell.EFFECT: None,
        }

        self.channels = [self.template.copy() for _ in range(channels)]

    def __getitem__(self, key) -> dict[Cell, None]:
        return self.channels[key]

    def get(self, ch: int, cell: Cell) -> str | None:
        return self[ch][cell]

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
                assert len(newCellValue) == 4

        self[ch][cell] = newCellValue

    def get_string(self) -> str:
        output = ""
        for channel in self.channels:
            note = channel[Cell.NOTE] or BLANK_NOTE
            inst = channel[Cell.INSTRUMENT] or ".."
            vol = channel[Cell.VOLUME] or ".."
            effect = channel[Cell.EFFECT] or "...."

            output += f"{note}{inst}{vol}{effect}|"

        return output

    def is_unchanged(self) -> bool:
        return all(channel == self.template for channel in self.channels)


def hzToNoteName(hz) -> tuple[str, int]:
    # TODO: bruh this totally throws out the fine pitch, we gotta add that somewhere
    if hz > 0:
        # semitones relative to A4
        exactSemitones = 12 * (math.log(hz / 440) / math.log(2))
        rawNoteValue: int = round(exactSemitones)
        rawDetune: float = exactSemitones - rawNoteValue  # -0.5 .. +0.5 semitones
        furnaceDetune: int = min(0xFF, round(0x80 + 0x7F * rawDetune))
        noteIndex = rawNoteValue + 58  # shift so index 1 == C-0; A-4 lands on 58
        noteIndex = max(noteIndex, 1)
        noteIndex = min(noteIndex, len(NOTE_NAMES))
        return NOTE_NAMES[noteIndex - 1], furnaceDetune

    return BLANK_NOTE, 0  # blank initialized state


def patternHeader(patternIndex: int):
    return f"[Pattern{(hex(0x100 + patternIndex)[-2:]).upper()}]"
