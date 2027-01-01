from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip
from furnacefiles import SampleInstrument
from furnacehelper import hzToNoteName

# ES5503 is not actually supported by mainline Furnace. This code is written to fit LTVA1's "Furnace-B" fork.
# See: https://github.com/LTVA1/furnace

# More docs:
# https://github.com/LTVA1/furnace/blob/master/doc/4-instrument/es5503.md

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

class ES5503_osc:
    def __init__(self):
        self.freq = 0
        self.wavetblpointer = 0
        self.wavetblsize = 0
        self.vol = 0
        self.control = 0
        self.resolution = 0


# LTVA1's fork: calcFreq(..., chipClock, CHIP_FREQBASE * 130.81 * 2 / 211.0)
# but LTVA1 admits "why freq calc is wrong?" I've adjusted it by ear.
ES5503_DIVIDER = 894886.0 * 130.81 * 4 / 211.0

WAVE_MASKS = (0x1ff00, 0x1fe00, 0x1fc00, 0x1f800, 0x1f000, 0x1e000, 0x1c000, 0x18000)

def es5503Feature(oscMode: int,
                  softpan: bool = False,
                  phaseReset: bool = True) -> tuple[bytes, bytearray]:
    # src: https://github.com/LTVA1/furnace/blob/master/src/engine/instrument.cpp#L830-L836 "writeFeatureE3()"

    assert 0 <= oscMode <= 3, f"oscillator mode {oscMode} doesn't fit in two bits!"
    # oscModes  0: Freerun
    #           1: Oneshot
    #           2: Sync/AM
    #           3: Swap

    # softpan is a virtual softpan channel

    # phaseReset (phase reset on key on) is default to True in Furnace-B:
    # "phase_reset_on_start(true)" in instrument.h

    # E3 packs three fields into one byte...
    return b"E3", bytearray([(oscMode << 6)             # mode in 7-6
                             | (int(softpan) << 5)      # softpan in 5
                             | (int(phaseReset) << 4)]) # phase reset in 4
    # Yes, there's actually nothing in the bottom four bits (3-0).

class ES5503Instrument(SampleInstrument):
    TYPE = 56
    MAGIC = b"FINB" # Furnace-B's own magic
    SONG_MAGIC = b"IN2B"
    VERSION = 216   # Furnace B's DIV_ENGINE_VERSION

    def displayName(self): return f"ES5503 sample {self.sampleIndex:02}, mode {self.oscMode}"

    def __init__(self, sampleIndex: int, oscMode: int):
        super().__init__(sampleIndex)
        self.oscMode = oscMode

    def features(self, ctx):
        return super().features(ctx) + [es5503Feature(self.oscMode)]

class ES5503(Chip):
    NAME = "ES5503" # Apple IIgs
    FURNACE_CHIP_ID = 0xD2
    SAMPLE_OUTPUT = True

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 32)

        self.m_oscillators = [ES5503_osc() for _ in range(self.CHANNELS)]

        self.m_oscsenabled: int = 0
        self.waveRam = bytearray(0x20000)   # 128K: the pointer is 17 bits incl. the bank

        self.lastNote: list[str | None] = [None] * self.CHANNELS
        self.outputs = 2 # stereo or mono

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        # 0xD5 pp aa dd
        offset = ((operands[0] & 0x7F) << 8) | operands[1]
        dual = bool(operands[0] & 0x80)
        data = operands[2]

        self.debugPrintCommand(offset, data, dual, ctx)
        self.dualSanityCheck(offset, dual)

        if offset < 0xe0:   # per-oscillator registers
            osc = offset & 0b0001_1111  # lowest five bits represent oscillator

            match(offset & 0b1110_0000):   # remaining (upper) three bits represent what to do
                case 0:     # freq lo
                    self.m_oscillators[osc].freq &= 0xff00
                    self.m_oscillators[osc].freq |= data
                case 0x20:  # freq high
                    self.m_oscillators[osc].freq &= 0x00ff
                    self.m_oscillators[osc].freq |= (data << 8)
                case 0x40:  # volume
                    self.m_oscillators[osc].vol = data
                case 0x60:  # data, ignore writes
                    pass
                case 0x80:  # wavetable pointer
                    self.m_oscillators[osc].wavetblpointer &= 0x10000
                    self.m_oscillators[osc].wavetblpointer |= (data << 8)
                    self.WRITTEN_INSTRUMENTS[osc] = False
                case 0xa0:  # oscillator control
                    # skip irqpend0
                    self.m_oscillators[osc].control = data
                    self.WRITTEN_INSTRUMENTS[osc] = False
                case 0xc0:  # bank select / wavetable size / resolution
                    if data & 0x40: # bank select, effectively A16 for external addressing
                        self.m_oscillators[osc].wavetblpointer |= 0x10000
                    else:
                        self.m_oscillators[osc].wavetblpointer &= 0xffff

                    self.m_oscillators[osc].wavetblsize = ((data >> 3) & 7)
                    self.m_oscillators[osc].resolution  = (data & 7)
                    self.WRITTEN_INSTRUMENTS[osc] = False
                case _:     # unknown, shouldn't happen
                    self.reportUnknownRegister(offset, data, ctx)
        else: # global registers
            match offset:
                case 0xe0:
                    pass # interrupt status
                case 0xe1: # oscillator enable
                    self.m_oscsenabled = ((data >> 1) & 0x1f) + 1
                case 0xe2: # A/D converter
                    pass
                case _:
                    self.reportUnknownRegister(offset, data, ctx)

    def parse_data_block(self, blockType: int, payload: bytes, ctx: ContextManager):
        if blockType != 0xE1:
            return
        start = int.from_bytes(payload[0:4], "little")
        data = payload[4:]
        end = start + len(data)
        if end > len(self.waveRam):
            raise SystemExit(f"{self.variantName}: wave RAM block of {len(data)} bytes "
                             f"at {start:#07x} runs past the chip's 128K of memory!")
        self.waveRam[end - len(data):end] = data

    def hz(self, osc: ES5503_osc) -> float:
        return osc.freq * (self.CLOCK_SPEED / 8) / ES5503_DIVIDER

    def oscSample(self, osc: ES5503_osc) -> int:
        start = osc.wavetblpointer & WAVE_MASKS[osc.wavetblsize]
        window = 2 ** (8 + osc.wavetblsize)
        data = bytes(self.waveRam[start:start + window])
        # the oscillator halts on a zero byte, so the window is only an upper bound
        end = data.find(0)
        if end >= 0:
            data = data[:end]
        rate = round((self.CLOCK_SPEED / 8) / (self.m_oscsenabled + 2))
        return self.currentSample((start, len(data)), data,
                                  f"{self.NAME} {start:05X}+{len(data)}", rate)

    def flushRow(self, ctx: ContextManager):
        self.writeEffect(0, 0x11, self.m_oscsenabled, ctx)
        for ch in range(self.CHANNELS):
            osc = self.m_oscillators[ch]

            # oscillators above the enabled count are never serviced by the scan
            audible = (ch < self.m_oscsenabled) and not (osc.control & 1) and osc.freq

            if audible:
                noteName, detune = hzToNoteName(self.hz(osc))
                self.applyDetune(ch, detune, ctx)

                # The detuning is very ugly on this chip because there really are songs that
                # just detune everything by like 40 cents, and it's not in the VGM header or anything.
                # Sorry this might really suck to edit but there is no real solution.

                instrument = self.currentInstrument(
                    ch, ES5503Instrument(self.oscSample(osc),  (osc.control >> 1) & 3), ctx)
            else:
                noteName = None
                instrument = -1

            self.writeVolume(ch, osc.vol, ctx)

            if self.outputs > 1: # if stereo
                self.writeEffect(ch, 0x12, (osc.control >> 4) & 7, ctx)

            if noteName != self.lastNote[ch]:
                self.lastNote[ch] = noteName
                if noteName is None:
                    self.writeNoteOff(ch, ctx)
                else:
                    self.writeNote(ch, noteName, ctx, instrument)

    def finishUp(self, ctx: ContextManager):
        total = sum(len(s.data) for s in self.samples)
        if total > 0x10000:
            self.reportOnce(0, "samplemem",
                            f"{total} bytes of samples, but Furnace's ES5503 has only "
                            f"65536 bytes of sample memory, so some won't fit\n", ctx)
        self.write_sample_files(ctx)

    def configureFromHeader(self, headers: bytes, ctx: ContextManager):
        self.outputs = headers[0xd4] if len(headers) > 0xd4 else 0
        if self.outputs == 0:
            self.outputs = 2  # field wasn't filled in, assuming stereo
        if self.outputs < 2:
            self.addFlag("monoOutput", "true",
                         f"{self.NAME}: this song is mono. Set the chip to mono in Furnace-B's "
                      f"Chip Manager to match the original hardware.")
