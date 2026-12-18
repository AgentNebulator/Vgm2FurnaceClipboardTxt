from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip, bit, Wavetable
from furnacehelper import Cell, NOTE_NAMES, hzToNoteName

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

def hucHz(frequency, clock):
    if frequency == 0:
        frequency = 0x1000

    return clock / (32 * frequency)

def hucNoiseHz(channel: Channel, clock) -> float:
    step = (channel.noiseControl & 0x1f) ^ 0x1f
    Hz = clock / (64 * step)
    return Hz

FURNACE_NOTE_OFFSET = 60
def noiseNoteIndex(noiseControl: int) -> int:
    # Can pass this into the Furnace notenames to get proper noise
    return ((noiseControl & 0x1F) - FURNACE_NOTE_OFFSET) % 32 + 32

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
        self.noiseCounter = 0
        self.noiseFrequency = 0
        self.noiseSeed = 0
        self.tick = 0

        self.pendingNote = False
        self.lastNote = None

        self.legatoOn = False  # what we last told Furnace
        self.keyedOnThisRow = False  # whether this row's note is a real attack

class HuC6280(Chip):
    NAME = "HuC6280"
    PERSISTENT_EFFECTS = {"10", "11", "12", "13", "17", "EA"}
    # wave, noise mode, lfo setup, lfo speed, LEGACY sample mode

    FURNACE_DEFAULT_EFFECTS = ["1100"] # noise mode off

    VOLUME_ZERO_IS_NOTE_OFF = False # bit 7 of 0x04 is the real key-off
    WAVETABLE_OUTPUT = True

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 6, dualChip)

        self.channelSelect: int = 0
        self.balance = 0 # global balance
        self.lfoFrequency = 0
        self.lfoControl = 0
        self.enabled: int = 0

        self.wavetables: dict[tuple[int, ...], int] = {}
        self.myChannels: list[Channel] = [Channel(i) for i in range(self.CHANNELS)]

    def waveIndexFor(self, channel: Channel) -> int:
        # give each waveform an index, which is same as order of .fuw writes
        key = tuple(channel.waveform)
        if key not in self.wavetables:
            self.wavetables[key] = len(self.wavetables)
        return self.wavetables[key]

    def flushRow(self, ctx: ContextManager):
        for channel in self.myChannels:
            if channel.pendingNote:
                # a note at key-on should attack; one mid-sustain should only
                # change the pitch, which is what EAxx legato does
                wantLegato = not channel.keyedOnThisRow
                if wantLegato != channel.legatoOn:
                    channel.legatoOn = wantLegato
                    self.writeEffect(channel.ORDER, 0xEA, int(wantLegato), ctx)
                self.emit_note(channel, ctx)
            channel.pendingNote = False
            channel.keyedOnThisRow = False

    def finishUp(self, ctx: ContextManager):
        waves = [Wavetable(list(samples), 31, f"{self.NAME} wave {index:02}")
                 for samples, index in self.wavetables.items()]
        if waves:
            self.write_wavetable_files(waves, ctx)

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        data = operands[1]

        dual = False
        # TODO define dual

        ctx.debug.write(f"{self.NAME} write: reg {register:#02x}, "
                        f"data {data:08b} (dual: {dual})\n")

        if dual and not self.DUAL:
            raise SystemExit(
                f"Malformed!!! Not dual chip, but writing to register {
                register}."
            )

        # TODO idk if this chip even has dual capability but this line should change if so
        selectedChannel = self.myChannels[self.channelSelect]

        match register:
            # frequencies, psg channels
            case 0x00:
                # channel select
                self.channelSelect = data & 0x07
            case 0x01:
                # global balance
                self.balance = data
            case 0x02:
                # channel frequency (LSB)
                # math is literally copied from mame
                selectedChannel.frequency = (selectedChannel.frequency & 0x0f00) | data
                selectedChannel.pendingNote = True
            case 0x03:
                # channel frequency (MSB)
                selectedChannel.frequency = (selectedChannel.frequency & 0x00ff) | ((data << 8) & 0x0f00)
                selectedChannel.pendingNote = True
            case 0x04:
                # channel control(key - on, DDA mode, volume)
                self.writeVolume(selectedChannel.ORDER, data & 0x1f, ctx)

                if bit(selectedChannel.control, 6) and bit(~data, 6):
                    selectedChannel.index = 0
                    # DDA rewind, bit going from 1 to 0
                if bit(~selectedChannel.control, 7) and bit(data, 7):
                    # this is key on, bit going from 0 to 1
                    selectedChannel.keyedOnThisRow = True
                    selectedChannel.tick = selectedChannel.frequency
                    selectedChannel.lastNote = None
                    selectedChannel.pendingNote = True
                    self.writeEffect(selectedChannel.ORDER, 0x10, self.waveIndexFor(selectedChannel), ctx)
                elif bit(selectedChannel.control, 7) and bit(~data, 7):
                    # this is key off, bit going from 1 to 0
                    if not selectedChannel.pendingNote:
                        self.writeNoteOff(selectedChannel.ORDER, ctx)
                    selectedChannel.lastNote = None

                selectedChannel.control = data

                # Cache channel enable flag
                self.enabled &= ~(1 << self.channelSelect)
                self.enabled |= bit(data, 7) << self.channelSelect
            case 0x05:
                # channel balance
                selectedChannel.balance = data
            case 0x06:
                # channel waveform data
                match selectedChannel.control & 0x40:
                    case 0x00: # Waveform
                        selectedChannel.waveform[selectedChannel.index & 0x1F] = data & 0x1F
                        if bit(~selectedChannel.control, 7):
                            # MAME comment: "wave pointer is increased at writing data when sound playback is off??"
                            selectedChannel.index = (selectedChannel.index + 1) & 0x1F
                        # TODO: write waveform effect 10xx
                    case 0x40: # Direct D/A
                        selectedChannel.dda = data & 0x1F
                        ctx.debug.write(f"Samples are unsupported, sorry! Do this part of the rip in your DAW.")
                    case _:
                        ctx.debug.write(f"Warning, weird path within {register:02X}")
            case 0x07:
                # noise control (enable, frequency)
                channelOrder = selectedChannel.ORDER
                if bit(selectedChannel.noiseControl, 7) != bit(data, 7):
                    # switching between noise and tone changed what the note is
                    selectedChannel.lastNote = None

                selectedChannel.noiseControl = data
                if channelOrder >= 4:
                    self.writeEffect(channelOrder, 0x11, bit(data, 7), ctx)
                    selectedChannel.pendingNote = True
            case 0x08:
                # lfo frequency
                self.lfoFrequency = data
                # lfo is chip general so can place it wherever
                self.place_effect(self.get_channel_range(dual), 0x13, 255 - data, ctx)
            case 0x09:
                # lfo control (enable, mode)
                self.lfoControl = data
                self.place_effect(self.get_channel_range(dual), 0x12, data, ctx)
            case _:
                ctx.debug.write(f"unknown register {register:02X}")

    def emit_note(self, channel: Channel, ctx: ContextManager):
        """Writes the note for the channel's current frequency, skipping writes
        that don't change the note. Also accounts for noise mode"""
        if channel.ORDER >= 4 and bit(channel.noiseControl, 7):
            noteName = NOTE_NAMES[noiseNoteIndex(channel.noiseControl)]
        else:
            hz = hucHz(channel.frequency, self.CLOCK_SPEED)
            if hz <= 0:
                return
            noteName = hzToNoteName(hz)[0]

        if noteName == channel.lastNote:
            return
        channel.lastNote = noteName
        self.write(channel.ORDER, Cell.NOTE, noteName, ctx)