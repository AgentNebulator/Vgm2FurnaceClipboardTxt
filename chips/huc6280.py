from __future__ import annotations

import statistics
from typing import TYPE_CHECKING
from chips.base import Chip, bit, PCM_REFERENCE_NOTE
from furnacefiles import Wavetable, Instrument, SampleInstrument
from furnacehelper import NOTE_NAMES, hzToNoteName

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

def hucHz(frequency, clock) -> float:
    if frequency == 0:
        frequency = 0x1000

    return clock / (32 * frequency)

def hucNoiseHz(channel: Channel, clock) -> float:
    step = (channel.noiseControl & 0x1f) ^ 0x1f
    Hz = clock / (64 * step)
    return Hz

def noiseNoteIndex(noiseControl: int) -> int:
    # Can pass this into the Furnace notenames to get proper noise
    return (noiseControl & 0x1F) + 64

# Attentuation curve lookup table from MAME
SCALE_TAB = [0x00, 0x03, 0x05, 0x07, 0x09, 0x0B, 0x0D, 0x0F,
             0x10, 0x13, 0x15, 0x17, 0x19, 0x1B, 0x1D, 0x1F]

class Channel:

    def __init__(self, order):
        self.ORDER = order

        # all variables from MAME idk what they all do
        self.frequency = 0
        self.control = 0
        self.balance = 0
        self.waveform = [0] * 32
        self.index = 0
        self.noiseControl = 0

        # general helper variables
        self.pendingNote = False
        self.pendingNoteOff = False
        self.lastNote = None
        self.legatoOn = False  # what we last told Furnace
        self.keyedOnThisRow = False  # whether this row's note is a real attack

        # dda helper variables, for converting to samples
        self.ddaValues: list[int] = []          # the dda write burst being accumulated, raw 5-bit
        self.ddaStartLine = None                # line the burst began on
        self.ddaLastWrite: int | None = None    # ctx.samplePosition of the previous write
        self.ddaGaps: list[int] = []            # for deriving the rate
        self.ddaBursts: list[tuple] = []        # closed bursts: (line, values)

    def closeDDABurst(self):
        if not self.ddaValues:
            # nothing to close
            return
        self.ddaBursts.append((self.ddaStartLine, tuple(self.ddaValues)))
        self.ddaValues = []
        self.ddaStartLine = None
        self.ddaLastWrite = None

class HuC6280Instrument(Instrument):
    # Minimal DIV_INS_PCE instrument, just exists to cancel out PCM instruments

    TYPE = 5  # DIV_INS_PCE

    def displayName(self): return "Default PC Engine PSG"

    def features(self, ctx: ContextManager) -> list[tuple[bytes, bytearray]]:
        return []


DDA_GAP_SAMPLES = 735 # gap in writes before we consider it a separate sample

class HuC6280(Chip):
    NAME = "HuC6280"
    FURNACE_CHIP_ID = 0x05

    VOLUME_ZERO_IS_NOTE_OFF = False # bit 7 of 0x04 is the real key-off
    WAVETABLE_OUTPUT = True
    SAMPLE_OUTPUT = True

    CHIP_FURNACE_DEFAULT_EFFECTS = {"08FF", "1100"}  # center panning full volume, noise mode off

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 6)

        # I don't know if there are any genuine historical dual-HuC songs, but implementing
        # per-chip variables just in case.

        self.channelSelect: list[int] = [0] * self.CHIP_COUNT
        self.balance = [0] * self.CHIP_COUNT # global balance
        self.lfoFrequency = [0] * self.CHIP_COUNT
        self.lfoControl = [0] * self.CHIP_COUNT
        self.enabled = [0] * self.CHIP_COUNT

        self.wavetables: dict[tuple[int, ...], int] = {}
        self.myChannels: list[Channel] = [Channel(i) for i in range(self.CHANNELS)]

        self.was_global_balance_set = [False] * self.CHIP_COUNT

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0] & 0x7F
        data = operands[1]

        dual = bool(operands[0] & 0x80)

        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)

        # Bizarrely, channel selects 6 and 7 exist on hardware and in .VGM but aren't mixed.
        if self.channelSelect[dual] < self.BASE_CHANNELS:
            selectedChannel = self.myChannels[self.get_dual_offset(dual) + self.channelSelect[dual]]
        else:
            selectedChannel = None  # no valid channel
            if register in (0x02, 0x03, 0x04, 0x05, 0x06, 0x07):
                # if we were going to write to the invalid channel, nope out
                ctx.debug.write(f"Discarded write to invalid {self.variantName} channel {self.channelSelect[dual]} (data was {data}).\n")
                return


        match register:
            # frequencies, psg channels
            case 0x00:
                # channel select
                self.channelSelect[dual] = data & 0x07
            case 0x01:
                # global balance
                self.balance[dual] = data
                if data != 0xFF:
                    self.reportOnce(self.get_dual_offset(dual), "PCEGlobalBalance",
                                    f"Warning: Furnace doesn't support {self.variantName} "
                                    f"global balance settings other than the default 0xFF.", ctx)
                self.was_global_balance_set[dual] = True
            case 0x02:
                # channel frequency (LSB)
                # math is literally copied from mame
                assert selectedChannel is not None
                selectedChannel.frequency = (selectedChannel.frequency & 0x0f00) | data
                selectedChannel.pendingNote = True
            case 0x03:
                # channel frequency (MSB)
                assert selectedChannel is not None
                selectedChannel.frequency = (selectedChannel.frequency & 0x00ff) | ((data << 8) & 0x0f00)
                selectedChannel.pendingNote = True
            case 0x04:
                # channel control(key - on, DDA mode, volume)
                assert selectedChannel is not None

                if bit(selectedChannel.control, 6) and bit(~data, 6):
                    selectedChannel.index = 0
                    # DDA rewind, bit going from 1 to 0
                    selectedChannel.closeDDABurst()
                    # it exited dda mode so that's the end of this "sample"

                if bit(~selectedChannel.control, 7) and bit(data, 7):
                    # this is key on, bit going from 0 to 1
                    self.lastVolume[selectedChannel.ORDER] = None # re-emit on attack
                    selectedChannel.keyedOnThisRow = True
                    selectedChannel.lastNote = None
                    selectedChannel.pendingNote = True
                    self.writeEffect(selectedChannel.ORDER, 0x10, self.waveIndexFor(selectedChannel), ctx)
                elif bit(selectedChannel.control, 7) and bit(~data, 7):
                    # this is key off, bit going from 1 to 0
                    selectedChannel.closeDDABurst()
                    if not selectedChannel.pendingNote:
                        selectedChannel.pendingNoteOff = True
                    selectedChannel.lastNote = None

                selectedChannel.control = data

                # Cache channel enable flag
                self.enabled[dual] &= ~(1 << self.channelSelect[dual])
                self.enabled[dual] |= bit(data, 7) << self.channelSelect[dual]
            case 0x05:
                # channel balance
                selectedChannel.balance = data
            case 0x06:
                # channel waveform data

                assert selectedChannel is not None
                match selectedChannel.control & 0x40:
                    case 0x00: # Waveform
                        selectedChannel.waveform[selectedChannel.index & 0x1F] = data & 0x1F
                        if bit(~selectedChannel.control, 7):
                            # MAME comment: "wave pointer is increased at writing data when sound playback is off??"
                            selectedChannel.index = (selectedChannel.index + 1) & 0x1F
                        # Don't need to actually emit the effect until we get a key on, it's safely stored.
                    case 0x40: # Direct D/A
                        if not bit(selectedChannel.control, 7):
                            # channel is muted, DDA writes will not show up anywhere
                            return

                        dda = data & 0x1F
                        if selectedChannel.ddaLastWrite is None:
                            gap = None
                        else:
                            gap = ctx.samplePosition - selectedChannel.ddaLastWrite # how long since last

                        if selectedChannel.ddaValues and gap is not None and gap > DDA_GAP_SAMPLES:
                            selectedChannel.closeDDABurst()

                        if not selectedChannel.ddaValues:
                            selectedChannel.ddaStartLine = ctx.currentLine
                        elif gap:
                            selectedChannel.ddaGaps.append(gap)

                        selectedChannel.ddaValues.append(dda)
                        selectedChannel.ddaLastWrite = ctx.samplePosition
                    case _:
                        ctx.debug.write(f"WARNING: Unhandled path within {self.variantName} waveform handler (register {register:02X})")
            case 0x07:
                # noise control (enable, frequency)
                assert selectedChannel is not None
                channelOrder = selectedChannel.ORDER
                if bit(selectedChannel.noiseControl, 7) != bit(data, 7):
                    # switching between noise and tone changed what the note is
                    selectedChannel.lastNote = None

                selectedChannel.noiseControl = data
                if self.hasNoise(selectedChannel):
                    self.writeEffect(channelOrder, 0x11, bit(data, 7), ctx)
                    selectedChannel.pendingNote = True
            case 0x08:
                # lfo frequency
                self.lfoFrequency[dual] = data
                # lfo is chip general so can place it wherever
                self.place_effect(self.get_channel_range(dual), 0x13, 255 - data, ctx)
            case 0x09:
                # lfo control (enable, mode)
                self.lfoControl[dual] = data
                self.place_effect(self.get_channel_range(dual), 0x12, data & 0x03, ctx)
            case _:
                self.reportUnknownRegister(register, data, ctx)

    def hasNoise(self, channel: Channel) -> bool:
        # Only the top two channels of each chip have a noise generator.
        return channel.ORDER % self.BASE_CHANNELS >= 4

    def inNoiseMode(self, channel: Channel) -> bool:
        # If it CAN have noise and the noise control is on.
        return self.hasNoise(channel) and bool(bit(channel.noiseControl, 7))

    def getNoteName(self, channel: Channel) -> tuple[str | None, int | None]:
        # note that this channel would produce or None if none
        if self.inNoiseMode(channel):
            return NOTE_NAMES[noiseNoteIndex(channel.noiseControl)], None
        hz = hucHz(channel.frequency, self.CLOCK_SPEED)
        if hz <= 0:
            return None, None
        return hzToNoteName(hz)

    def writeLevels(self, channel: Channel, ctx: ContextManager):
        # Volume and stereo balance go together, see MAME source
        left = (channel.balance >> 4) & 0x0F
        right = channel.balance & 0x0F
        volume = channel.control & 0x1F

        if left == right:
            # symmetric balance
            volume = max(0, min(0x1F, volume + SCALE_TAB[left] - 0x1F))
            panning = 0xFF
        else:
            panning = channel.balance

        self.writeVolume(channel.ORDER, volume, ctx)
        self.writeEffect(channel.ORDER, 0x08, panning, ctx)

    def waveIndexFor(self, channel: Channel) -> int:
        # give each waveform an index, which is same as order of .fuw writes
        key = tuple(channel.waveform)
        if key not in self.wavetables:
            self.wavetables[key] = len(self.wavetables)
        return self.wavetables[key]

    def flushRow(self, ctx: ContextManager):
        for channel in self.myChannels:
            self.writeLevels(channel, ctx)
            wroteNote = False
            if channel.pendingNote:
                noteName, detune = self.getNoteName(channel)

                if detune is not None:
                    self.applyDetune(channel.ORDER, detune, ctx)

                if noteName is not None and noteName != channel.lastNote:
                    assert noteName is not None
                    wantLegato = (not channel.keyedOnThisRow) and not self.inNoiseMode(channel) # must disable legato for noise mode
                    if wantLegato != channel.legatoOn:
                        channel.legatoOn = wantLegato
                        self.writeEffect(channel.ORDER, 0xEA, int(wantLegato), ctx)
                    channel.lastNote = noteName
                    instrument = self.currentInstrument(
                        channel.ORDER, HuC6280Instrument(), ctx)
                    self.writeNote(channel.ORDER, noteName, ctx, instrument)
                    wroteNote = True
            if channel.pendingNoteOff and not wroteNote: # if we already wrote a note, let the note take precedence
                self.writeNoteOff(channel.ORDER, ctx)
            channel.pendingNote = False
            channel.pendingNoteOff = False
            channel.keyedOnThisRow = False

    def finishUp(self, ctx: ContextManager):

       # collect samples
        for channel in self.myChannels:
            # in case a channel never left DDA mode before end of file,
            # capture whatever DDA write was in progress
            channel.closeDDABurst()
            if not channel.ddaBursts:
                continue
                # No samples to write for the channel

            rate = round(44100 / statistics.mean(channel.ddaGaps)) if channel.ddaGaps else 7350
            rootOf = optimizeRepeatedBursts({values for _, values in channel.ddaBursts}, ctx, self.variantName)

            for line, values in channel.ddaBursts:
                root = rootOf[values]   # optimized single root sample
                index = self.currentSample((root, rate), bytes(v << 3 for v in root),
                                           f"{self.variantName} dda ch{channel.ORDER}", rate)
                self.WRITTEN_INSTRUMENTS[channel.ORDER] = False
                instrument = self.currentInstrument(channel.ORDER, SampleInstrument(index, "PC Engine Sample"), ctx)
                self.writeNote(channel.ORDER, PCM_REFERENCE_NOTE, ctx, instrument, line=line)


        # collect wavetables
        waves = [Wavetable(list(samples), 31, f"{self.variantName} wave {index:02}")
                 for samples, index in self.wavetables.items()]
        if waves:
            self.write_wavetable_files(waves, ctx)
        self.write_sample_files(ctx)


def optimizeRepeatedBursts(bursts: set[tuple[int, ...]],
                           ctx: ContextManager,
                           label: str = "") -> dict[tuple[int, ...], tuple[int, ...]]:
    # Map each DDA burst to the longest burst it is a strict prefix of.
    # This is useful cuz a shorter burst is the same hit but cut off earlier,
    # so it can share the longer one's sample.

    burstsByLength = sorted(bursts, key=len)
    rootOf: dict[tuple[int, ...], tuple[int, ...]] = {}
    for i, shorter in enumerate(burstsByLength):
        root = shorter
        for longer in burstsByLength[i + 1:]:
            if len(longer) > len(shorter) and longer[:len(shorter)] == shorter:
                root = longer  # keep scanning; the list is length-sorted
                # always eventually lands on the largest root
        rootOf[shorter] = root

    roots = set(rootOf.values())
    before = sum(len(b) for b in bursts)
    after = sum(len(b) for b in roots)
    ctx.debug.write(
        f"{label} optimization: {len(bursts)} distinct bursts -> {len(roots)} samples, "
        f"{before:,} -> {after:,} bytes "
        f"({100 * (before - after) / before:.0f}% saved)\n" if before else
        f"{label} optimization: nothing to merge\n")
    return rootOf