# - .vgm to furnace tracker clipboard converter
# - copyleft nitrofurano, aug'22
# - python adaptation by agentnebulator and faces in the clouds (telescopeman)
# -------------------------------

import argparse
from vgmtables import COMMAND_TO_CHIP, vgmOperandCount, CHIP_NAME_ALIASES
from context import ContextManager
from furwriter import makeFurFile
from furnacehelper import Cell, FurnaceEffect


def parseArguments():
    parser = argparse.ArgumentParser(
        description="Convert a VGM or VGZ file into Furnace pattern-clipboard text.")
    parser.add_argument("input",
                        help="Path to the .vgm or .vgz file.")
    parser.add_argument("-o", "--output",
                        help="The path to write the output files to "
                             "(default: same directory and filename as the input).")
    parser.add_argument("--pal", action="store_true",
                        help="50 Hz timing, 882 samples per row (default: NTSC 60Hz, 735 samples).")
    parser.add_argument("--debug", action="store_true",
                        help="Also write a trace of every chip write and row boundary in a separate file.")
    parser.add_argument("--samples-per-row", type=int,
                        help="Samples to store per row. If a song has crazy arpeggios you may want it to be smaller (default 882, or 735 with pal).")
    parser.add_argument("--legacy", action="store_true",
                        help="Enable legacy clipboard writing mode. Use this if the .fur output is bugged.")
    # TODO: currently does nothing, commented out until instrument switching behavior is fixed

    # parser.add_argument("--prefer-files", action="store_true",
    #                     help="For chips which create .fui instruments, instead of adding a Furnace effect when a parameter changes, create a new instrument file. If your VGM switches instruments often, this is probably preferable.")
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
    isPal = arguments.pal
    isLegacy = arguments.legacy

    debugOn: bool = arguments.debug
    # preferFiles: bool = arguments.prefer_files

    inputPath = arguments.input
    baseOutputPath = arguments.output or inputPath
    baseOutputPath = baseOutputPath.removesuffix(".fur")
    clipboardPath: str = baseOutputPath + ".txt"
    debugPath: str = (baseOutputPath + "_debug.txt") if debugOn else ""

    assetDir: str = baseOutputPath + "_assets"
    furFilePath = baseOutputPath + ".fur"

    # TODO: maybe passing in this many variables indicates more stuff
    # should be processed directly inside ContextManager,
    # or maybe there's another solution
    context = ContextManager(
        inputPath, clipboardPath, debugPath,
        furFilePath, assetDir, isPal, isLegacy
    )

    # skip to values
    context.input.seek(0)
    context.input.read(context.headerSize)  # skip over the header

    if context.legacy:
        context.clipboardOutput.write("--- List of chips ---\n")
        for chipName, chip in context.chips.items():
            context.clipboardOutput.write(
                f"{chipName}{
                    " (x2)" if chip.DUAL else ""
                }, clock speed {chip.CLOCK_SPEED / 1000000.0}\n"
            )
            for key, flag in chip.flags.items():
                context.clipboardOutput.write(flag.legacyFallbackMessage)

        context.clipboardOutput.write("------\n")

    samplePosition: int = 0
    # prevents the first row from getting skipped
    nextRowSample: int = SAMPLES_PER_ROW

    while True:
        commandBytes: bytes = context.input.read(1)

        if commandBytes == b"":  # If the file ended, we're done.
            break

        command: int = int.from_bytes(commandBytes, "little")

        # operand number exceptions
        if command == 0x66:
            # "end of sound data"
            context.debug.write("-=- VGM end of file -=-\n")
            break
        elif command == 0x67:
            # data block: 0x67 0x66 tt ss ss ss ss (payload)
            context.input.read(1)  # 0x66 compatibility byte
            blockType = context.input.read(1)[0]
            blockSize = int.from_bytes(context.input.read(4), "little")
            payload = context.input.read(blockSize)
            if len(payload) < blockSize:
                raise SystemExit(
                    f"Corrupt data block: it claims {blockSize:,} bytes "
                    "but the file ends first.")
            for chip in context.chips.values():
                chip.parse_data_block(blockType, payload, context)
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

        context.samplePosition = samplePosition

        relevantChip = COMMAND_TO_CHIP.get(command)
        if relevantChip not in context.chips:
            relevantChip = CHIP_NAME_ALIASES.get(relevantChip)
        if relevantChip in context.chips:
            # call that chip's command function
            context.chips[relevantChip].parse_command(
                command, operands, context)

    context.endRow()  # one last time just in case

    # add stop song effect
    context.lines[-1].addEffect(0, FurnaceEffect("FF00"))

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
    if wide and context.legacy:
        print("Before pasting, set these channels' effect columns in Furnace, "
              "otherwise they won't paste in properly:")
        for ch, n in wide:
            print(f"  channel {ch}: {n}")
    for chip in context.chips.values():
        chip.finishUp(context)

    makeFurFile(effectColumns, context)
    print("Rendered file successfully!")

    context.close()


if __name__ == "__main__":
    main()
