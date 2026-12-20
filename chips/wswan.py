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


class Channel():
    def __init__(self):
        pass


class WSwan(Chip):
    NAME = "WSwan"

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 4, dualChip)

        self.freq_divisors = [0] * self.CHANNELS
        self.freqs = [0] * self.CHANNELS

        self.ch2_voice = False

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):

        if cmd == 0xBC:
            register = operands[0]
            value = operands[1]

            dual: bool = bool(register & 0x80)
            register = (register & ~0x80)

            # this offset is on the wiki and maybe removed in VGM logging?
            # since it is otherwise used for dual chip
            register += 0x80

            match register:
                case _ if 0x80 <= register <= 0x87:
                    self.set_freq(register, value, dual, ctx)
                # case _ if 0x88 <= register <= 0x8B:
                #     if register == 0x89 and self.ch2_voice:
                #         self.set_sample(register, value, dual, ctx)
                #     else:
                #         self.set_panning_vols(register, value, dual, ctx)
                # case 0x8C:
                #     self.set_sweep_amt(register, value, dual, ctx)
                # case 0x8D:
                #     self.set_sweep_ticks(register, value, dual, ctx)
                # case 0x8E:
                #     self.set_noise_mode(register, value, dual, ctx)
                # case 0x8F:
                #     self.set_wavetable_addr(register, value, dual, ctx)
                # case 0x90:
                #     self.set_channel_modes(register, value, dual, ctx)
                # case 0x91:
                #     self.set_output_vols(register, value, dual, ctx)
                # case 0x94:
                #     self.set_voice_vol(register, value, dual, ctx)
                # case 0x95:
                #     # sound test; unnecessary?
                #     ctx.debug.write("Encounted sound test\n")
                # case 0x9E:
                #     self.set_speaker_vol(register, value, dual, ctx)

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
