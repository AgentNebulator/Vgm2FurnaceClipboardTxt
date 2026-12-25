from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip, Wavetable

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# source: https://ws.nesdev.org/wiki/Sound and MAME


def wSwanHz(divisor: int) -> float:
    # "The resulting frequency is calculated as follows:
    # sample rate = 3072000 Hz / (2048 - divisor)."
    # octave offset (power of 2) determined experimentally
    return (3072000 / (2048 - divisor)) / (2 ** 5)


class WSwan(Chip):
    NAME = "WSwan"

    WAVETABLE_OUTPUT = True

    # turning this off temporarily because it fixes issues
    VOLUME_ZERO_IS_NOTE_OFF = False

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, dualChip, 4)

        self.CHIP_PERSISTENT_EFFECTS = {
            "10", "11", "12", "13", "20"  # all supported effects
        }

        self.CHIP_FURNACE_DEFAULT_EFFECTS = [
            "1100",  # noise disabled
            "1200",  # sweep disabled
            "2001"  # internal speaker at 100% vol
        ]

        self.freq_divisors = [0] * self.CHANNELS
        self.freqs: list[float] = [0] * self.CHANNELS
        self.enabled: list[bool] = [True] * self.CHANNELS

        self.panning_vols = [0] * self.CHANNELS

        self.ch2_sample = False
        self.ch3_sweep = False
        self.ch4_noise = False

        self.wavetable_offset: int = -1
        self.wavetable_offset_dual: int = -1
        self.wavetable_memory = {}  # entries created when needed
        self.wavetable_memory_dual = {}

        self.sweep_amt: int = 0
        self.sweep_ticks: int = 0
        self.noise_tap = False

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        if cmd == 0xBC:
            register = operands[0]
            value = operands[1]

            # why even bother supporting dual
            # i think its literally impossible on real hardware
            dual: bool = bool(register & 0x80)
            register = (register & ~0x80)

            # this offset is on the wiki and maybe removed in VGM logging?
            # since it is otherwise used for dual chip
            register += 0x80

            match register:
                case _ if 0x80 <= register <= 0x87:
                    self.set_freq(register, value, dual, ctx)
                case _ if 0x88 <= register <= 0x8B:
                    if register == 0x89 and self.ch2_sample:
                        self.set_sample(register, value, dual, ctx)
                    else:
                        self.set_panning_vols(register, value, dual, ctx)
                case 0x8C:
                    self.set_sweep_amt(register, value, dual, ctx)
                case 0x8D:
                    self.set_sweep_ticks(register, value, dual, ctx)
                case 0x8E:
                    self.set_noise_control(register, value, dual, ctx)
                case 0x8F:
                    self.set_wavetables(register, value, dual, ctx)
                case 0x90:
                    self.set_channel_modes(register, value, dual, ctx)
                case 0x91:
                    self.set_output_vol(register, value, dual, ctx)
                case 0x94:
                    self.set_voice_panning(register, value, dual, ctx)
                case 0x95:
                    # sound test; unnecessary?
                    ctx.debug.write(
                        "Encounted sound test (assumed unnecessary)\n")
                case 0x9E:
                    self.set_speaker_vol(register, value, dual, ctx)
                case _:
                    self.reportUnknownRegister(register, value, ctx)

        elif cmd == 0xC6:  # write to wavetable memory
            mem_offset = (operands[0] << 8) + operands[1]
            value: int = operands[2]

            dual: bool = bool(mem_offset & 0x80_00)
            mem_offset = (mem_offset & ~0x80_00)

            # wavetable commands only specify bits 6-13, top two not used
            mem_location = (mem_offset & 0b0011_1111_1100_0000) >> 6
            channel = (mem_offset & 0b0000_0000_0011_0000) >> 4
            wave_entry = (mem_offset & 0b0000_0000_0000_1111)

            if not dual:
                if mem_location not in self.wavetable_memory:
                    self.wavetable_memory[mem_location] = [
                        [0] * 16 for _ in range(4)]
                self.wavetable_memory[mem_location][channel][wave_entry] = value
            else:
                if mem_location not in self.wavetable_memory_dual:
                    self.wavetable_memory_dual[mem_location] = [
                        [0] * 16 for _ in range(4)]
                self.wavetable_memory_dual[mem_location][channel][wave_entry] = value
        else:
            raise SystemExit(f"Unknown command to WSwan: {cmd}")  # what

    def set_freq(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch: int = ((reg & 0b110) >> 1) + self.get_dual_offset(dual)

        low: bool = not bool(reg & 0b1)

        if low:
            self.freq_divisors[ch] = (self.freq_divisors[ch] & 0xF00) + data
        else:
            self.freq_divisors[ch] = (data << 8) + \
                (self.freq_divisors[ch] & 0x0FF)

        self.freqs[ch] = wSwanHz(self.freq_divisors[ch])
        self.writeNoteFromHz(ch, self.freqs[ch], ctx)

    def set_sample(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        # TODO: support this
        self.reportOnce(0, "WSwanSample",
                        "Attempted to play sample on WonderSwan. This is not supported yet!", ctx)

    def set_panning_vols(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = reg & 0b11 + self.get_dual_offset(dual)

        # upper nybble left channel, lower nybble right channel
        # same as the furnace effect! no processing needed in theory
        # but if the panning is set to the same value for both channels
        # it makes more sense (to me) to provide it as a volume
        # but this spams a lot of volumes so only write when it changes too

        changed: bool = self.panning_vols[ch] != data
        self.panning_vols[ch] = data

        if changed:
            left = (data & 0b1111_0000) >> 4
            right = data & 0b0000_1111

            if left == right:
                self.writeVolume(ch, right, ctx)
            else:
                # panned volume always relative to full volume
                self.writeVolume(ch, 0xF, ctx)
                self.writeEffect(ch, 0x08, data, ctx)

    def set_sweep_amt(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        self.sweep_amt = data
        self.writeEffect(
            2 + self.get_dual_offset(dual),
            0x12, data, ctx
        )

    def set_sweep_ticks(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        self.sweep_ticks = data
        self.writeEffect(
            2 + self.get_dual_offset(dual),
            0x12, data+1, ctx
        )

    def set_noise_control(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        tap_mode = data & 0b0000_0111
        self.noise_tap = tap_mode+1

        self.writeEffect(3 + self.get_dual_offset(dual),
                         0x11, self.noise_tap, ctx)

    def output_wavetables(self, ctx: ContextManager):
        # this is beautiful in a twisted way
        # reminder that im 99% sure wonderswan dual support is useless
        # so all my jank is for naught
        dual_options = [False]+([True] if self.DUAL else [])

        for dual in dual_options:
            offset = self.wavetable_offset if not dual else self.wavetable_offset_dual
            wavetable_memory = self.wavetable_memory if not dual else self.wavetable_memory_dual

            if offset not in wavetable_memory:
                ctx.debug.write(
                    "WSwan error: set wavetable from invalid memory address\n")
                return
            wavetable_memory = wavetable_memory[offset]

            wavetables = []
            for ch in range(4):
                wave_raw = wavetable_memory[ch]
                # also fix the order in this step
                wave_samples_nested = [
                    [byte & 0x0F, (byte & 0xF0) >> 4] for byte in wave_raw]
                wave_samples = [
                    s for byte in wave_samples_nested for s in byte]

                wavetables.append(
                    Wavetable(wave_samples, 15, f"{self.NAME} wave {ch:02}")
                )

            self.write_wavetable_files(wavetables, ctx)

    def set_wavetables(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ctx.debug.write("Setting wavetables.\n")
        if not dual:
            self.wavetable_offset = data
        else:
            self.wavetable_offset_dual = data

        for ch in self.get_channel_range(dual):
            self.writeEffect(ch, 0x10, ch, ctx)

    def set_channel_modes(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        for i, ch in enumerate(self.get_channel_range(dual)):
            isEnabled = bool(data & (2**i))
            self.enabled[ch] = isEnabled
            if not isEnabled:
                self.writeNoteOff(ch, ctx)

        prev_sample = self.ch2_sample
        prev_sweep = self.ch3_sweep
        prev_noise = self.ch4_noise
        self.ch2_sample = bool(data & 0b0010_0000)
        self.ch3_sweep = bool(data & 0b0100_0000)
        self.ch4_noise = bool(data & 0b1000_0000)

        if prev_sample != self.ch2_sample:
            # TODO: support
            ctx.debug.write(f"Attempted to change {self.variantName} ch2_sample, but this is unsupported.")
            pass

        if prev_sweep != self.ch3_sweep:
            if not self.ch3_sweep:
                self.writeEffect(
                    2 + self.get_dual_offset(dual),
                    0x12, int(self.ch3_sweep), ctx
                )
            else:  # sweep enabled now, write the ticks num
                self.writeEffect(
                    2 + self.get_dual_offset(dual),
                    0x12, self.sweep_ticks, ctx
                )

        if prev_noise != self.ch4_noise:
            if not self.ch4_noise:
                self.writeEffect(
                    3 + self.get_dual_offset(dual),
                    0x11, 0, ctx
                )
            else:
                self.writeEffect(
                    3 + self.get_dual_offset(dual),
                    0x11, self.noise_tap, ctx
                )

    def set_output_vol(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        # there's more data in this write but we don't need it
        # we don't even really need this bc it's speaker exclusive
        # when you get better audio quality on headphone mode
        speaker_amplification = (data & 0b0000_0110) >> 1

        # furnace effect is weird so it's more intuitive for the user
        # from https://github.com/tildearrow/furnace/blob/master/doc/7-systems/wonderswan.md
        match speaker_amplification:
            case 0:
                effect = 8
            case 1:
                effect = 4
            case 2:
                effect = 2
            case 3:
                effect = 1
            case _:
                ctx.debug.write(f"Warning, invalid speaker amplification value {speaker_amplification}! Command was skipped.\n")
                return

        self.place_effect(
            self.get_channel_range(dual),
            0x20, effect, ctx
        )

    def set_voice_panning(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        # voice only relevant to second channel
        ch = 1 + self.get_dual_offset(dual)

        left_channel = data >> 2
        right_channel = data & 0b11

        if left_channel == 0 and right_channel == 0:
            self.writeVolume(ch, 0, ctx)
            return

        # furnace has 15 volumes (and zero) so exactly 50% is impossible
        # either 7 or 8 work idk which one is better
        HALF_VOLUME = 0x7

        if left_channel == 0:
            left_pan = 0x0
        elif left_channel == 0b10:
            left_pan = HALF_VOLUME
        else:
            left_pan = 0xF

        if right_channel == 0:
            right_pan = 0x0
        elif right_channel == 0b10:
            right_pan = HALF_VOLUME
        else:
            right_pan = 0xF

        effect = (left_pan << 4) + right_pan

        self.writeVolume(ch, 0xF, ctx)
        self.writeEffect(ch, 0x08, effect, ctx)

    def set_speaker_vol(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        # "The exact volume levels have not been verified"
        # "This port does not affect the headphone output in any way"
        # so, unimplementable but also does nothing on furnace default settings lol
        ctx.debug.write("Ignored WSwan speaker volume set at register 9E\n")

    def finishUp(self, ctx: ContextManager):
        self.output_wavetables(ctx)
