from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

NUM_SQUARES = 4
NUM_NOISE   = 2

# good sources:
# https://github.com/mamedev/mame/blob/master/src/devices/sound/saa1099.h
# https://github.com/mamedev/mame/blob/master/src/devices/sound/saa1099.cpp
# https://tildearrow.org/furnace/doc/latest/7-systems/saa1099.html

def saa1099Hz(frequency, octave: int, clock):
    return clock / ((511 - frequency) * 2 ** (8 - octave))

def amplitudeLookup(data): # amplitude_lookup in MAME
    assert (0x00 <= data <= 0x0F)
    return data * 32767 / 16

class SAA1099(Chip):
    NAME = "SAA1099"

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 6, dualChip)

        # per-channel stuff
        self.freqs: list[int] = [0] * self.CHANNELS                         # "frequency" in MAME saa1099_channel
        self.freqs_enable: list[bool] = [False] * self.CHANNELS             # "freq_enable" in MAME saa1099_channel
        self.noise_enable: list[bool] = [False] * self.CHANNELS             # "noise_enable" in MAME saa1099_channel
        self.octaves: list[int] = [0] * self.CHANNELS                       # "octave" in MAME saa1099_channel
        self.amplitudes: list[tuple[int, int]] = [(0,0)] * self.CHANNELS    # "level" in MAME saa1099_channel. stereo
        self.envelopes: list[tuple[int, int]] = [(0,0)] * self.CHANNELS     # "envelope" in MAME saa1099_channel. stereo
        self.counters: list[int] = [0] * self.CHANNELS                      # "counter" in MAME

        # chip-wide variables

        # noise generator parameters
        self.noiseParams: tuple[int, int] = (0, 0)              # "m_noise_params" in MAME

        # envelope generator parameters
        self.envelopeEnable: list[bool] = [False, False]        # "m_env_enable" in MAME
        self.envelopeReverseRight: list[bool] = [False, False]  # "m_env_reverse_right" in MAME; envelope reversed for right channel
        self.envelopeMode: list[int] = [0, 0]                   # "m_env_mode" in MAME
        self.envelopeBits: list[bool] = [False, False]          # "m_env_bits" in MAME
        self.envelopeClock: list[bool] = [False, False]         # "m_env_clock" in MAME
        self.envelopeStep: list[int] = [0, 0]                   # "m_env_step" in MAME

        # other stuff
        self.allChannelsEnable: bool = False                    # "m_all_ch_enable" in MAME
        self.syncAllChannels: bool = False                      # "m_sync_state" in MAME

    def emit_note(self, channel: int, ctx: ContextManager):
        channelFreq = self.freqs[channel]
        channelOctave = self.octaves[channel]

        if channelFreq != 0 and channelOctave != 0:
            # I think we need octave and frequency before output?
            hz = saa1099Hz(self.freqs[channel], self.octaves[channel], self.CLOCK_SPEED)
            if hz > 0:
                self.writeNoteFromHz(channel, hz, ctx)
                return True

        return False

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        data = operands[1]

        dual: bool = bool(register & 0x80)
        register = (register & ~0x80)

        ctx.debug.write(f"SAA1099 write: reg {register:#02x}, "
                        f"data {data:08b} (dual: {dual})\n")

        if dual and not self.DUAL:
            raise SystemExit(
                f"Malformed!!! Not dual chip, but writing to register {
                register}."
            )

        eachBitOfData = [(data >> i) & 1 for i in range(8)]

        #print(f"{register:02X}, {data:02X}")
        if register in (0x00, 0x01, 0x02, 0x03, 0x04, 0x05):
            # channel amplitude (stereo)
            channel = register & 7
            leftAmplitude = data & 0x0F # low nybble
            rightAmplitude = data >> 4  # high nybble
            self.amplitudes[channel] = (leftAmplitude, rightAmplitude)

            # Panning effect should always have one be 0xF for readability
            if leftAmplitude >= rightAmplitude:
                volume, effectPanL = leftAmplitude, 0xF
                effectPanR = -(-15 * rightAmplitude // volume) if volume else 0xF
            else:
                volume, effectPanR = rightAmplitude, 0xF
                effectPanL = -(-15 * leftAmplitude // volume) if volume else 0xF

            self.writeVolume(channel, volume, ctx)
            if volume: # no need to write panning if everything's zero
                effectParam = (effectPanL << 4) | effectPanR
                self.writeEffect(channel, 0x08, effectParam, ctx)
            # TODO: This is REALLY hacky and results in crazy unnecessary effect spam and massive collisions.
            #  Might need to implement smart effect things in the base writer first? idk

        elif register in (0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D):
            # channel frequency
            channel = register & 7
            self.freqs[channel] = data & 0xff
            self.emit_note(channel, ctx) # idk
        elif register in (0x10, 0x11, 0x12):
            # channel octave
            channel = (register - 0x10) << 1
            self.octaves[channel + 0] = data & 0x07
            self.octaves[channel + 1] = (data >> 4) & 0x07
            self.emit_note(channel, ctx) # idk
            self.emit_note(channel + 1, ctx) # idk
        elif register == 0x14:
            # channel frequency enable
            for channel in range(self.BASE_CHANNELS):
                # Slightly sloppy double check this maybe
                self.freqs_enable[channel] = eachBitOfData[channel]
        elif register == 0x15:
            # channel noise enable
            for channel in range(self.BASE_CHANNELS):
                # Slightly sloppy double check this maybe
                self.noise_enable[channel] = eachBitOfData[channel]
        elif register == 0x16:
            # noise generators parameters
            param1 = data & 0x03
            param2 = (data >> 4) & 0x03

            self.noiseParams = (param1, param2)
        elif register in (0x18, 0x19):
            # envelope generators parameters
            channel = register - 0x18

            self.envelopeReverseRight[channel] = bool(eachBitOfData[0])
            self.envelopeMode[channel] = (data >> 1) & 0x07
            self.envelopeBits[channel] = bool(eachBitOfData[4])
            self.envelopeClock[channel] = bool(eachBitOfData[5])
            self.envelopeEnable[channel] = bool(eachBitOfData[7])
            # reset the envelope
            self.envelopeStep[channel] = 0
        elif register == 0x1c:
            self.allChannelsEnable = bool(data & 0x01) # first bit of data
            self.syncAllChannels = bool(data & 0x02)  # second bit of data
            if self.syncAllChannels:
                # Sync and reset generators
                for i in range(self.CHANNELS):
                    self.amplitudes[i] = (0,0)
                    self.counters[i] = self.freqs[i]
        else:
            ctx.debug.write(f"unknown register {register:02X}")
