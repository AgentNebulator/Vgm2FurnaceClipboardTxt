from __future__ import annotations
from typing import TYPE_CHECKING
from enum import StrEnum, auto
from chips.base import Chip, Instrument

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# Main sources:
# https://dn720006.ca.archive.org/0/items/bitsavers_yamahaYM22_3373139/YM2203_198911.pdf
# https://github.com/tildearrow/furnace/blob/master/doc/7-systems/ym2203.md
# https://github.com/tildearrow/furnace/blob/master/doc/4-instrument/fm-opn.md
# and because Yamaha are vagueposters the AY-3-8910 datasheet is also useful for the SSG portion:
# https://ia600509.us.archive.org/20/items/General_Instrument_AY-3-8910/General_Instrument_AY-3-8910.pdf


def ssgHz(period, clock, divider=32):
    return 0 if period < 1 else clock / (divider * period)


def fmHz(fnum: int, block: int, clock: int) -> float:
    # extremely scary that the block is not necessary at all
    # tested with a VGM exported from furnace, containing every note
    # all of them were correct
    return (fnum * (clock / 144) / (2 ** 20))


# internal order differs from expected order
OPERATOR_INDEXES: list[int] = [0, 2, 1, 3]

PSG_CHANNELS = [3, 4, 5]
PSG_CHANNELS_DUAL = [9, 10, 11]

# if it tries to write more than this many instrument effects on a line,
# we need a new file
INSTRUMENT_EFFECT_THRESHOLD = 2


class OPNInstrument(Instrument):
    def __init__(self):
        self.detune = [0, 0, 0, 0]
        self.multiplier = [0, 0, 0, 0]
        self.total_level = [0, 0, 0, 0]
        self.key_scale = [0, 0, 0, 0]
        self.attack = [0, 0, 0, 0]
        self.decay = [0, 0, 0, 0]
        self.sustain = [0, 0, 0, 0]  # this is also called "decay 2" or "D2"
        self.sustain_level = [0, 0, 0, 0]
        self.release = [0, 0, 0, 0]
        self.ssg_envelope = [0, 0, 0, 0]

        self.feedback = 0
        self.algorithm = 0

    def get_instrument_data(self, ctx: ContextManager) -> bytearray:
        # SOURCE: https://github.com/tildearrow/furnace/blob/master/papers/newIns.md
        # and manual experimentation to determine what parameters are on YM2203
        # this could be more efficient but i wanted it to be readable

        data = bytearray(12+37)    # size of header + fm feature

        data[0:4] = b"FINS"        # format magic
        data[4:6] = [0xE8, 0x0]    # version (232)
        data[6:8] = [0x1, 0x0]     # type (1, FM)
        data[8:10] = b"FM"         # feature code
        data[10:12] = [0x25, 0x0]  # remaining length (37 bytes)
        # upper bits all ops enabled, lower bits 4 ops
        data[12] = 0b1111_0100
        # |x| ALG |x| FB  |
        data[13] = (self.algorithm << 4) + self.feedback
        # buncha stuff not on the YM2203
        data[14:17] = [0x0, 0x0, 0x0]

        ctx.debug.writelines([
            f"Feedback: {self.feedback}\n",
            f"Algorithm: {self.algorithm}\n",
        ])

        offset = 17
        op_block = 8

        # doesn't use OPERATOR_INDEXES because
        # .fui has the same internal order:
        # 0, 2, 1, 3
        for op in range(4):
            index = offset + (op * op_block)
            # |r| D T |  MULT |
            # r is not on the YM2203 that i can tell
            data[index] = (self.detune[op] << 4) + self.multiplier[op]
            # |s|     T L     |
            # s also not on YM2203
            data[index+1] = self.total_level[op]
            # |R S|v|   A R   |
            # RS is key scale, v not on YM2203
            data[index+2] = (self.key_scale[op] << 6) + self.attack[op]
            # |A|KSL|   D R   |
            # A is AM, it's in the editor but does nothing on YM2203
            data[index+3] = self.decay[op]
            # |e|KVS|   D2R   |
            # KVS was always 10 from my testing
            data[index+4] = 0b0100_0000 + self.sustain[op]
            # |  S L  |  R R  |
            data[index+5] = (self.sustain_level[op] << 4) + self.release[op]
            # |  DVB  |  SSG  |
            data[index+6] = self.ssg_envelope[op]
            # | DAM |DT2| W S |
            # none of these on the YM2203
            data[index+7] = 0x0

            # debug output
            env_active: bool = self.ssg_envelope[op] >= 8
            env_mode: int = max(self.ssg_envelope[op]-8, 0)

            ctx.debug.writelines([
                f"Operator {op+1}\n",
                f"> Total level: {self.total_level[op]}\n",
                f"> SSG envelope: {env_active}, mode {env_mode}\n",
                f"> Attack: {self.attack[op]}\n",
                f"> Decay: {self.decay[op]}\n",
                f"> Sustain level: {self.sustain_level[op]}\n",
                f"> Sustain: {self.sustain[op]}\n",
                f"> Release: {self.release[op]}\n",
                f"> Detune: {self.detune[op]-3}\n",
                f"> Multiplier: {self.multiplier[op]}\n",
                f"> Key scale: {self.key_scale[op]}\n",
                "\n",
            ])

        return data


class SSGMode(StrEnum):
    TONE = auto()
    NOISE = auto()
    ENV = auto()


class YM2203(Chip):
    NAME = "YM2203"
    INSTRUMENT_OUTPUT = True

    FURNACE_DEFAULT_EFFECTS = [
        "2000",  # SSG tone on, noise off, env off
        "600F",  #
    ]

    PERSISTENT_EFFECTS = {
        "20"  # SSG channel mode
    }

    def __init__(self, clockSpeed: int, dualChip: bool):
        super().__init__(clockSpeed, 6, dualChip)

        self.psg_freqs: list[int] = [0] * self.CHANNELS
        self.psg_vols: list[int] = [0] * self.CHANNELS

        self.psg_modes: dict[SSGMode, bool] = {
            SSGMode.TONE: True,
            SSGMode.NOISE: False,
            SSGMode.ENV: False
        }
        self.psg_modes_dual: dict[SSGMode, int] = {
            SSGMode.TONE: True,
            SSGMode.NOISE: False,
            SSGMode.ENV: False
        }

        self.fm_num_high: list[int] = [0] * self.CHANNELS
        self.fm_num_low: list[int] = [0] * self.CHANNELS
        self.fm_w: list[int] = [0] * self.CHANNELS
        self.fm_block: list[int] = [0] * self.CHANNELS
        self.fm_freqs: list[int] = [0] * self.CHANNELS
        self.fm_op_masks: list[int] = [0] * self.CHANNELS

        self.fm_channels = [0, 1, 2] + ([6, 7, 8] if self.DUAL else [])
        self.fm_instruments: list[OPNInstrument] = [
            OPNInstrument() for _ in range(self.CHANNELS)]

        # fm instrument file tracking
        self.WRITTEN_INSTRUMENTS: list[bool] = [
            False for _ in range(self.CHANNELS)]

        self.INSTRUMENT_NUMS: list[int] = [-1] * self.CHANNELS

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
            # frequencies, ssg channels
            case _ if 0x00 <= register <= 0x05:
                self.set_psg_freq(register, data, dual, ctx)

            # noise frequency, ssg channels
            case 0x6:
                self.set_psg_noise(register, data, dual, ctx)

            # enable/disable noise and tone, ssg channels
            case 0x7:
                self.set_psg_mixer(register, data, dual, ctx)

            # volume & envelope active, ssg channels
            case _ if 0x08 <= register <= 0x0A:
                self.set_psg_vol(register, data, dual, ctx)

            # ssg envelope period
            case _ if 0x0B <= register <= 0x0C:
                self.set_psg_env(register, data, dual, ctx)

            case 0x0D:
                self.set_psg_env_shape(register, data, dual, ctx)

            # mode set & timer control
            case 0x27:
                # TODO: handle this... should be viable now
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
                self.set_fm_op_mask(register, data, dual, ctx)

            # fm channel instrument parameters
            case _ if (0x30 <= register <= 0x9F) or (0xB0 <= register <= 0xB2):
                self.set_fm_instrument_param(register, data, dual, ctx)

            # frequencies, fm channels
            case _ if 0xA0 <= register <= 0xA6:
                self.set_fm_freq(register, data, dual, ctx)

            # frequencies, extended / csm 3rd channel
            case _ if 0xA8 <= register <= 0xAE:
                ctx.debug.write(
                    "Write to extended 3rd channel mode registers (ignored).\n"
                )

            case _:
                # I think all the relevant rest of them are handled?
                ctx.debug.write("Unsupported register write!\n")

    def set_psg_freq(self, reg: int, data: int, dual: bool, ctx: ContextManager):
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
            self.writeNoteFromHz(ch, hz, ctx)

    def set_psg_noise(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        psg_noise = data & 0b0001_1111

        ch_range = PSG_CHANNELS if not dual else PSG_CHANNELS_DUAL

        if not dual:
            self.place_effect(ch_range, 0x21, psg_noise, ctx)
        else:
            self.place_effect(ch_range, 0x21, psg_noise, ctx)

    def set_psg_mixer(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        psg_noise = (data & 0b00111000) >> 3
        psg_tone = data & 0b00000111

        for ch in range(3):
            tone = bool(psg_tone & (2 ** ch))
            noise = bool(psg_noise & (2 ** ch))

            if not dual:
                self.psg_modes[SSGMode.TONE] = tone
                self.psg_modes[SSGMode.NOISE] = noise
            else:
                self.psg_modes_dual[SSGMode.TONE] = tone
                self.psg_modes_dual[SSGMode.NOISE] = noise

            self.set_psg_mode(ch+3, dual, ctx)

    def set_psg_mode(self, ch: int, dual: bool, ctx: ContextManager):
        modes = self.psg_modes if not dual else self.psg_modes_dual
        env = modes[SSGMode.ENV]
        noise = modes[SSGMode.NOISE]
        tone = modes[SSGMode.TONE]

        # subtract 1 because the furnace docs specify 0 as only tone
        effect = ((env << 2) + (noise << 1) + tone) - 1

        # wrap around (7 is nothing in the furnace effect)
        if effect == -1:
            effect = 7

        self.place_effect(
            [ch+self.get_dual_offset(dual)],
            0x20, effect, ctx
        )

    def set_psg_vol(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = (reg >> 3) + 3 + self.get_dual_offset(dual)
        volume = data & 0b0000_1111

        if volume != self.psg_vols[ch]:
            self.psg_vols[ch] = volume
            self.writeVolume(ch, self.psg_vols[ch], ctx)

        envelope_active = bool(data & 0b0001_0000)
        if not dual:
            self.psg_modes[SSGMode.ENV] = envelope_active
        else:
            self.psg_modes_dual[SSGMode.ENV] = envelope_active

        self.set_psg_mode(ch-self.get_dual_offset(dual), dual, ctx)

    def set_psg_env(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        channels = PSG_CHANNELS if not dual else PSG_CHANNELS_DUAL
        effect_num = 0x23 if reg == 0x0B else 0x24

        self.place_effect(channels, effect_num, data, ctx)

    def set_psg_env_shape(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        channels = PSG_CHANNELS if not dual else PSG_CHANNELS_DUAL
        shape = (data & 0b0000_1111)
        env_active = self.psg_modes[SSGMode.ENV] if not dual else self.psg_modes_dual[SSGMode.ENV]

        # lower nybble enables/disables envelope
        effect = (shape << 4) + int(env_active)

        self.place_effect(channels, 0x22, effect, ctx)

    def write_fm_note(self, ch: int, dual: bool, ctx: ContextManager):
        if self.WRITTEN_INSTRUMENTS[ch]:
            inst = self.INSTRUMENT_NUMS[ch]
        else:  # create new instrument
            inst = max(self.INSTRUMENT_NUMS) + 1
            self.INSTRUMENT_NUMS[ch] = inst
            self.write_instrument_file(inst, self.fm_instruments[ch], ctx)
            self.WRITTEN_INSTRUMENTS[ch] = True

        hz = fmHz(self.fm_freqs[ch], self.fm_block[ch], self.CLOCK_SPEED)
        if hz > 0:
            self.writeNoteFromHz(ch, hz, ctx, inst)

    def set_fm_freq(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = (reg & 0b00000011) + (dual*6)

        if reg & 0b11111100 == 0b10100000:
            self.fm_num_low[ch] = data
        else:
            self.fm_num_high[ch] = data

        self.fm_w[ch] = self.fm_num_low[ch] + \
            ((self.fm_num_high[ch] & 0b00000111) << 8)
        self.fm_block[ch] = (self.fm_num_high[ch] & 0b00111000) >> 3
        self.fm_freqs[ch] = self.fm_w[ch] * (2**self.fm_block[ch])

        # a note is normally written when Key On/Off is sent using op mask
        # so this only writes if the op mask is enabled
        if self.fm_op_masks[ch] != 0x0:
            self.write_fm_note(ch, dual, ctx)

    def set_fm_op_mask(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        # src: ymfm src/ymfm_opn.cpp:176–185

        # Furnace just supports this as is! Yay
        ch: int = (data & 0b0000_0011) + self.get_dual_offset(dual)
        op_mask: int = (data & 0b1111_0000) >> 4

        self.fm_op_masks[ch] = op_mask

        if op_mask:
            # write note when op mask is enabled
            # this makes the intent easier to see in the output,
            # same as not writing a volume of 0 all over the place
            self.write_fm_note(ch, dual, ctx)
        else:
            # write Note OFF when op mask is disabled
            self.writeNoteOff(ch, ctx)

        # "60XX: Set operator mask (bits 0-3)"
        self.writeEffect(ch, 0x60, op_mask, ctx)

    def set_fm_instrument_param(self, reg: int, data: int, dual: bool, ctx: ContextManager):
        ch = (reg & 0b00000011) + self.get_dual_offset(dual)
        op = OPERATOR_INDEXES[(reg & 0b00001100) >> 2]
        param = (reg & 0xF0) >> 4

        # TODO: this code should be smarter and ideally have a threshold
        # so writing x instrument effects on one line means new instrument file
        # currently its really jank and probably entirely breaks on complex vgms
        # from either more than 256 instruments or more than 8 effects on a line
        # so i commented it it out for now
        should_gen_effect = False
        # should_gen_effect = self.WRITTEN_INSTRUMENTS[ch] and not ctx.prefer_files
        # if not should_gen_effect:
        #     # in case the user wants to write instrument files on every parameter change
        #     self.WRITTEN_INSTRUMENTS[ch] = False

        # no newline is intentional! i add more to the line later
        ctx.debug.write(f"Instrument param set: channel {ch}, operator {op}: ")

        match param:
            case 0x3:  # detune and multiplier
                prev_detune = self.fm_instruments[ch].detune[op]
                prev_multiplier = self.fm_instruments[ch].detune[op]

                detune = (data & 0b01110000) >> 4
                multiplier = (data & 0b00001111)
                self.fm_instruments[ch].detune[op] = detune
                self.fm_instruments[ch].multiplier[op] = multiplier

                ctx.debug.write(f"{detune=}, {multiplier=}\n")

                if should_gen_effect:
                    if prev_detune != detune:
                        effect = ((op + 1) << 4) + detune
                        self.place_effect([ch], 0x53, effect, ctx)
                    if prev_multiplier != multiplier:
                        effect = ((op + 1) << 4) + multiplier
                        self.place_effect([ch], 0x16, effect, ctx)

            case 0x4:  # total level
                prev_total_level = self.fm_instruments[ch].total_level[op]

                total_level = (data & 0b01111111)
                self.fm_instruments[ch].total_level[op] = total_level

                ctx.debug.write(f"{total_level=}\n")

                if should_gen_effect:
                    if prev_total_level != total_level:
                        effect_cmd = 0x12 + op
                        self.place_effect([ch], effect_cmd, total_level, ctx)

            case 0x5:  # key scale and attack
                prev_key_scale = self.fm_instruments[ch].key_scale[op]
                prev_attack = self.fm_instruments[ch].attack[op]

                key_scale = (data & 0b11000000) >> 6
                attack = data & 0b00011111
                self.fm_instruments[ch].key_scale[op] = key_scale
                self.fm_instruments[ch].attack[op] = attack

                ctx.debug.write(f"{key_scale=}, {attack=}\n")

                if should_gen_effect:
                    if prev_key_scale != key_scale:
                        effect = ((op + 1) << 4) + key_scale
                        self.place_effect([ch], 0x54, effect, ctx)
                    if prev_attack != attack:
                        effect_cmd = 0x1A + op
                        self.place_effect([ch], effect_cmd, attack, ctx)

            case 0x6:  # decay
                prev_decay = self.fm_instruments[ch].decay[op]

                decay = data & 0b00011111
                self.fm_instruments[ch].decay[op] = decay

                ctx.debug.write(f"{decay=}\n")

                if should_gen_effect:
                    if prev_decay != decay:
                        effect_cmd = 0x57 + op
                        self.place_effect([ch], effect_cmd, decay, ctx)
            case 0x7:  # sustain
                prev_sustain = self.fm_instruments[ch].sustain[op]

                sustain = data & 0b00011111
                self.fm_instruments[ch].sustain[op] = sustain

                ctx.debug.write(f"{sustain=}\n")

                if should_gen_effect:
                    if prev_sustain != sustain:
                        effect_cmd = 0x5C + op
                        self.place_effect([ch], effect_cmd, sustain, ctx)
            case 0x8:  # sustain level and release
                prev_sustain_level = self.fm_instruments[ch].sustain_level[op]
                prev_release = self.fm_instruments[ch].release[op]

                sustain_level = (data & 0b11110000) >> 4
                release = data & 0b00001111

                self.fm_instruments[ch].sustain_level[op] = sustain_level
                self.fm_instruments[ch].release[op] = release

                ctx.debug.write(f"{sustain_level=}, {release=}\n")

                if should_gen_effect:
                    if prev_sustain_level != sustain_level:
                        effect = ((op + 1) << 4) + sustain_level
                        self.place_effect([ch], 0x51, effect, ctx)
                    if prev_release != release:
                        effect = ((op + 1) << 4) + release
                        self.place_effect([ch], 0x52, effect, ctx)

            case 0x9:  # ssg envelope
                prev_ssg_envelope = self.fm_instruments[ch].ssg_envelope[op]

                ssg_envelope = data & 0b00001111
                self.fm_instruments[ch].ssg_envelope[op] = ssg_envelope

                ctx.debug.write(f"{ssg_envelope=}\n")

                if should_gen_effect:
                    if prev_ssg_envelope != ssg_envelope:
                        effect = ((op + 1) << 4) + ssg_envelope
                        self.place_effect([ch], 0x55, effect, ctx)
            case 0xB:  # feedback and algorithm (applies to all operators)
                prev_feedback = self.fm_instruments[ch].feedback
                prev_algorithm = self.fm_instruments[ch].algorithm

                feedback = (data & 0b000111000) >> 3
                algorithm = data & 0b00000111

                self.fm_instruments[ch].feedback = feedback
                self.fm_instruments[ch].algorithm = algorithm

                ctx.debug.write(f"{feedback=}, {algorithm=}\n")

                if should_gen_effect:
                    if prev_feedback != feedback:
                        self.place_effect([ch], 0x11, feedback, ctx)
                    if prev_algorithm != algorithm:
                        self.place_effect([ch], 0x61, algorithm, ctx)
