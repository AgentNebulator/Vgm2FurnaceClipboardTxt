from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip, Wavetable
from furnacehelper import hzToNoteName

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
ES5503_DIVIDER = 894886.0 * 130.81 * 2 / 211.0   # = 1109573.8167

WAVE_MASKS = (0x1ff00, 0x1fe00, 0x1fc00, 0x1f800, 0x1f000, 0x1e000, 0x1c000, 0x18000)

class ES5503(Chip):
    NAME = "ES5503" # Apple IIgs
    WAVETABLE_OUTPUT = True

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 32)

        self.m_oscillators = [ES5503_osc() for _ in range(self.CHANNELS)]

        self.m_oscsenabled = 0
        self.m_scan_off = False
        self.waveRam = bytearray(0x20000)   # 128K: the pointer is 17 bits incl. the bank

        self.lastNote: list[str | None] = [None] * self.CHANNELS

        self.CHIP_PERSISTENT_EFFECTS = {"11", "12", "13", "14", "15"}


    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        # 0xD5 pp aa dd
        offset = ((operands[0] & 0x7F) << 8) | operands[1]
        dual = bool(operands[0] & 0x80)
        data = operands[2]

        self.debugPrintCommand(offset, data, dual, ctx)
        self.dualSanityCheck(offset, dual)

        if offset < 0xe0:
            osc = offset & 0x1f

            # remove check_drift and refresh

            match(offset & 0xe0):
                case 0: # freq lo
                    self.m_oscillators[osc].freq &= 0xff00
                    self.m_oscillators[osc].freq |= data
                case 0x20: # freq high
                    self.m_oscillators[osc].freq &= 0x00ff
                    self.m_oscillators[osc].freq |= (data << 8)
                case 0x40: # volume
                    self.m_oscillators[osc].vol = data
                case 0x60: # data, ignore writes
                    pass
                case 0x80: # wavetable pointer
                    self.m_oscillators[osc].wavetblpointer &= 0x10000
                    self.m_oscillators[osc].wavetblpointer |= (data << 8)
                case 0xa0: # oscillator control
                    # skip irqpend
                    self.m_oscillators[osc].control = data
                case 0xc0:  # bank select / wavetable size / resolution
                    if data & 0x40: # bank select, effectively A16 for external addressing
                        self.m_oscillators[osc].wavetblpointer |= 0x10000
                    else:
                        self.m_oscillators[osc].wavetblpointer &= 0xffff

                    self.m_oscillators[osc].wavetblsize = ((data >> 3) & 7)
                    self.m_oscillators[osc].resolution  = (data & 7)
                case _:
                    self.reportUnknownRegister(offset, data, ctx)
        else: # global registers
            match offset:
                case 0xe0:
                    pass # interrupt status
                case 0xe1: # oscillator enable
                    self.m_oscsenabled = ((data >> 1) & 0x1f) + 1
                    self.m_scan_off = False
                case 0xe2: # A/D converter
                    pass
                case _:
                    self.reportUnknownRegister(offset, data, ctx)

    def parse_data_block(self, blockType: int, payload: bytes, ctx: ContextManager):
        if blockType != 0xE1:
            return
        start = int.from_bytes(payload[0:4], "little")
        data = payload[4:]
        self.waveRam[start:start + len(data)] = data
        ctx.debug.write(f"{self.variantName}: {len(data)} bytes of wave RAM at {start:#06x}\n")

    def hz(self, osc: ES5503_osc) -> float:
        return osc.freq * self.CLOCK_SPEED / ES5503_DIVIDER

    def flushRow(self, ctx: ContextManager):
        for ch in range(self.CHANNELS):
            osc = self.m_oscillators[ch]

            # oscillators above the enabled count are never serviced by the scan
            audible = (ch < self.m_oscsenabled) and not (osc.control & 1) and osc.freq

            if audible:
                noteName, detune = hzToNoteName(self.hz(osc))
                self.applyDetune(ch, detune, ctx)
            else:
                noteName = None

            self.writeVolume(ch, osc.vol, ctx)

            self.writeEffect(0, 0x11, self.m_oscsenabled, ctx)
            self.writeEffect(ch, 0x12, (osc.control >> 4) & 7, ctx)
            self.writeEffect(ch, 0x15, (osc.control >> 1) & 3, ctx)
            self.writeEffect(ch, 0x13, osc.wavetblsize, ctx)
            self.writeEffect(ch, 0x14, (osc.wavetblpointer >> 8) & 0xFF, ctx)

            if noteName != self.lastNote[ch]:
                self.lastNote[ch] = noteName
                if noteName is None:
                    self.writeNoteOff(ch, ctx)
                else:
                    self.writeNote(ch, noteName, ctx)

    def finishUp(self, ctx: ContextManager):
        waves = []
        print("Warning: ES5 samples will be broken so unless your song only uses wavetables this won't work until we implement the .fur writer.")
        for index, osc in enumerate(self.m_oscillators):
            length = 2 ** (8 + osc.wavetblsize)
            if length > 256:
                self.reportOnce(index, "wavesize",
                                f"oscillator {index} reads a {length}-sample wave; "
                                f"Furnace caps wavetables at 256 samples, so it was skipped",
                                ctx)
                continue
            start = osc.wavetblpointer & WAVE_MASKS[osc.wavetblsize]
            waves.append(Wavetable(list(self.waveRam[start:start + length]), 255,
                                   f"{self.NAME} osc {index:02}"))
        self.write_wavetable_files(waves, ctx)