# - .vgm to furnace tracker clipboard converter
# - copyleft nitrofurano, aug'22
# - python adaptation by agentnebulator and faces in the clouds (telescopeman)
# -------------------------------

import argparse
import os

from vgmtables import COMMAND_TO_CHIP, vgmOperandCount
from context import ContextManager
from furnacehelper import PATTERN_SIZE, hzToNoteName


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


# Functions that get Hz from the bytes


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

    if arguments.samples_per_row is not None:
        SAMPLES_PER_ROW = arguments.samples_per_row  # Custom samples per row
    elif arguments.pal:
        SAMPLES_PER_ROW = 735  # PAL 50 Hz
    else:
        SAMPLES_PER_ROW = 882  # NTSC 60 Hz

    debug: bool = arguments.debug

    inputPath = arguments.input
    outputPath: str = arguments.output or (inputPath + ".txt")
    debugPath: str = os.path.splitext(outputPath)[0] + "_debug.txt"
    if not debug:
        debugPath = ""

    context = ContextManager(inputPath, outputPath, debugPath)

    # skip to values
    context.input.seek(0)
    context.input.read(context.headerSize)  # skip over the header

    context.writeNewPattern(0)

    samplePosition: int = 0
    rowInPattern: int = 0
    patternIndex: int = 0
    nextRowSample: int = 0  # This was 300 in the original code, idk why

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
            context.writeCell(
                ("Pokey", myPokeyChannel), "note", hzToNoteName(phz)+"00"
            )

    while True:
        commandBytes: bytes = context.input.read(1)

        if commandBytes == b"":  # If the file ended, we're done.
            break

        command: int = int.from_bytes(commandBytes, "little")

        context.debug.write(f"Processing command {hex(command)}.\n")

        # operand number exceptions
        if command == 0x66:
            # "end of sound data"
            context.debug.write("--vgm-eof--\n")
            context.output.write(" \n")
            break
        elif command == 0x67:
            # data block: 0x67 0x66 tt ss ss ss ss (payload)
            # Basically we can't handle this rn so skipping sorry
            context.input.read(2)
            blockSize = int.from_bytes(context.input.read(4), "little")
            remaining = blockSize
            while remaining > 0:
                # Make sure the block size isn't corrupt.
                chunk = context.input.read(min(remaining, 1 << 20))
                if not chunk:
                    raise SystemExit(
                        f"Corrupt data block: it claims {blockSize:,} "
                        "bytes but the file ends first."
                    )
                remaining -= len(chunk)
            operands = b""
        else:
            operands = context.input.read(vgmOperandCount(command))
            # Skip the command

        # delays that advance the sample counter
        if command == 0x61:
            # Two bytes "nn nn"
            # "Wait n samples, n can range from 0 to 65535 (approx 1.49 seconds).
            # Longer pauses than this are represented by multiple wait commands.""
            samplePosition += ((operands[1] << 8) + operands[0])
        elif command == 0x62:
            # "wait 735 samples (60th of a second)"
            samplePosition += 735
        elif command == 0x63:
            # "wait 882 samples (50th of a second)"
            samplePosition += 882
        elif 0x70 <= command <= 0x7F:
            # "wait n+1 samples, n can range from 0 to 15."
            samplePosition += ((command & 0x0F) + 1)
        elif 0x80 <= command <= 0x8F:
            # YM2612 DAC write + wait n samples, 0-16
            samplePosition += (command & 0x0F)

        # Updates frame output
        while nextRowSample < samplePosition:

            # Creates a new pattern if needed
            if rowInPattern > (PATTERN_SIZE - 1):
                context.output.write(" \n")
                patternIndex += 1
                rowInPattern = 0
                context.writeNewPattern(patternIndex)

            if context.currentLine == context.lineTemplate:
                context.debug.write("Line written (unchanged).\n")
            else:
                context.debug.write("Line written.\n")

            context.output.write(context.currentLine+"\n")
            context.currentLine = context.lineTemplate

            context.rowNotes.clear()
            nextRowSample += SAMPLES_PER_ROW
            rowInPattern += 1

        relevantChip = COMMAND_TO_CHIP.get(command)
        if relevantChip in context.chips:
            relevantChip = context.chips[relevantChip]
            relevantChip.parse_command(command, operands, context)

            if command == 0xBB:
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
                    context.writeCell(
                        ("Pokey", pokeyChannel),
                        "volume",
                        (hex(0x100 + (data & 0x0F))[-2:]).upper()
                    )

                # - AUDCTL: clock select, 1.79 MHz channels, 16-bit channel pairs
                elif register == 0x08:
                    pokeyAudctl = data
                    # Doesn't actually do anything yet.

    if context.totalSamples and samplePosition != context.totalSamples:
        warning = f"WARNING Frame count mismatch ({samplePosition} frames counted vs. {
            context.totalSamples} total samples expected)"
        print(warning)
        context.debug.write(f"{warning}\n")

    if context.droppedNotes:
        print(f"{context.droppedNotes} notes collided and weren't included in the transcription. "
              f"Try a smaller --samples-per-row.")

    context.close()


if __name__ == "__main__":
    main()
