import math

# Maximum pattern size in Furnace
PATTERN_SIZE: int = 256

# Define constants
clipboardString: str = "org.tildearrow.furnace - Pattern Data (103)"
channelTextTemplate: str = "...........|"

# Furnace note names
NOTE_NAMES = [f"{n}{o}" for o in range(0, 10)
              for n in ("C-", "C#", "D-", "D#", "E-", "F-", "F#", "G-", "G#", "A-", "A#", "B-")]

# I don't know what this does.
# Preserved from the original nitrofurano code just in case.
WEIRD_LINE = "---------8<----------------------------------------------\n"

def hzToNoteName(hz) -> str:
    if hz > 0:
        rawNoteValue = round(12 * (math.log(hz / 440) / math.log(2)))  # semitones relative to A4
        noteIndex = rawNoteValue + 58  # shift so index 1 == C-0; A-4 lands on 58
        noteIndex = max(noteIndex, 1)
        noteIndex = min(noteIndex, len(NOTE_NAMES))
        return NOTE_NAMES[noteIndex - 1]

    return "..."  # blank initialized state

def patternHeader(patternIndex: int):
    return f"[Pattern{(hex(0x100 + patternIndex)[-2:]).upper()}]"