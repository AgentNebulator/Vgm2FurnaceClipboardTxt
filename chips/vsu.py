from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip, bit
from furnacefiles import Wavetable
from furnacehelper import hzToNoteName

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

VSU_FURNACE_CLOCK = 5_000_000   # see Furnace source code vb.cpp:638, it's hardcoded


def freqToNote(F) -> tuple[str, int]:
    # the last channel is intentionally not a special case, which matches Furnace but not Mednafen (vsu.c:170-173)
    period = 2048 - F
    base = VSU_FURNACE_CLOCK / (16 * period)
    return hzToNoteName(base)


def noteShouldDeactivate(intervalControl: int, lastSamplePos: int, thisSamplePos: int) -> bool:
    if not bit(intervalControl, 5):  # mode on
        return False
    if lastSamplePos == -1:  # active note
        return False
    if (thisSamplePos - lastSamplePos) == 0:  # same sample
        return False

    # VGM side: "VGMs run with a rate of 44100 samples per second."
    # VSU side: "The value plus 1 represents time in units of ≈ 3.84 ms."

    # 1/44100 ~= 0.000022676 seconds per sample
    # 0.000022676 * 1000 ~= 0.022675737 ms per sample
    # 3.84 ms / 0.022675737 ms ~= 169.344 samples per time unit

    intervalTime = (intervalControl & 0b0001_1111) + 1
    intervalSamples = intervalTime * 169.344

    return (thisSamplePos - lastSamplePos) > intervalSamples


class VSU(Chip):
    NAME = "VSU"  # aka Virtual Boy Sound Unit. This is the name in the source code of the apps we use
    FURNACE_CHIP_ID = 0x9C

    WAVETABLE_OUTPUT = True

    # center panning full volume, noise mode off
    CHIP_FURNACE_DEFAULT_EFFECTS = {"08FF", "1100", "1200"}

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 6)

        self.frequency: list[int] = [0] * self.CHANNELS
        self.intervalControl: list[int] = [0] * self.CHANNELS
        self.leftLevel: list[int] = [0] * self.CHANNELS
        self.rightLevel: list[int] = [0] * self.CHANNELS
        self.envelope: list[int] = [0] * self.CHANNELS
        self.envelopeControl: list[int] = [0] * self.CHANNELS
        self.ramAddress: list[int] = [0] * self.CHANNELS
        self.waveData: list[list[int]] = [[0] * 32 for _ in range(5)]
        self.sweepControl: int = 0
        self.modData: list[int] = [0] * 32

        # sloppily pasted in from HuC, unsure if all necessary
        self.pendingNote: list[bool] = [False] * self.CHANNELS
        self.pendingNoteOff: list[bool] = [False] * self.CHANNELS
        self.lastNote: list[str | None] = [None] * self.CHANNELS
        self.legatoOn: list[bool] = [False] * self.CHANNELS
        self.keyedOnThisRow: list[bool] = [False] * self.CHANNELS

        self.lastNoteSamplePos: list[int] = [-1] * self.CHANNELS # covers interval counting

        self.modWavePending = False

        if self.CLOCK_SPEED != VSU_FURNACE_CLOCK:
            # TODO couldn't we just do this in the fur writer
            # I have no idea if this can actually happen but putting a warning just in case
            print(
                f"Warning: VSU clock is {self.CLOCK_SPEED}, but Furnace uses "
                f"{VSU_FURNACE_CLOCK} by default; set a custom clock in the Chip Manager "
                f"or the pitch will be inaccurate.\n")

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = (operands[0] << 8) | operands[1]
        data = operands[2]

        dual: bool = False

        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)

        A: int = (register & 0x7FFF) * 4  # VSU_WRITE format
        V = data

        ctx.debug.write(f"A: {hex(A)}, \n")

        if A > 0x7FF:
            ctx.debug.write(
                f"VSU write outside the 2 KiB window: word {register & 0x7FFF:04X}\n")
        A &= 0x7FF  # the chip only decodes 11 address bits, so higher writes mirror
        ctx.debug.write(f"reg: {hex(((A >> 2) & 0xF))} \n")

        # https://github.com/vgmrips/vgmplay-legacy/blob/master/VGMPlay/chips/vsu.c
        # Removed variables that only exist to do stuff that Furnace does for us:
        # counter effects, effFreq, etc

        # INCREDIBLE DOCUMENTATION: http://perfectkiosk.net/stsvb.html#vsu_overview

        if A < 0x280:
            self.waveData[A >> 7][(A >> 2) & 0x1F] = V & 0x3F
        elif A < 0x400:
            self.modData[(A >> 2) & 0x1F] = V
            self.modWavePending = True
        elif A < 0x600:
            ch: int = (A >> 6) & 0xF

            if ch > 5:
                if A == 0x580 and (V & 1):
                    ctx.debug.write("all channels off\n")
                    for i in range(self.CHANNELS):
                        if bit(self.intervalControl[i], 7):
                            self.pendingNoteOff[i] = True
                            self.lastNote[i] = None
                            self.lastNoteSamplePos[i] = -1
                        self.intervalControl[i] &= ~0x80
            else:
                ctx.debug.write(f"channel {ch}\n")

                match ((A >> 2) & 0xF):
                    case 0x0:
                        oldControl = self.intervalControl[ch]
                        # unnecessary bit, undefined behavior
                        newControl = V & ~0x40

                        ctx.debug.write(
                            f"interval controls: {oldControl} {newControl}\n")

                        # bit 7 (top bit) specifies whether sound output is on
                        if bit(newControl, 7):
                            # hardware actually doesnt check that its off to on
                            # its literally just any write with it on
                            self.lastNote[ch] = None
                            self.pendingNote[ch] = True
                            self.keyedOnThisRow[ch] = True
                            self.lastNoteSamplePos[ch] = ctx.samplePosition
                        elif bit(oldControl, 7) and not bit(newControl, 7):  # on to off
                            if not self.pendingNote[ch]:
                                self.pendingNoteOff[ch] = True
                                self.lastNoteSamplePos[ch] = -1
                            self.lastNote[ch] = None

                        if bit(newControl, 5):
                            ctx.debug.write("Auto mode enabled.\n")

                        self.intervalControl[ch] = newControl

                    case 0x1:  # panning
                        ctx.debug.write("panning\n")
                        self.leftLevel[ch] = (V >> 4) & 0xF
                        self.rightLevel[ch] = (V >> 0) & 0xF
                        self.writeEffect(ch, 0x08, V, ctx)

                    case 0x2:  # frequency low nibble
                        ctx.debug.write("frequency low\n")
                        self.frequency[ch] &= 0xFF00
                        self.frequency[ch] |= V << 0
                        self.pendingNote[ch] = True

                    case 0x3:  # frequency high nibble
                        ctx.debug.write("frequency high\n")
                        self.frequency[ch] &= 0x00FF
                        self.frequency[ch] |= (V & 0x7) << 8
                        self.pendingNote[ch] = True

                    case 0x4:  # envelope control low nibble
                        ctx.debug.write("envelope control low\n")
                        self.envelopeControl[ch] &= 0xFF00   # clear lower half
                        self.envelopeControl[ch] |= V << 0
                        self.envelope[ch] = (V >> 4) & 0xF
                        self.updateVolume(ch, ctx)
                        self.updateEnvelope(ch, ctx)

                    case 0x5:  # envelope control high nibble
                        ctx.debug.write("envelope control high\n")
                        self.envelopeControl[ch] &= 0x00FF
                        if ch == 4 or ch == 5:
                            self.envelopeControl[ch] |= (V & 0x73) << 8
                            if ch == 5:
                                self.writeEffect(
                                    ch, 0x11, (self.envelopeControl[ch] >> 12) & 7, ctx)
                        else:
                            self.envelopeControl[ch] |= (V & 0x03) << 8

                        self.updateEnvelope(ch, ctx)

                    case 0x6:  # wave select
                        ctx.debug.write("wave select\n")
                        self.ramAddress[ch] = V & 0xF
                        self.writeEffect(ch, 0x10, self.ramAddress[ch], ctx)

                    case 0x7:  # sweep
                        ctx.debug.write("sweep\n")
                        if ch == 4:  # only the fifth channel has sweep
                            self.sweepControl = V
                            self.updateSweepMod(ctx)
                    case _:
                        ctx.debug.write(
                            f"VSU write to unmapped address {A:04X}\n")

        ctx.debug.write(str(self.pendingNote)+"\n")

    def flushRow(self, ctx: ContextManager):
        ctx.debug.write("Flushing row\n")
        ctx.debug.write(str(self.pendingNote)+"\n")
        ctx.debug.write("freqs "+str(self.frequency)+"\n")

        for ch in range(self.CHANNELS):
            # interval control auto mode - resolve chip's state
            if noteShouldDeactivate(
                    self.intervalControl[ch],
                    self.lastNoteSamplePos[ch],
                    ctx.samplePosition
            ):
                self.writeNoteOff(ch, ctx)
                # hardware clears the enable bit (src: Mednafen vsu.c:381)
                self.intervalControl[ch] &= ~0x80
                self.lastNote[ch] = None
                self.lastNoteSamplePos[ch] = -1

            if self.pendingNote[ch] and bit(self.intervalControl[ch], 7):
                noteName, detune = freqToNote(self.frequency[ch])
                # decide the note before touching legato, so EAxx isn't spent
                # on a note that get de-duped away
                self.applyDetune(ch, detune, ctx)
                if noteName != self.lastNote[ch]:
                    wantLegato = not self.keyedOnThisRow[ch]
                    if wantLegato != self.legatoOn[ch]:
                        self.legatoOn[ch] = wantLegato
                        # self.writeEffect(ch, 0xEA, int(wantLegato), ctx) this breaks stuff i think i did it wrong
                    self.lastNote[ch] = noteName
                    self.writeNote(ch, noteName, ctx)
            elif self.pendingNoteOff[ch]:
                self.writeNoteOff(ch, ctx)
            self.pendingNote[ch] = False
            self.pendingNoteOff[ch] = False
            self.keyedOnThisRow[ch] = False



        # Print the modwave as an effect
        if self.modWavePending:
            self.modWavePending = False
            # index 5, after the five wave tables
            self.writeEffect(4, 0x15, 5, ctx)

    def updateSweepMod(self, ctx: ContextManager):
        envHigh = self.envelopeControl[4] >> 8
        if envHigh & 0x10:                      # mod
            x = 1 | (2 if envHigh & 0x20 else 0)
            self.writeEffect(4, 0x14, (x << 4) | (
                (self.sweepControl >> 4) & 0xF), ctx)
        else:                                   # sweep
            self.writeEffect(4, 0x13, self.sweepControl, ctx)

    def updateVolume(self, ch: int, ctx):
        self.writeVolume(ch, self.envelope[ch], ctx)

    def updateEnvelope(self, ch: int, ctx):
        setupEnvByte = (((self.envelopeControl[ch] >> 8) & 3) << 4) | (
            self.envelopeControl[ch] & 0xF)
        self.writeEffect(ch, 0x12, setupEnvByte, ctx)

    def finishUp(self, ctx: ContextManager):
        # add waves we wrote
        waves = [Wavetable(list(samples), 63, f"{self.NAME} wave {index}")
                 for index, samples in enumerate(self.waveData)]
        # add ModData wave
        waves.append(Wavetable([(v + 128) & 0xFF for v in self.modData], 255,
                               f"{self.NAME} mod table"))
        self.write_wavetable_files(waves, ctx)
