from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip, bit
from furnacefiles import Wavetable
from furnacehelper import hzToNoteName

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

SCC_DIVIDER = 16    # Furnace's CHIP_DIVIDER. MAME uses 32

class Channel:
    def __init__(self):
        self.frequency = 0 # frequency;
        self.volume = 0
        self.key = False # keyon/off
        self.waveram = [0] * 32

        # removed several MAME params that Furnace emulates for us:
        # - sample (latched sample data)
        # - clock (internal clock)
        # - counter (address counter for wavetable)

    def note(self, clock) -> tuple[str | None, int | None]:
        # "result: (input clock / (chip divider * (frequency + 1)))"
        if self.frequency < 9:
            # "channel is halted for freq < 9"
            return None, None
        hz = clock / (SCC_DIVIDER * (self.frequency + 1))
        noteName, detune = hzToNoteName(hz)
        return noteName, detune


SAMPLES_PER_WAVE = 32  # each channel's block of wave RAM
SHARED_WAVE_CHANNEL = 3     # ch4 and ch5 share a block on the K051649 (but not all variants)

class K051649(Chip):
    NAME = "K051649"
    FURNACE_CHIP_ID = 0xA1

    VOLUME_ZERO_IS_NOTE_OFF = False  # key off is a separate thing
    WAVETABLE_OUTPUT = True

    CHIP_PERSISTENT_EFFECTS = {"10"}

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 5)

        self.m_channel_list = [Channel() for _ in range(self.CHANNELS)] # channels
        self.m_test = [0] * (1 + dualChip)  # test pin
        self.sccplus = False                # is this chip an sccplus?

        # helper variables
        self.lastNote: list[str | None] = [None] * self.CHANNELS  # last note that was played
        self.lastKey = [False] * self.CHANNELS  # previous keyOn/keyOff state.
        self.keyedOnThisRow = [False] * self.CHANNELS # whether a keyOn event happened this row at all

    def configureFromHeader(self, headers: bytes):
        clock = int.from_bytes(headers[0x9C:0xA0], "little")
        self.sccplus = bool(clock & 0x80000000) # if bit 31 is set, it's K052539
        if self.sccplus:
            self.variantName = "K052539"

    def waveform_w(self, offset: int, data: int, dual: bool, ctx: ContextManager, sccplusPort: bool = False):
        channel, sample = divmod(offset, SAMPLES_PER_WAVE)
        shared = not sccplusPort and channel >= SHARED_WAVE_CHANNEL
        # SCC+ adds a port that can remove the limitation of the last 2 channels having same wave
        base = self.get_dual_offset(dual)
        relevant_test_pin = self.m_test[dual]

        if relevant_test_pin & 0x40 or (relevant_test_pin & 0x80 and shared):
            # this test mode apparently makes waveforms read-only according to MAME
            # idk if any VGM actually sets this but doing a debug print anyway
            # in case this messes something up
            ctx.debug.write(f"Note: Didn't write to {self.variantName} waveforms because of test pin settings.\n")
            return

        if shared:
            # channel 5 shares waveram with channel 4 so write to both if we write to either.
            self.m_channel_list[base + SHARED_WAVE_CHANNEL].waveram[sample] = data
            self.m_channel_list[base + SHARED_WAVE_CHANNEL + 1].waveram[sample] = data
        else:
            # just write the single channel
            self.m_channel_list[base + channel].waveram[sample] = data

    def volume_w(self, offset: int, data: int, dual: bool, ctx: ContextManager):
        channel = offset & 7    # masking to 3 bits like libvgm
        if channel >= self.BASE_CHANNELS:
            # Hopefully this never happens?
            self.reportUnknownRegister(offset, data, ctx)
            return
        self.m_channel_list[self.get_dual_offset(dual) + channel].volume = data & 0xF

    def frequency_w(self, offset: int, data: int, dual: bool, ctx: ContextManager):

        freq_hi = offset & 1
        baseChannel = (offset >> 1) # before dual offset
        if baseChannel >= self.BASE_CHANNELS:
            # Hopefully this never happens?
            self.reportUnknownRegister(offset, data, ctx)
            return

        channel = baseChannel + self.get_dual_offset(dual)
        # update frequency
        if freq_hi:
            self.m_channel_list[channel].frequency = ((self.m_channel_list[channel].frequency & 0x0ff) |
                                                      (data << 8 & 0xf00))
        else:
            self.m_channel_list[channel].frequency = (self.m_channel_list[channel].frequency & 0xf00) | data

        # relevant_test_pin = self.m_test[dual]
        # test register bit 5 resets the internal counter but Furnace does this for us we don't care
        # also this would set the channel clock to -1 ("sample reload pending") but again it doesn't matter

    def keyonoff_w(self, data: int, dual: bool):
        dualOffset = self.get_dual_offset(dual)
        for i in (range(self.BASE_CHANNELS)):
            channel = i + dualOffset
            keyStatus = bool(bit(data, i))
            self.m_channel_list[channel].key = keyStatus
            if keyStatus:
                self.keyedOnThisRow[channel] = True

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        # Instead of a register, SCC passes a port-offset pair
        # https://raw.githubusercontent.com/vgmrips/vgmplay/master/VGMPlay/vgmspec171.txt
        # "0xD2 pp aa dd : SCC1 port pp, write value dd to register aa"

        port = operands[0] & 0x7F       # cut out dual-chip flag
        dual = bool(operands[0] & 0x80) # dual-chip flag on its own
        offset = operands[1]            # offset from port
        data = operands[2]              # data to write

        hackyRegister = (port << 8) | offset # use this as a register for printing

        self.debugPrintCommand(hackyRegister, data, dual, ctx)
        self.dualSanityCheck(hackyRegister, dual)

        # https://github.com/mamedev/mame/blob/master/src/devices/sound/k051649.cpp

        match port:
            case 0x00:
                self.waveform_w(offset, data, dual, ctx) # skipping waveform_r cuz this is a converter, we don't care
            case 0x01:
                self.frequency_w(offset, data, dual, ctx)
            case 0x02:
                self.volume_w(offset, data, dual, ctx)
            case 0x03:
                self.keyonoff_w(data, dual)
            case 0x04:
                if not self.sccplus:
                    ctx.debug.write(
                        f"Warning: {self.variantName} got an SCC+ waveform write "
                        f"but header bit 31 is clear (not an SCC+ chip!)\n")
                self.waveform_w(offset, data, dual, ctx, sccplusPort=True)
            case 0x05:
                # skipping test_r cuz this is a converter, we don't care
                # and not making test_w its own function cuz its literally one line
                self.m_test[dual] = data
            case _:
                self.reportUnknownRegister(port, data, ctx)

    def flushRow(self, ctx: ContextManager):
        for ch in range(self.CHANNELS):
            chan = self.m_channel_list[ch]
            self.writeVolume(ch, chan.volume, ctx)

            self.writeEffect(ch, 0x10, ch, ctx) # one per channel

            if not chan.key:                        # if new state is keyOff
                if self.lastKey[ch]:                # if going from keyOn to keyOff...
                    self.writeNoteOff(ch, ctx)      # mute the channel
                    self.lastNote[ch] = None        # and clear note memory
                if self.keyedOnThisRow[ch]:
                    ctx.debug.write(f"Warning: {self.variantName} had channel {ch} keyed on and keyed off in the same row.")

            else:                                       # if new state is keyOn
                noteName, detune = chan.note(self.CLOCK_SPEED) # see what note is playing
                
                if detune is not None:
                    self.applyDetune(ch, detune, ctx)

                if noteName is None:
                    self.writeNoteOff(ch, ctx)
                    self.lastNote[ch] = None
                elif noteName != self.lastNote[ch]:       # if note changed...
                    assert noteName is not None
                    self.writeNote(ch, noteName, ctx)   # write it!
                    self.lastNote[ch] = noteName        # and update...
            self.lastKey[ch] = chan.key                 # ...memory.


    def finishUp(self, ctx: ContextManager):
        waves = [
            Wavetable([(b + 128) & 0xFF for b in chan.waveram], 255,
                      f"{self.variantName} wave {index:02}")
            for index, chan in enumerate(self.m_channel_list)
        ]
        # Yes this includes two identical waveforms for the last two channels in SCC
        # but that's okay
        if waves:
            self.write_wavetable_files(waves, ctx)
