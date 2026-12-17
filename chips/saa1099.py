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

class SAA1099(Chip):
    NAME = "SAA1099"

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 6, dualChip)

        # per-channel stuff
        self.freqs: list[int] = [-1] * self.CHANNELS                         # "frequency" in MAME saa1099_channel
        self.freqs_enable: list[bool] = [True] * self.CHANNELS              # "freq_enable" in MAME saa1099_channel
        self.noise_enable: list[bool] = [False] * self.CHANNELS             # "noise_enable" in MAME saa1099_channel
        self.octaves: list[int] = [-1] * self.CHANNELS                       # "octave" in MAME saa1099_channel
        self.amplitudes: list[tuple[int, int]] = [(0,0)] * self.CHANNELS    # "level" in MAME saa1099_channel. stereo
        self.envelopes: list[tuple[int, int]] = [(0,0)] * self.CHANNELS     # "envelope" in MAME saa1099_channel. stereo
        self.counters: list[int] = [0] * self.CHANNELS                      # "counter" in MAME

        # chip-wide variables

        # noise generator parameters
        self.noiseParams: list[int] = [0] * 2 * (self.DUAL + 1)     # "m_noise_params" in MAME

        # envelope generator parameters
        self.envelopeEnable: list[bool] = [False] * 2 * (self.DUAL + 1)         # "m_env_enable" in MAME
        self.envelopeReverseRight: list[bool] = [False] * 2 * (self.DUAL + 1)   # "m_env_reverse_right" in MAME; envelope reversed for right channel
        self.envelopeMode: list[int] = [0] * 2 * (self.DUAL + 1)                # "m_env_mode" in MAME
        self.envelopeBits: list[bool] = [False] * 2 * (self.DUAL + 1)           # "m_env_bits" in MAME
        self.envelopeClock: list[bool] = [False] * 2 * (self.DUAL + 1)          # "m_env_clock" in MAME
        self.envelopeStep: list[int] = [0] * 2 * (self.DUAL + 1)                # "m_env_step" in MAME

        # other stuff
        self.allChannelsEnable: list[bool] = [False] * (self.DUAL + 1)          # "m_all_ch_enable" in MAME
        self.syncAllChannels: list[bool] = [False] * (self.DUAL + 1)            # "m_sync_state" in MAME

        # helper variables for writing to furnace without dupes
        self.overallVolume = [-1] * self.CHANNELS
        self.effectPanL = [-1] * self.CHANNELS
        self.effectPanR = [-1] * self.CHANNELS

    def emit_note(self, channel: int, ctx: ContextManager):
        channelFreq = self.freqs[channel]
        channelOctave = self.octaves[channel]

        if channelFreq != 0 and channelOctave >= 0:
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
        channelModeChanged: list[bool] = [False] * self.CHANNELS

        if register in (0x00, 0x01, 0x02, 0x03, 0x04, 0x05):
            # channel amplitude (stereo)
            channel = (register & 7) + self.get_dual_offset(dual)
            leftAmplitude = data & 0x0F # low nybble
            rightAmplitude = data >> 4  # high nybble

            self.amplitudes[channel] = (leftAmplitude, rightAmplitude)

            # Panning effect should always have one be 0xF for readability
            if leftAmplitude >= rightAmplitude:
                newVolume, newEffectPanL = leftAmplitude, 0xF
                newEffectPanR = -(-15 * rightAmplitude // newVolume) if newVolume > 0 else 0xF
            else:
                newVolume, newEffectPanR = rightAmplitude, 0xF
                newEffectPanL = -(-15 * leftAmplitude // newVolume) if newVolume > 0 else 0xF

            if newVolume != self.overallVolume[channel]:
                # If it changed, write it!
                self.overallVolume[channel] = newVolume
                self.writeVolume(channel, self.overallVolume[channel], ctx)

            if self.overallVolume[channel] > 0 and (newEffectPanL != self.effectPanL[channel] or newEffectPanR != self.effectPanR[channel]):
                #if channel == 0:
                    #print(self.effectPanL[channel], self.effectPanR[channel], ">", newEffectPanL, newEffectPanR)
                self.effectPanL[channel] = newEffectPanL
                self.effectPanR[channel] = newEffectPanR
                effectParam = (self.effectPanL[channel] << 4) | self.effectPanR[channel]
                self.writeEffect(channel, 0x08, effectParam, ctx)

        elif register in (0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D):
            # channel frequency
            channel = (register & 7) + self.get_dual_offset(dual)
            self.freqs[channel] = data & 0xff
            self.emit_note(channel, ctx) # idk
        elif register in (0x10, 0x11, 0x12):
            # channel octave
            channel = ((register - 0x10) << 1) + self.get_dual_offset(dual)
            self.octaves[channel + 0] = data & 0x07
            self.octaves[channel + 1] = (data >> 4) & 0x07
            self.emit_note(channel, ctx) # idk
            self.emit_note(channel + 1, ctx) # idk
        elif register == 0x14:
            # channel frequency enable
            for localChannel in range(self.BASE_CHANNELS):
                channel = localChannel + self.get_dual_offset(dual)
                newFreqEnable = eachBitOfData[localChannel]
                if newFreqEnable != self.freqs_enable[channel]:
                    channelModeChanged[channel] = True
                self.freqs_enable[channel] = newFreqEnable
        elif register == 0x15:
            # channel noise enable
            for localChannel in range(self.BASE_CHANNELS):
                channel = localChannel + self.get_dual_offset(dual)
                newNoise = eachBitOfData[localChannel]
                if newNoise != self.noise_enable[channel]:
                    channelModeChanged[channel] = True
                self.noise_enable[channel] = newNoise
        elif register == 0x16:
            # noise generators parameters
            param1 = data & 0x03
            param2 = (data >> 4) & 0x03
            offset = self.get_dual_offset(dual)
            if self.noiseParams[0 + 2 * dual] != param1:
                self.place_effect([0 + offset, 1 + offset, 2 + offset], 0x11, param1, ctx)
            if self.noiseParams[1 + 2 * dual] != param2:
                self.place_effect([3 + offset, 4 + offset, 5 + offset], 0x11, param2, ctx)

            self.noiseParams[0 + 2 * dual] = param1
            self.noiseParams[1 + 2 * dual] = param2
                # Channels 1-3 and 4-6

                #print(self.noiseParams)
        elif register in (0x18, 0x19):
            # envelope generators parameters
            channel = (register - 0x18) + 2 * dual

            self.envelopeReverseRight[channel] = bool(eachBitOfData[0])
            self.envelopeMode[channel] = (data >> 1) & 0x07
            self.envelopeBits[channel] = bool(eachBitOfData[4])
            self.envelopeClock[channel] = bool(eachBitOfData[5])
            self.envelopeEnable[channel] = bool(eachBitOfData[7])
            # reset the envelope
            self.envelopeStep[channel] = 0
        elif register == 0x1C:
            newAllChannelsEnable = bool(data & 0x01)
            if newAllChannelsEnable != self.allChannelsEnable[dual]:
                self.allChannelsEnable[dual] = newAllChannelsEnable # first bit of data
                if not self.allChannelsEnable[dual]:
                    for ch in self.get_channel_range(dual):
                        # mute all channels
                        self.writeVolume(ch, 0, ctx)

            self.syncAllChannels[dual] = bool(data & 0x02)  # second bit of data
            if self.syncAllChannels[dual]:
                # Sync and reset generators
                for channel in self.get_channel_range(dual):
                    self.amplitudes[channel] = (0,0)
                    self.counters[channel] = self.freqs[channel]
        else:
            ctx.debug.write(f"unknown register {register:02X}")

        # emit mode changed
        for ch in self.get_channel_range(dual):
            if channelModeChanged[ch]:
                x = self.noise_enable[ch]
                y = self.freqs_enable[ch]
                effectParam: int = (x << 4) | y # first bit is noise, second is freq
                self.writeEffect(ch, 0x10, effectParam, ctx)

