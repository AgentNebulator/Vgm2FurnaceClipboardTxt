from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip, bit, Wavetable
from furnacehelper import NOTE_NAMES, hzToNoteName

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

    FURNACE_DEFAULT_EFFECTS = [
        "1100",  # noise disabled
        "1200",  # sweep disabled
        ""
    ]

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 4, dualChip)

        self.PERSISTENT_EFFECTS = Chip.BASE_PERSISTENT_EFFECTS | {
            "10", "11", "12", "13", "20"  # all supported effects
        }

        self.freq_divisors = [0] * self.CHANNELS
        self.freqs = [0] * self.CHANNELS
        self.enabled = [True] * self.CHANNELS

        self.panning_vols = [0] * self.CHANNELS

        self.ch2_sample = False
        self.ch3_sweep = False
        self.ch4_noise = False

        self.sweep_amt: int = 0
        self.sweep_ticks: int = 0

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
                    self.set_noise_mode(register, value, dual, ctx)
                case 0x8F:
                    self.set_wavetable_addr(register, value, dual, ctx)
                case 0x90:
                    self.set_channel_modes(register, value, dual, ctx)
                case 0x91:
                    self.set_output_vols(register, value, dual, ctx)
                case 0x94:
                    self.set_voice_vol(register, value, dual, ctx)
                case 0x95:
                    # sound test; unnecessary?
                    ctx.debug.write("Encounted sound test\n")
                case 0x9E:
                    self.set_speaker_vol(register, value, dual, ctx)

        elif cmd == 0xC6:
            mem_offset = (operands[0] << 8) + operands[1]
            value: int = operands[2]
            # print(f"Unhandled write to {mem_offset}, {value}")
        else:
            # what
            raise SystemExit("Unknown command to WSwan")

    def set_freq(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = ((reg & 0b110) >> 1) + self.get_dual_offset(dual)

        low: bool = not bool(reg & 0b1)

        if low:
            self.freq_divisors[ch] = (self.freq_divisors[ch] & 0xF00) + (data)
        else:
            self.freq_divisors[ch] = (data << 8) + \
                (self.freq_divisors[ch] & 0x0FF)

        self.freqs[ch] = wSwanHz(self.freq_divisors[ch])
        self.writeNoteFromHz(ch, self.freqs[ch], ctx)

    def set_sample(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        print("Attempted to play sample on WonderSwan. This is not supported!")

    def set_panning_vols(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = reg & 0b11 + self.get_dual_offset(dual)

        # upper nybble left channel, lower nybble right channel
        # same as the furnace effect! no processing needed in theory
        # but if the panning is set to the same value for both channels
        # it makes more sense (to me) to provide it as a volume
        # but this spams a lot of volumes so only write when it changes too

        prev_panning_vol = self.panning_vols[ch]
        self.panning_vols[ch] = data
        changed: bool = prev_panning_vol == data

        if changed:
            left = (data & 0b1111_0000) >> 4
            right = data & 0b0000_1111

            if left == right:
                self.writeVolume(ch, right, ctx)
            else:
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

    def set_noise_mode(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        pass

    def set_wavetable_addr(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        pass

    def set_channel_modes(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        for i, ch in enumerate(self.get_channel_range(dual)):
            enabled = bool(data & (2**i))
            self.enabled[ch] = enabled
            if not enabled:
                self.writeNoteOff(ch, ctx)

        self.ch2_sample = bool(data & 0b0010_0000)
        self.ch3_sweep = bool(data & 0b0100_0000)
        self.ch4_noise = bool(data & 0b1000_0000)

        if not self.ch3_sweep:
            self.writeEffect(
                2 + self.get_dual_offset(dual),
                0x12, 0, ctx
            )
        if not self.ch4_noise:
            self.writeEffect(
                3 + self.get_dual_offset(dual),
                0x11, 0, ctx
            )

    def set_output_vols(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        pass

    def set_voice_vol(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        pass

    def set_speaker_vol(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        pass
