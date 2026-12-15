# - .vgm to furnace tracker clipboard converter
# - copyleft nitrofurano, aug'22
# - python adaptation, vgz support and TN comments by agentnebulator
# - further adaptation and T2N comments by faces in the clouds (telescopeman)
# -------------------------------

import argparse
import os
from vgmtables import CHIP_CLOCKS, COMMAND_TO_CHIP, VGM_TO_FURNACE, vgmOperandCount
from furnacehelper import channelTextTemplate, clipboardString, PATTERN_SIZE, hzToNoteName, patternHeader, WEIRD_LINE

try:
    import gzip
except ImportError:
    gzip = None

# YM2203 stuff
psgFrequency = [0, 0, 0]        # indexed by SSG channel 0-2
psgVolume = [0, 0, 0]
fnumLow = [0, 0, 0]             # indexed by FM channel 0-2
fnumHigh = [0, 0, 0]
fmBlock = [0, 0, 0]
fnumFull = [0, 0, 0]

# Pokey stuff
pokeyFrequency = [0, 0, 0, 0]   # AUDF, indexed by Pokey channel 0-3
pokeyControl = [0, 0, 0, 0]     # AUDC: distortion, volume-only flag, volume
pokeyAudctl: int = 0            # clock select and channel-joining flags

CURRENTLY_HANDLED_CHIPS = {"YM2203", "Pokey"}

# Functions that get Hz from the bytes
def ssgHz(period, clock, divider=32):
    return 0 if period < 1 else clock / (divider * period)

def opnHz(fnum, block, clock):
    return fnum * (2 ** block) * (clock / 144) / (2 ** 20)

def pokeyHz(audioFrequency, clock, divider=28, offset=1):
    """Base 64 kHz mode. AUDCTL can change the divider (15 kHz) or the offset."""
    return (clock / divider) / (2 * (audioFrequency + offset))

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
    parser.add_argument("--samples-per-row",
                        help="Samples to do per row. If a song has crazy arpeggios you may want it to be smaller (default 882 or 735 with pal)")
    return parser.parse_args()

def main():
    global pokeyAudctl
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

    if arguments.samples_per_row is not None:
        SAMPLES_PER_ROW = arguments.samples_per_row
    else:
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

    # Scan to see what chips are in the VGM file.
    detectedChips = {}
    dualChips = []

    lineTextTemplate: str = ""
    for chipOffset, chipName in CHIP_CLOCKS.items():
        if chipOffset + 4 > headerEnd:
            continue
        rawClock = int.from_bytes(headerValue[chipOffset:chipOffset+4], "little")
        isDualChip = bool(rawClock & 0x40000000)
        # Might use this somewhere idk
        clock = rawClock & 0x3FFFFFFF
        if 1_000_000 <= clock <= 100_000_000:
            detectedChips[chipName] = clock
            if isDualChip:
                dualChips.append(chipName)

    for chip in dualChips:
        print(f"WARNING {chip} is a dual-chip. \n"
              f"Dual chips aren't supported yet, so only the first chip will be transcribed!")
    # one column per Furnace channel, chips laid out in a stable order
    channelColumn: dict[tuple[str, int], int] = {}
    nextColumn: int = 0
    worthContinuing: bool = False
    for chip in detectedChips.keys():

        furnaceChipInfo = VGM_TO_FURNACE.get(chip)
        if furnaceChipInfo is None:
            print(f"{chip} is not supported by Furnace! It will be skipped.")
            continue  # Furnace has no equivalent; it gets no columns
        else:
            worthContinuing = True
            furnaceEnum, furnaceId, channelCount = furnaceChipInfo
            for chipChannel in range(channelCount):
                channelColumn[(chip, chipChannel)] = nextColumn
                nextColumn += 1
            lineTextTemplate += channelTextTemplate * channelCount

    if not worthContinuing:
        raise SystemExit("None of these chips are supported by Furnace!")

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

    outputFile.write(WEIRD_LINE) # idk what the point of this is
    outputFile.write(f"{patternHeader(0)}\n")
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
    samplePosition: int = 0
    rowInPattern: int = 0
    patternIndex: int = 0
    nextRowSample: int = 0 # This was 300 in the original Nitrofurano code, idk why
    isRowChanged = False
    lineTextCurrent: str = lineTextTemplate

    rowNotes = {} # notes already written in a current row
    droppedNotes: int = 0 # notes collided

    def writeCell(index: int, value: str):
        # Add note value (pitch or volume) to the current row at position "index", and mark "isRowChanged" to show that we changed the file
        nonlocal lineTextCurrent, isRowChanged, droppedNotes
        column, field = divmod(index, 12)
        if field == 0:
            if rowNotes.get(column, value) != value:
                droppedNotes += 1  # overwriting a different note
            rowNotes[column] = value

        preview = lineTextTemplate[:index] + value + lineTextTemplate[index + len(value):]
        lineTextCurrent = lineTextCurrent[:index] + value + lineTextCurrent[index + len(value):]
        debugFile.write(preview + "\n")
        isRowChanged = True

    def emitPokeyNote(myPokeyChannel: int, myClock: int):
        """Pokey needs BOTH AUDF and AUDC before a pitch means anything, and songs
        write them in either order, so this is called on every write to either."""
        control = pokeyControl[myPokeyChannel]
        if (control & 0xA0) != 0xA0:
            return                          # noise not pitch
        if control & 0x10:
            return                          # just volume level (?)
        phz = pokeyHz(pokeyFrequency[myPokeyChannel], myClock)
        if phz > 0:
            writeCell(12 * channelColumn[("Pokey", myPokeyChannel)], hzToNoteName(phz) + "00")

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
                outputFile.write(WEIRD_LINE)
                outputFile.write(patternHeader(patternIndex) + "\n")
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

            rowNotes.clear()
            nextRowSample += SAMPLES_PER_ROW
            rowInPattern += 1


        relevantChip = COMMAND_TO_CHIP.get(command)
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

                        writeCell(12 * channelColumn[(relevantChip, psgChannelIndex + 3)],
                                  hzToNoteName(hz) + "00")

                    # -------------------------------------------------------------------------------
                    # - PSG volume, channels 3 to 5 (registers 0x08-0x0A)
                    elif 8 <= register <= 10:
                        psgChannelIndex = register - 8
                        psgVolume[psgChannelIndex] = data & 0x0F

                        writeCell(12 * channelColumn[(relevantChip, psgChannelIndex + 3)] + 5,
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
                                writeCell(12 * channelColumn[(relevantChip, fmChannelIndex)], hzToNoteName(hz) + "00")
                case 0xBB:
                    register = operands[0]
                    data = operands[1]

                    # - AUDF, one register per channel (0x00, 0x02, 0x04, 0x06)
                    if register in (0x00, 0x02, 0x04, 0x06):
                        pokeyChannel = register >> 1
                        pokeyFrequency[pokeyChannel] = data
                        emitPokeyNote(pokeyChannel, relevantClock)
                    # - AUDC, one register per channel (0x01, 0x03, 0x05, 0x07)
                    elif register in (0x01, 0x03, 0x05, 0x07):
                        pokeyChannel = register >> 1
                        pokeyControl[pokeyChannel] = data
                        emitPokeyNote(pokeyChannel, relevantClock)
                        writeCell(12 * channelColumn[("Pokey", pokeyChannel)] + 5,
                                  (hex(0x100 + (data & 0x0F))[-2:]).upper())
                    # - AUDCTL: clock select, 1.79 MHz channels, 16-bit channel pairs
                    elif register == 0x08:
                        pokeyAudctl = data
                        # Doesn't actually do anything yet.

            # -------------------------------------------------------------------------------
                case _:
                    pass

    if totalSamples and samplePosition != totalSamples:
        warning = f"WARNING Frame count mismatch ({samplePosition} frames counted vs. {totalSamples} total samples expected)"
        print(warning)
        debugFile.write(f"{warning}\n")

    if droppedNotes:
        print(f"{droppedNotes} notes collided and weren't included in the transcription."
              f"Try a smaller --samples-per-row.")

    inputFile.close()
    outputFile.close()
    debugFile.close()

if __name__ == "__main__":
    main()