from __future__ import annotations
from typing import TYPE_CHECKING
from chips.base import Chip

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager


def ssgHz(period, clock, divider=32):
    return 0 if period < 1 else clock / (divider * period)


def fmHz(fnum: int, block: int, clock: int) -> float:
    return fnum * (2 ** block) * (clock / 144) / (2 ** 20)


# Main sources:
# https://dn720006.ca.archive.org/0/items/bitsavers_yamahaYM22_3373139/YM2203_198911.pdf
# https://github.com/tildearrow/furnace/blob/master/doc/7-systems/ym2203.md
# https://github.com/tildearrow/furnace/blob/master/doc/4-instrument/fm-opn.md

class YM2203(Chip):
    NAME = "YM2203"
    INSTRUMENT_OUTPUT = True

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 6, dualChip)

        # internal order differs from expected order
        self.OPERATORS: list[int] = [0, 2, 1, 3]

        self.psg_freqs: list[int] = [0] * self.CHANNELS
        self.psg_vols: list[int] = [0] * self.CHANNELS

        self.fm_num_high: list[int] = [0] * self.CHANNELS
        self.fm_num_low: list[int] = [0] * self.CHANNELS
        self.fm_w: list[int] = [0] * self.CHANNELS
        self.fm_block: list[int] = [0] * self.CHANNELS
        self.fm_freqs: list[int] = [0] * self.CHANNELS

        self.fmi_detune: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_multiple: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_total_level: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_key_scale: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_attack: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_decay: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_sustain: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_sustain_level: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_release: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_ssg_envelope: list[[int, int, int, int]] = [
            [0, 0, 0, 0]] * self.CHANNELS
        self.fmi_feedback: list[int] = [0] * self.CHANNELS
        self.fmi_algorithm: list[int] = [0] * self.CHANNELS

        self.shown_instruments = False

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        data = operands[1]

        dual = cmd == 0xA5

        ctx.debug.write(f"YM2203 write: reg {register:#02x}, "
                        f"data {data:08b} (dual: {dual})\n")

        if dual and not self.DUAL:
            raise SystemExit(
                f"Malformed!!! Not dual chip, but writing to register {
                    register}."
            )

        match register:
            # frequencies, psg channels
            case _ if 0x00 <= register <= 0x05:
                self.set_ssg_freq(register, data, dual, ctx)

            # volume, psg channels
            case _ if 0x08 <= register <= 0x0A:
                self.set_ssg_vol(register, data, dual, ctx)

            # mode set & timer control
            case 0x27:
                # TODO: handle this... oh boy... handle this......
                # extended 3rd channel gonna make me refactor everything again
                mode = (data & 0b1100_0000) >> 6
                if mode == 0b10:
                    print(
                        "WARNING!!! CSM mode enabled on YM2203. "
                        "This is not supported, and data will be ignored."
                    )
                elif mode != 0b00:
                    print(
                        "WARNING!!! Ext 3rd channel mode enabled on YM2203. "
                        "This is not supported, and data will be ignored."
                    )

                ctx.debug.write(f"Set mode to {mode:#02x} (ignored).\n")

            # operators on/off, fm channels
            case 0x28:
                # src: ymfm src/ymfm_opn.cpp:176–185

                # Furnace just supports this as is! Yay
                channel: int = data & 0b0000_0011
                # get those bits then discard the rest
                opmask = (data & 0b1111_0000) >> 4

                # "60XX: Set operator mask (bits 0-3)"
                self.writeEffect(channel, 0x60, opmask, ctx)

            # fm channel instrument parameters
            case _ if (0x30 <= register <= 0x9F) or (0xB0 <= register <= 0xB2):
                self.set_fm_instrument_param(register, data, dual, ctx)

            # frequencies, fm channels
            case _ if 0xA0 <= register <= 0xA6:
                if not self.shown_instruments:
                    self.print_fm_instruments(ctx)
                    for ch in range(3):
                        self.gen_furnace_instrument(ch, ctx)
                self.set_fm_freq(register, data, dual, ctx)

            case _ if 0xA8 <= register <= 0xAE:
                ctx.debug.write(
                    "Write to extended 3rd channel mode registers (ignored).\n"
                )

            case _:
                # TODO: handle the rest (well, the relevant ones)
                ctx.debug.write("Unsupported register write!\n")

    def set_ssg_freq(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = int(reg >> 1) + 3 + (dual*6)
        if reg % 2 == 0:
            self.psg_freqs[ch] = (
                (self.psg_freqs[ch] & 0xF00) | (
                    data & 0x0FF)       # - fine
            )
        else:
            self.psg_freqs[ch] = (
                # - coarse
                ((data << 8) & 0xF00) | (self.psg_freqs[ch] & 0x0FF)
            )

        hz = ssgHz(self.psg_freqs[ch], self.CLOCK_SPEED)
        if hz > 0:
            self.writeNoteFromHz(ch, hz, ctx, 4)

    def set_ssg_vol(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = (reg >> 3) + 3 + (dual*6)
        self.psg_vols[ch] = data & 0b00001111
        self.writeVolume(ch, self.psg_vols[ch], ctx)

    # TODO: this logic might be technically incorrect iirc
    # because it uses Key On/Off for note boundaries which isn't handled
    # but it's good enough for now
    def set_fm_freq(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = (reg & 0b00000011) + (dual*6)

        if reg & 0b11111100 == 0b10100000:
            self.fm_num_low[ch] = data
        else:
            self.fm_num_high[ch] = data

        self.fm_w[ch] = self.fm_num_low[ch] + \
            ((self.fm_num_high[ch] & 0b00000111) << 8)
        self.fm_block[ch] = (self.fm_num_high[ch] & 0b00111000) >> 3
        self.fm_freqs[ch] = self.fm_w[ch] * \
            (2**self.fm_block[ch])

        instrument = ch if not dual else ch-2

        hz = fmHz(self.fm_freqs[ch], self.fm_block[ch], self.CLOCK_SPEED)
        if hz > 0:
            self.writeNoteFromHz(ch, hz, ctx, instrument)

    def set_fm_instrument_param(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = reg & 0b00000011
        op = self.OPERATORS[(reg & 0b00001100) >> 2]
        param = (reg & 0xF0) >> 4

        # no newline is intentional! i add more to the line later
        ctx.debug.write(f"Instrument param set: channel {ch}, operator {op}: ")

        match param:
            case 0x3:  # detune and multiplier
                detune = (data & 0b01110000) >> 4
                multiple = (data & 0b00001111)
                self.fmi_detune[ch][op] = detune
                self.fmi_multiple[ch][op] = multiple

                ctx.debug.write(f"{detune=}, {multiple=}\n")

            case 0x4:  # total level
                total_level = (data & 0b01111111)
                self.fmi_total_level[ch][op] = total_level

                ctx.debug.write(f"{total_level=}\n")
            case 0x5:  # key scale and attack
                key_scale = (data & 0b11000000) >> 6
                attack = data & 0b00011111

                self.fmi_key_scale[ch][op] = key_scale
                self.fmi_attack[ch][op] = attack

                ctx.debug.write(f"{key_scale=}, {attack=}\n")
            case 0x6:  # decay
                decay = data & 0b00011111

                self.fmi_decay[ch][op] = decay

                ctx.debug.write(f"{decay=}\n")
            case 0x7:  # sustain
                sustain = data & 0b00011111

                self.fmi_sustain[ch][op] = sustain

                ctx.debug.write(f"{sustain=}\n")
            case 0x8:  # sustain level and release
                sustain_level = (data & 0b11110000) >> 4
                release = data & 0b00001111

                self.fmi_sustain_level[ch][op] = sustain_level
                self.fmi_release[ch][op] = release

                ctx.debug.write(f"{sustain_level=}, {release=}\n")
            case 0x9:  # ssg envelope
                ssg_envelope = data & 0b00001111

                self.fmi_ssg_envelope[ch][op] = ssg_envelope

                ctx.debug.write(f"{ssg_envelope=}\n")
            case 0xA:  # feedback and algorithm (applies to all operators)
                feedback = (data & 0b000111000) >> 3
                algorithm = data & 0b00000111

                self.fmi_feedback[ch] = feedback
                self.fmi_algorithm[ch] = algorithm

                ctx.debug.write(f"{feedback=}, {algorithm=}\n")

    def gen_furnace_instrument(self, ch: int, ctx: ContextManager):
        # SOURCE: https://github.com/tildearrow/furnace/blob/master/papers/newIns.md
        # and manual experimentation to determine what parameters are on YM2203
        # this could be more efficient but i wanted it to be readable

        file_data = bytearray(12+37)    # size of header + fm
        file_data[0:4] = b"FINS"        # format magic
        file_data[4:6] = [0xE8, 0x0]    # version (232)
        file_data[6:8] = [0x1, 0x0]     # type (1, FM)
        file_data[8:10] = b"FM"         # feature code
        file_data[10:12] = [0x25, 0x0]  # remaining length (37 bytes)

        # upper bits all ops enabled, lower bits 4 ops
        file_data[12] = 0b1111_0100
        # |x| ALG |x| FB  |
        file_data[13] = (self.fmi_algorithm[ch] << 4) + self.fmi_feedback[ch]
        # buncha stuff not on the YM2203
        file_data[14:17] = [0x0, 0x0, 0x0]

        offset = 17
        op_block = 8
        for op in self.OPERATORS:
            index = offset + (op * op_block)
            # |r| D T |  MULT |
            # r is not on the YM2203 that i can tell
            file_data[index] = (self.fmi_detune[ch][op] <<
                                4) + self.fmi_multiple[ch][op]
            # |s|     T L     |
            # s also not on YM2203
            file_data[index+1] = self.fmi_total_level[ch][op]
            # |R S|v|   A R   |
            # RS is key scale, v not on YM2203
            file_data[index+2] = (self.fmi_key_scale[ch]
                                  [op] << 6) + self.fmi_attack[ch][op]
            # |A|KSL|   D R   |
            # A is AM, it's in the editor but does nothing on YM2203
            file_data[index+3] = self.fmi_decay[ch][op]
            # |e|KVS|   D2R   |
            # KVS was always 10 from my testing
            file_data[index+4] = 0b0100_0000 + self.fmi_sustain[ch][op]
            # |  S L  |  R R  |
            file_data[index+5] = (self.fmi_sustain_level[ch]
                                  [op] << 4) + self.fmi_release[ch][op]
            # |  DVB  |  SSG  |
            file_data[index+6] = self.fmi_ssg_envelope[ch][op]
            # | DAM |DT2| W S |
            # none of these on the YM2203
            file_data[index+7] = 0x0

        self.write_instrument_file(ch, file_data, ctx)

    def print_fm_instruments(self, ctx: ContextManager):
        channels = [0, 1, 2]
        if self.DUAL:
            channels += [6, 7, 8]

        ctx.debug.write("-=- Instrument Info -=-\n\n")

        for ch in channels:
            ctx.debug.writelines([
                f"Channel {ch}:\n",
                f"Feedback: {self.fmi_feedback[ch]}\n",
                f"Algorithm: {self.fmi_algorithm[ch]}\n",
            ])
            for op in range(4):
                env_active: bool = self.fmi_ssg_envelope[ch][op] >= 8
                env_mode: int = max(self.fmi_ssg_envelope[ch][op]-8, 0)

                ctx.debug.writelines([
                    f"Operator {op+1}\n",
                    f"> Total level: {self.fmi_total_level[ch][op]}\n",
                    f"> SSG envelope: {env_active}, mode {env_mode}\n",
                    f"> Attack: {self.fmi_attack[ch][op]}\n",
                    f"> Decay: {self.fmi_decay[ch][op]}\n",
                    f"> Sustain level: {self.fmi_sustain_level[ch][op]}\n",
                    f"> Sustain: {self.fmi_sustain[ch][op]}\n",
                    f"> Release: {self.fmi_release[ch][op]}\n",
                    f"> Detune: {self.fmi_detune[ch][op]-3}\n",
                    f"> Multiplier: {self.fmi_multiple[ch][op]}\n",
                    f"> Key scale: {self.fmi_key_scale[ch][op]}\n",
                    "\n",
                ])

            ctx.debug.write("-=- End Instrument Info -=-\n")

        self.shown_instruments = True
