# - .vgm to furnace tracker clipboard converter
# - copyleft nitrofurano, aug'22
# - python adaptation by agentnebulator and faces in the clouds (telescopeman)
# -------------------------------

import argparse
import os

from vgmtables import COMMAND_TO_CHIP, vgmOperandCount
from context import ContextManager


def parseArguments():
    parser = argparse.ArgumentParser(
        description="Convert a VGM or VGZ file into Furnace pattern-clipboard text.")
    parser.add_argument("input",
                        help="Path to the .vgm or .vgz file.")
    parser.add_argument("-o", "--output",
                        help="Where to write the clipboard (and debug) text "
                             "(default: the input path with .txt appended).")
    parser.add_argument("--pal", action="store_true",
                        help="50 Hz timing, 882 samples per row (default: NTSC 60 Hz, 735)")
    parser.add_argument("--debug", action="store_true",
                        help="Also write a trace of every chip write and row boundary in a separate file.")
    parser.add_argument("--samples-per-row", type=int,
                        help="Samples to store per row. If a song has crazy arpeggios you may want it to be smaller (default 882 or 735 with pal)")
    parser.add_argument("--prefer-files", action="store_true",
                        help="For chips which create .fui instruments, instead of adding a Furnace effect when a parameter changes, create a new instrument file. If your VGM switches instruments often, this is probably preferable.")
    return parser.parse_args()


def main():
    arguments = parseArguments()

    if arguments.samples_per_row is not None:
        SAMPLES_PER_ROW = arguments.samples_per_row  # Custom samples per row
    elif arguments.pal:
        SAMPLES_PER_ROW = 882  # PAL 50 Hz
    else:
        SAMPLES_PER_ROW = 735  # NTSC 60 Hz

    if SAMPLES_PER_ROW <= 0:
        raise SystemExit(
            f"Samples per row must be a positive number!"
            f" (input was {SAMPLES_PER_ROW}) "
        )

    debug: bool = arguments.debug
    preferFiles: bool = arguments.prefer_files

    inputPath = arguments.input
    outputPath: str = arguments.output or (inputPath + ".txt")
    debugPath: str = os.path.splitext(outputPath)[0] + "_debug.txt"
    if not debug:
        debugPath = ""

    instDir: str = os.path.splitext(outputPath)[0] + "_instruments"

    context = ContextManager(inputPath, outputPath,
                             debugPath, instDir, preferFiles)

    # skip to values
    context.input.seek(0)
    context.input.read(context.headerSize)  # skip over the header

    context.output.write("--- List of chips ---\n")
    for chipName, chip in context.chips.items():
        context.output.write(
            f"{chipName}{
                " (x2)" if chip.DUAL else ""
            }, clock speed {chip.CLOCK_SPEED / 1000000.0}\n"
        )

    context.output.write("------\n")

    samplePosition: int = 0
    nextRowSample: int = 0  # This was 300 in the original code, idk why

    while True:
        # TODO: Split this into two loops, one for making a collection of FurnaceLines,
        #  the second to actually print them. This will enable multi-column effects!
        #  (If I understand this correctly, this also makes ext 3ch mode viable on YM2203.)

        context.debug.write("---\n")

        commandBytes: bytes = context.input.read(1)

        if commandBytes == b"":  # If the file ended, we're done.
            break

        command: int = int.from_bytes(commandBytes, "little")

        # PyCharm is yelling at me that "Unresolved attribute reference 'write' for class 'bool'" idk why lol
        context.debug.write(f"Processing command {hex(command)}.\n")

        # operand number exceptions
        if command == 0x66:
            # "end of sound data"
            context.debug.write("-=- VGM end of file -=-\n")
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
            # Wait n samples, n can range from 0 to 65535.
            # Longer pauses are represented by multiple wait commands.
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
            context.endRow()
            nextRowSample += SAMPLES_PER_ROW

        relevantChip = COMMAND_TO_CHIP.get(command)
        if relevantChip in context.chips:
            # call that chip's command function
            context.chips[relevantChip].parse_command(
                command, operands, context)

    context.endRow()  # one last time just in case

    if context.totalSamples and samplePosition != context.totalSamples:
        warning = f"WARNING Frame count mismatch ({samplePosition} frames counted vs. {
            context.totalSamples} total samples expected)"
        print(warning)
        context.debug.write(f"{warning}\n")

    totalCollisions = sum(context.collisions.values())
    if totalCollisions:
        print(f"{totalCollisions} writes collided and weren't included in the transcription.\nSpecifically:")
        for key, value in context.collisions.items():
            print(key, value)
        print("If this is noticeable in playback, try a smaller --samples-per-row,\n"
              "or inspect the debug log to find the specific things to add in yourself.")
        # This includes detune so idk

    effectColumns = context.render()
    wide = [(ch, n) for ch, n in enumerate(effectColumns) if n > 1]
    if wide:
        print("Before pasting, set these channels' effect columns in Furnace, "
              "otherwise they won't paste in properly:")
        for ch, n in wide:
            print(f"  channel {ch}: {n}")
    context.close()


if __name__ == "__main__":
    main()
