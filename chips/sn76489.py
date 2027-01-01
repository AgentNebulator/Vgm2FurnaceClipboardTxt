from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip, bit
from furnacehelper import hzToNoteName

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# "Furnace reads the three fixed noise rates from the note's pitch class:
# sms.cpp:334 does value = 2 - (note % 12), so C -> rate 2, C# -> 1, D -> 0.
# Any other pitch class and Furnace skips the write entirely."
FIXED_NOISE_NOTES = ("D-0", "C#0", "C-0")

# https://github.com/mamedev/mame/blob/master/src/devices/sound/sn76496.cpp

class SN76489(Chip):
    NAME = "PSG"  # SN76489, used for Game Gear, Master System, etc.
    FURNACE_CHIP_ID = 0x03

    CHIP_FURNACE_DEFAULT_EFFECTS = {"08FF", "2011"}

    # 20xy retriggers the noise LFSR, so repeats matter!
    CHIP_NON_PERSISTENT_EFFECTS = {"20"}

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 4)

        # chip state
        self.m_register: list[int]      = [0] * 8 * self.CHIP_COUNT
        self.m_last_register: list[int] = [-1] * self.CHIP_COUNT
        self.m_stereo_mask: list[int]   = [0xFF] * self.CHIP_COUNT

        # configuration
        self.variantName        = "SN76489"
        self.m_sega_style_psg   = False # "Sega-specific behavior for zero frequency, initial register, and preloaded volume"
        self.m_ncr_style_psg    = False # "ignore writes to registers 1, 3, 5, 6, 7 when bit 7 is low"
        self.toneDivider        = 64
        self.noiseDivider       = 60
        self.m_stereo           = False

        # helpers
        self.lastNote: list[str | None] = [None] * self.CHANNELS
        self.noiseCtlWritten: list[bool] = [True] * self.CHIP_COUNT

    def psgHz(self, period):
        # period must be greater than 0
        return self.CLOCK_SPEED / (self.toneDivider * period)

    def noiseHz(self, period):
        return self.CLOCK_SPEED / (self.noiseDivider * period)

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        if cmd in (0x4F, 0x3F):
            # Game Gear stereo
            self.m_stereo_mask[1 if cmd == 0x3F else 0] = operands[0]
            return
        dual = cmd == 0x30
        # SN7 is the only one where duality comes from command type and not register
        data = operands[0]

        base = 8 if dual else 0

        if data & 0x80:
            # low nibble is register
            register = (data & 0x70) >> 4
            self.m_last_register[int(dual)] = register
            # remove m_RNG + m_output branch, variables not need
            self.m_register[register+base] = (self.m_register[register+base] & 0x3f0) | (data & 0x0f)
        else:
            register = self.m_last_register[int(dual)]
            # Really really weird commented-out thing in the original MAME I'm just not including here

        self.debugPrintCommand(register, data, dual, ctx)
        self.dualSanityCheck(register, dual)

        match register:
            case 0 | 2 | 4: # tone 0 / 1 / 2 frequency
                if (data & 0x80) == 0:
                    self.m_register[register+base] = (self.m_register[register+base] & 0x0f) | ((data & 0x3f) << 4)
                # don't care about m_period branches

            case 1 | 3 | 5 | 7: # tone 0 / 1 / 2 volume, noise 3 volume
                if (data & 0x80) == 0:
                    self.m_register[register+base] = (self.m_register[register+base] & 0x3f0) | (data & 0x0f)

            case 6: # noise frequency and mode
                self.noiseCtlWritten[int(dual)] = True
                
                if (data & 0x80) == 0: # malformed case
                    self.reportOnce(3, "67",f"sn76496_base_device: write to reg 6 with bit 7 clear; data was {self.m_register[6+base]:3X}x, new write is {data:2X}!\n", ctx)
                    self.m_register[register+base] = (self.m_register[register+base] & 0x3f0) | (data & 0x0f)
                # N/512,N/1024,N/2048,Tone #3 output removed
            case _:
                self.reportUnknownRegister(register, data, ctx)

    def channelAttenuation(self, localChannel: int, regOffset: int) -> int:
        whichChip = regOffset // 8
        if self.m_stereo and not self.m_stereo_mask[whichChip] & (0x11 << localChannel):
            return 0xF
        return self.m_register[regOffset + localChannel * 2 + 1]

    def tonePeriod(self, localChannel: int, regOffset: int) -> int | None:
        period = self.m_register[regOffset + localChannel * 2]
        if period != 0:
            return period
        # MAME: a written 0 becomes 0x400 unless the chip is Sega-style,
        # where the counter degenerates and there's no usable note
        return None if self.m_sega_style_psg else 0x400

    def noiseSettings(self, localChannel: int, regOffset: int) -> tuple[int | None, str | None, int]:
        # return period of noise, 20xy
        noiseRegister = self.m_register[localChannel * 2 + regOffset]
        rate = noiseRegister & 0x03  # bits 0-1
        mode = bit(noiseRegister, 2)

        noteName = None
        if rate == 3:
            # use channel 2's period
            chainPeriod = self.tonePeriod(2, regOffset)
            # in MAME this would be chainPeriod * 2, but Furnace just writes it 1:1.
            period = chainPeriod if chainPeriod else None
        else:
            period = None
            noteName = FIXED_NOISE_NOTES[rate]

        x = 1 if rate == 3 else 0
        xy = (x << 4) | mode

        return period, noteName, xy

    def panning(self, localChannel: int, whichChip: int) -> tuple[int, int]:
        mask = self.m_stereo_mask[whichChip]
        left = 0xF if bit(mask, 4 + localChannel) else 0
        right = 0xF if bit(mask, localChannel) else 0
        if not (left or right):
            return 0xF, 0xF  # just set volume to 0 instead
        return left, right

    def flushRow(self, ctx: ContextManager):
        for channel in range(self.CHANNELS):
            whichChip, localChannel = divmod(channel, self.BASE_CHANNELS)
            regOffset = whichChip * 8
            attenuation = self.channelAttenuation(localChannel, regOffset)
            self.writeVolume(channel, 0xF - attenuation, ctx)

            noteName = None
            if localChannel < 3:  # tone
                period = self.tonePeriod(localChannel, regOffset)
            else:  # noise
                period, noteName, xy = self.noiseSettings(localChannel, regOffset)
                if self.noiseCtlWritten[whichChip]:
                    self.writeEffect(channel, 0x20, xy, ctx)
                    self.noiseCtlWritten[whichChip] = False

            if period:
                hz = self.psgHz(period) if localChannel < 3 else self.noiseHz(period)
                noteName, detune = hzToNoteName(hz)
                self.applyDetune(channel, detune, ctx)

            if noteName != self.lastNote[channel]:
                self.lastNote[channel] = noteName
                if noteName is None:
                    self.writeNoteOff(channel, ctx)
                else:
                    self.writeNote(channel, noteName, ctx)

            if self.m_stereo:
                left, right = self.panning(localChannel, whichChip)
                self.writeEffect(channel, 0x08, (left << 4) | right, ctx)


    def configureFromHeader(self, headers: bytes, ctx: ContextManager):
        # Figure out what type of SN7 this is
        clock = int.from_bytes(headers[0x0C:0x10], "little")
        feedback = int.from_bytes(headers[0x28:0x2A], "little")  # 0x28: SN76489 feedback (16 bits)
        width = headers[0x2A]
        flags = headers[0x2B]   # 0x2B: SN76489 Flags (8 bits)

        # "For version 1.01 and earlier files, the feedback pattern should be
        #  assumed to be 0x0009" / "...the shift register width should be
        #  assumed to be 16". Zero also means the field was simply omitted.
        if not feedback:
            feedback = 0x0009
        if not width:
            width = 0x10


        self.m_sega_style_psg   = not bit(flags,0)  # "bit 0: frequency 0 is 0x400"

        if self.m_sega_style_psg:
            # MAME sn76496.cpp:242
            # power on with volume reg at 0xF (silent)
            # volume register at 0xF, i.e. silent, not at full volume
            for c in range(self.CHIP_COUNT):
                for localCh in range(4):
                    self.m_register[c * 8 + localCh * 2 + 1] = 0xF
            for chip in range(self.CHIP_COUNT):
                # Sega VDP PSG defaults to selected period reg for 2nd channel
                self.m_last_register[chip] = 3

        self.m_stereo           = not(bit(flags,2)) # "bit 2 stereo on/off (on when bit clear)"
        # "bit 3: /8 Clock Divider on/off (on when bit clear)"
        if bool(bit(flags,3)):
            self.toneDivider = 8
            self.noiseDivider = 7.5
        else:
            self.toneDivider = 64

        # "bit 4: XNOR noise feedback (used by NCR8496)"
        self.m_ncr_style_psg = bool(bit(flags,4))

        if not self.m_ncr_style_psg:
            # Unless we do this, the custom noise will sound horrible and incorrect
            self.addFlag("noPhaseReset", "true",
                         "Tick \"Disable noise period change phase reset\" in the Chip Manager.")

        assert not clock & 0x80000000

        match width:
            case 0x0F:  # 15-bit LFSR, feedback mask 0x4000
                if bit(flags, 3):
                    self.setChipType(8, "SN94624")
                else:
                    self.setChipType(1, "SN76489")

            case 0x10:  # 16-bit LFSR, feedback mask 0x8000
                if feedback == 0x0009:
                    self.noiseDivider = 64
                    if self.m_stereo:
                        self.setChipType(3, "Game Gear")
                    else:
                        self.setChipType(0, "Sega VDP")
                elif feedback == 0x0022:
                    # "if Tandy noise mode enabled" -> bit 1 splits the two
                    if self.m_ncr_style_psg and not bit(flags, 1):
                        self.setChipType(7, "PSSJ-3")
                    else:
                        self.setChipType(6, "NCR8496")
                else:
                    print(f"{self.NAME}: unrecognised 16-bit feedback pattern "
                          f"{feedback:#06x}; assuming {self.variantName}.")

            case 0x11:  # 17-bit LFSR, feedback mask 0x10000
                if bit(flags, 3):
                    self.setChipType(9, "SN76494")
                else:
                    # SN76496 is "identical in operation to the SN76489A"
                    self.setChipType(4, "SN76489A")

            case _:
                print(f"{self.NAME}: unrecognised shift register width {width}; "
                      f"assuming {self.variantName}.")

class T6W28(SN76489):
    NAME = "T6W28"
    CHIP_FURNACE_DEFAULT_EFFECTS = {"08FF", "2001"} # slightly different default noise mode default
    FURNACE_CHIP_ID = 0xBF

    def __init__(self, clockSpeed: int, _dualChip: bool):
        super().__init__(clockSpeed, False)

        # Chip state
        self.m_register = [0] * 16  # two banks of 8, not two chips
        self.m_last_register = [0] * 2  # one latch per bank

        # Configuration
        self.variantName = self.NAME
        self.m_sega_style_psg = True
        self.m_stereo = True
        self.toneDivider = 16
        self.noiseDivider = 15

    def channelAttenuation(self, localChannel: int, _regOffset: int) -> int:
        return min(self.m_register[localChannel * 2 + 1],
                   self.m_register[8 + localChannel * 2 + 1])


    def noiseSettings(self, _localChannel, _regOffset):
        # return period of noise, 20xy
        rate = self.m_register[8 + 6] & 3
        if rate == 3:
            period = self.m_register[8 + 4]
        else:
            period = 1 << (4 + rate)
            # Couldn't find any instances of this actually happening in VGMs but keeping this branch here just in case.
        mode = bit(self.m_register[8 + 6], 2)
        return period, None, mode

    def panning(self, localChannel, _whichChip) -> tuple[int, int]:
        attenL = self.m_register[localChannel * 2 + 1]      # in first bank
        attenR = self.m_register[8 + localChannel * 2 + 1]  # in second bank

        volL, volR = 0xF - attenL, 0xF - attenR
        outVol = max(volL, volR)    # intuit the volume overall

        return 0xF - (outVol - volL), 0xF - (outVol - volR) # panning should always have one side be 0xF

    def configureFromHeader(self, _headers: bytes, _ctx: ContextManager):
        # No different variants to configure
        pass

    def dualSanityCheck(self, register: int, isDualCommand: bool):
        # Different semantics on 0x30 so we don't need to do this
        pass
