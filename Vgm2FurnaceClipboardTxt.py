# - .vgm to furnace tracker clipboard converter
# - copyleft nitrofurano, aug'22
# - python adaptation, vgz support and TN comments by agentnebulator
# - further adaptation and T2N comments by faces in the clouds (telescopeman)
# -------------------------------

import argparse
import os
import math

try:
    import gzip
except ImportError:
    gzip = None

# big table definitions and stuff
CHIP_CLOCKS = {
    0x0C: 'PSG',      0x10: 'YM2413',   0x2C: 'YM2612',   0x30: 'YM2151',
    0x38: 'SegaPCM',  0x40: 'RF5C68',   0x44: 'YM2203',   0x48: 'YM2608',
    0x4C: 'YM2610',   0x50: 'YM3812',   0x54: 'YM3526',   0x58: 'Y8950',
    0x5C: 'YMF262',   0x60: 'YMF278B',  0x64: 'YMF271',   0x68: 'YMZ280B',
    0x6C: 'RF5C164',  0x70: 'PWM',      0x74: 'AY8910',   0x80: 'GBDMG',
    0x84: 'NESAPU',   0x88: 'MultiPCM', 0x8C: 'UPD7759',  0x90: 'OKIM6258',
    0x98: 'OKIM6295', 0x9C: 'K051649',  0xA0: 'K054539',  0xA4: 'HuC6280',
    0xA8: 'C140',     0xAC: 'K053260',  0xB0: 'Pokey',    0xB4: 'QSound',
    0xB8: 'SCSP',     0xC0: 'WSwan',    0xC4: 'VSU',      0xC8: 'SAA1099',
    0xCC: 'ES5503',   0xD0: 'ES5506',   0xD8: 'X1_010',   0xDC: 'C352',
    0xE0: 'GA20',     0xE4: 'Mikey',    0xE8: 'K007232',  0xEC: 'K005289',
    0xF0: 'OKIM5205', 0xF4: 'OKIM5232', 0xF8: 'BSMT2000', 0xFC: 'ICS2115',
}

# Commands to ignore if we're not dealing with a specific chip
CHIP_SPECIFIC_COMMANDS = {
    'PSG':      [0x50, 0x4F, 0x30, 0x3F],
    'YM2413':   [0x51, 0xA1],
    'YM2612':   [0x52, 0x53, 0xA2, 0xA3, 0xE0] + list(range(0x80, 0x90)),
    'YM2151':   [0x54, 0xA4],
    'YM2203':   [0x55, 0xA5],
    'YM2608':   [0x56, 0x57, 0xA6, 0xA7],
    'YM2610':   [0x58, 0x59, 0xA8, 0xA9],
    'YM3812':   [0x5A, 0xAA],
    'YM3526':   [0x5B, 0xAB],
    'Y8950':    [0x5C, 0xAC],
    'YMZ280B':  [0x5D, 0xAD],
    'YMF262':   [0x5E, 0x5F, 0xAE, 0xAF],
    'YMF278B':  [0xD0],
    'YMF271':   [0xD1],
    'K051649':  [0xD2],
    'K054539':  [0xD3],
    'C140':     [0xD4],
    'ES5503':   [0xD5],
    'ES5506':   [0xBE, 0xD6],
    'RF5C68':   [0xB0, 0xC1],
    'RF5C164':  [0xB1, 0xC2],
    'PWM':      [0xB2],
    'GBDMG':    [0xB3],
    'NESAPU':   [0xB4],
    'MultiPCM': [0xB5, 0xC3],
    'UPD7759':  [0xB6],
    'OKIM6258': [0xB7],
    'OKIM6295': [0xB8],
    'HuC6280':  [0xB9],
    'K053260':  [0xBA],
    'Pokey':    [0xBB],
    'WSwan':    [0xBC, 0xC6],
    'SAA1099':  [0xBD],
    'GA20':     [0xBF],
    'SegaPCM':  [0xC0],
    'QSound':   [0xC4],
    'SCSP':     [0xC5],
    'VSU':      [0xC7],
    'X1_010':   [0xC8],
    'BSMT2000': [0xC9],
    'C352':     [0xE1],
    'AY8910':   [0xA0, 0x31],
    'Mikey':    [0x40],
    'K007232':  [0x41],
    'K005289':  [0x42],
    'OKIM5232': [0x43],
    'ICS2115':  [0x44],
    'OKIM5205': [0x32],
}

# Maximum pattern size in Furnace
PATTERN_SIZE: int = 256

# Define constants
clipboardString: str = "org.tildearrow.furnace - Pattern Data (103)"
lineTextTemplate: str = "...........|" * 6

psgFrequency = [0, 0, 0]          # indexed by SSG channel 0-2
psgVolume = [0, 0, 0]
fnumLow = [0, 0, 0]               # indexed by FM channel 0-2
fnumHigh = [0, 0, 0]
fmBlock = [0, 0, 0]
fnumFull = [0, 0, 0]

NOTE_NAMES = [f"{n}{o}" for o in range(1, 8)
                  for n in ("C-", "C#", "D-", "D#", "E-", "F-", "F#", "G-", "G#", "A-", "A#", "B-")]

def hzToNoteName(hz) -> str:
    if hz > 0:
        rawNoteValue = round(12 * (math.log(hz / 440) / math.log(2)))  # semitones relative to A4
        noteIndex = rawNoteValue + 46  # semitones starting from C-1, so can index into the table
        noteIndex = max(noteIndex, 1)
        noteIndex = min(noteIndex, len(NOTE_NAMES))
        return NOTE_NAMES[noteIndex - 1]

    return "..."  # blank initialized state



# Functions that get Hz from the bytes
def ssgHz(period, clock, divider=32):
    return 0 if period < 1 else clock / (divider * period)

def opnHz(fnum, block, clock):
    return fnum * (2 ** block) * (clock / 144) / (2 ** 20)

def vgmOperandCount(command) -> int:
    # How many bytes follow a command
    if command in (0x62, 0x63, 0x66) or 0x70 <= command <= 0x7F or 0x80 <= command <= 0x8F:
        return 0
    if 0x30 <= command <= 0x3F or command in (0x4F, 0x50, 0x94):
        return 1
    if command == 0x61 or 0x40 <= command <= 0x4E or 0x51 <= command <= 0x5F or 0xA0 <= command <= 0xBF:
        return 2
    if 0xC0 <= command <= 0xDF:
        return 3
    if command in (0x90, 0x91, 0x95) or 0xE0 <= command <= 0xFF:
        return 4
    if command == 0x92:
        return 5
    if command == 0x93:
        return 10
    if command == 0x68:
        return 11
    return 0

def parseArguments():
    parser = argparse.ArgumentParser(
        description="Convert a VGM or VGZ file into Furnace pattern-clipboard text.")
    parser.add_argument("input",
                        help="path to the .vgm or .vgz file")
    parser.add_argument("-o", "--output",
                        help="where to write the clipboard (and debug) text "
                             "(default: the input path with .txt appended)")
    parser.add_argument("--pal", action="store_true",
                        help="50 Hz timing, 882 samples per row (default: NTSC 60 Hz, 735)")
    parser.add_argument("--debug", action="store_true",
                        help="also write a trace of every chip write and row boundary in a separate file")
    return parser.parse_args()

def main():
    arguments = parseArguments()
    inputFilename = arguments.input

    # AgentNebulator added vgz support
    # This ensures gzip is present
    if not gzip and inputFilename.endswith(".vgz"):
        raise SystemExit("Your Python environment does not have gzip. "
                         "Decompress the .vgz file to .vgm first and try again.")

    clipboardPath: str = arguments.output or (inputFilename + ".txt")
    debugPath: str = os.path.splitext(clipboardPath)[0] + "_debug.txt"

    USING_VGZ: bool = (gzip is not None) and inputFilename.endswith(".vgz")
    SAMPLES_PER_ROW: int = 882 if arguments.pal else 735  # PAL 50 Hz vs NTSC 60 Hz
    debug: bool = arguments.debug

    if USING_VGZ:
        assert gzip is not None
        inputFile = gzip.open(inputFilename)
    else:
        inputFile = open(inputFilename, "rb")

    headerValue = [0 for _ in range(256 + 1)]
    for i in range(256):
        headerValue[i] = int.from_bytes(inputFile.read(1), "little")

    inputFile.close()
    if bytes(headerValue[0:4]) != b"Vgm ":
        raise SystemExit(f"{inputFilename} is not a VGM file "
                         f"(it does not start with the magic bytes \"Vgm \").")

    # the header size is dependent on the version of the VGM
    rawDataOffset = int.from_bytes(headerValue[0x34:0x38], "little")
    dataOffset = 0x34 + rawDataOffset if rawDataOffset else 0x40
    headerSize: int = dataOffset

    extraOffset = int.from_bytes(headerValue[0xBC:0xC0], "little")
    headerEnd = min(dataOffset, 0xBC + extraOffset if extraOffset else dataOffset) # how far it's safe to read clock fields

    detectedChips = {}
    for chipOffset, chipName in CHIP_CLOCKS.items():
        if chipOffset + 4 > headerEnd:
            continue
        rawClock = int.from_bytes(headerValue[chipOffset:chipOffset+4], "little")
        isDualChip = bool(rawClock & 0x40000000)
        clock = rawClock & 0x3FFFFFFF
        if 1_000_000 <= clock <= 100_000_000:
            detectedChips[chipName] = clock

    CURRENTLY_HANDLED_CHIPS = {"YM2203"}
    unhandled = [c for c in detectedChips if c not in CURRENTLY_HANDLED_CHIPS]
    if unhandled:
        print("detected but not transcribed:", ", ".join(unhandled))

    totalSamples = (
        headerValue[0x18] + headerValue[0x19] * 256 + headerValue[0x1A] * 65536 + headerValue[0x1B] * 16777216
    )

    if USING_VGZ:
        assert gzip is not None
        inputFile = gzip.open(inputFilename)
    else:
        inputFile = open(inputFilename, "rb")

    outputFile = open(clipboardPath, "w")
    debugFile = open(debugPath, "w") if debug else open(os.devnull, "w")

    outputFile.write("---------8<----------------------------------------------\n") # idk what the point of this is
    outputFile.write("[Pattern00]\n")
    outputFile.write(" \n")

    outputFile.write(clipboardString+"\n")
    outputFile.write("0\n")

    # - the amount of header bytes depends on vgm format version
    for _ in range(headerSize):
        # - read offset byte first
        #q0 = int.from_bytes(inputFile.read(1), "little")
        # skip header
        inputFile.read(1)


    # TN: the loop will break when inputFile ends

    commandToChip = {item: k for k, v in CHIP_SPECIFIC_COMMANDS.items() for item in v}

    samplePosition: int = 0
    rowInPattern: int = 0
    patternIndex: int = 0
    nextRowSample: int = 300
    isRowChanged: bool = False
    lineTextCurrent: str = lineTextTemplate

    def writeCell(index, value):
        # Add note value (pitch or volume) to the current row at position "index", and mark "isRowChanged" to show that we changed the file
        nonlocal lineTextCurrent, isRowChanged
        preview = lineTextTemplate[:index] + value + lineTextTemplate[index + len(value):]
        lineTextCurrent = lineTextCurrent[:index] + value + lineTextCurrent[index + len(value):]
        debugFile.write(preview + "\n")
        isRowChanged = True

    while True:

        commandBytes: bytes = inputFile.read(1)

        if commandBytes == b"": # If the file ended, we're done.
            break

        command = int.from_bytes(commandBytes, "little")

        if command == 0x66:
            # "end of sound data"
            debugFile.write("--vgm-eof--\n")
            outputFile.write(" \n")
            break
        elif command == 0x67:
            # data block: 0x67 0x66 tt ss ss ss ss (payload)
            # Basically we can't handle this rn so skipping sorry
            inputFile.read(2)
            blockSize = int.from_bytes(inputFile.read(4), "little")
            remaining = blockSize
            while remaining > 0:
                # Make sure the block size isn't corrupt.
                chunk = inputFile.read(min(remaining, 1 << 20))
                if not chunk:
                    raise SystemExit(f"Corrupt data block: it claims {blockSize:,} bytes "
                                     f"but the file ends first.")
                remaining -= len(chunk)
            operands = b""
        else:
            operands = inputFile.read(vgmOperandCount(command))

        # - delays advance the sample counter
        if command == 0x61:
            # Two bytes "nn nn"
            # "Wait n samples, n can range from 0 to 65535 (approx 1.49 seconds).
            # Longer pauses than this are represented by multiple wait commands.""
            samplePosition += (operands[0] + (operands[1] * 256))
        elif command == 0x62:
            # "wait 735 samples (60th of a second), a shortcut for 0x61 0xdf 0x02"
            samplePosition += 735
        elif command == 0x63:
            # "wait 882 samples (50th of a second), a shortcut for 0x61 0x72 0x03"
            samplePosition += 882
        elif 0x70 <= command <= 0x7F:
            # "0x7n: wait n+1 samples, n can range from 0 to 15."
            samplePosition += ((command & 0x0F) + 1)
        elif 0x80 <= command <= 0x8F:
            # YM2612 DAC write + wait
            # "YM2612 port 0 address 2A write from the data bank, then wait n samples; n can range from 0 to 15.
            # Note that the wait is n, NOT n+1. See also command 0xE0."
            samplePosition += (command & 0x0F)


        # - updates frameout pulses
        while nextRowSample < samplePosition:

            # - creates a new pattern if we're done
            if rowInPattern > (PATTERN_SIZE - 1):
                outputFile.write(" \n")
                patternIndex += 1
                rowInPattern = 0
                # TN: make sure this is correct, original used right$()
                patternHeader: str = f"[Pattern{(hex(0x100 + patternIndex)[-2:]).upper()}]"
                outputFile.write(
                    "---------8<----------------------------------------------\n"
                )
                outputFile.write(patternHeader + "\n")
                outputFile.write("" + "\n")
                outputFile.write(clipboardString + "\n")
                outputFile.write("0\n")

            # - writes a pattern line in each frame
            if isRowChanged:
                debugFile.write("--frameout--\n")
                outputFile.write(lineTextCurrent+"\n")
                lineTextCurrent = lineTextTemplate
                isRowChanged = False
            else:
                debugFile.write("--frameout-unchanged--\n")
                outputFile.write(lineTextTemplate+"\n")

            nextRowSample += SAMPLES_PER_ROW
            rowInPattern += 1


        relevantChip = commandToChip.get(command)
        if relevantChip in detectedChips:
            relevantClock = detectedChips[relevantChip]

            match command:
                case 0x55:
                    # YM2203
                    # - token 0x55 gets registers and values to ym2203 output
                    # YM2203, write value dd to register aa
                    register = operands[0]
                    data = operands[1]

                    # -------------------------------------------------------------------------------
                    # - PSG frequency, channels 3 to 5 (registers 0x00-0x05)
                    if 0 <= register <= 5:
                        psgChannelIndex = register >> 1
                        if register % 2 == 0:                                   # - fine
                            psgFrequency[psgChannelIndex] = (psgFrequency[psgChannelIndex] & 0xF00) | data
                        else:                                                   # - coarse
                            psgFrequency[psgChannelIndex] = ((data * 256) & 0xF00) | (psgFrequency[psgChannelIndex] & 0x0FF)

                        hz = ssgHz(psgFrequency[psgChannelIndex], relevantClock)

                        writeCell(12 * (psgChannelIndex + 3),
                                  hzToNoteName(hz) + "00")

                    # -------------------------------------------------------------------------------
                    # - PSG volume, channels 3 to 5 (registers 0x08-0x0A)
                    elif 8 <= register <= 10:
                        psgChannelIndex = register - 8
                        psgVolume[psgChannelIndex] = data & 0x0F

                        writeCell(12 * (psgChannelIndex + 3) + 5,
                                (hex(0x100 + psgVolume[psgChannelIndex])[-2:]).upper())

                    # -------------------------------------------------------------------------------
                    # - FM frequency: 0xA0-0xA2 are F-Num low, 0xA4-0xA6 are F-Num high + block
                    elif register & 0xF8 == 0xA0 and (register & 0x03) <= 2:
                        fmChannelIndex = register & 0x03
                        if register & 0x04:
                            fnumHigh[fmChannelIndex] = data
                        else:
                            fnumLow[fmChannelIndex] = data
                            fnumFull[fmChannelIndex] = fnumLow[fmChannelIndex] + ((fnumHigh[fmChannelIndex] & 0x07) * 256)
                            fmBlock[fmChannelIndex] = (fnumHigh[fmChannelIndex] & 0x38) >> 3
                            hz = opnHz(fnumFull[fmChannelIndex], fmBlock[fmChannelIndex], relevantClock)
                            if hz > 0:
                                writeCell(12 * fmChannelIndex, hzToNoteName(hz) + "00")
            # -------------------------------------------------------------------------------
                case _:
                    pass

    if totalSamples and samplePosition != totalSamples:
        warning = f"WARNING Frame count mismatch ({samplePosition} frames counted vs. {totalSamples} total samples expected)"
        print(warning)
        debugFile.write(f"{warning}\n")

    inputFile.close()
    outputFile.close()
    debugFile.close()

if __name__ == "__main__":
    main()