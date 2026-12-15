from context import ContextManager
from furnacehelper import hzToNoteName


def ssgHz(period, clock, divider=32):
    return 0 if period < 1 else clock / (divider * period)


def fmHz(fnum: int, block: int, clock: int) -> float:
    return fnum * (2 ** block) * (clock / 144) / (2 ** 20)


class YM2203():
    def __init__(self, clockSpeed: int, dualChip: bool):
        self.NAME = "YM2203"
        self.CLOCK_SPEED: int = clockSpeed
        self.DUAL: bool = dualChip

        self.CHANNELS: int = 6 * (self.DUAL+1)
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

        self.shown_instruments: bool = False

    def parse_command(self, cmd: int, operands: list[int], ctx: ContextManager):
        register = operands[0]
        write = operands[1]

        ctx.debug.write(f"YM2203 write: reg {register:#02x},"
                        f"data {write:08b}\n")

        dual = cmd == 0xA5

        if dual and not self.DUAL:
            raise SystemExit(
                f"Malformed!!! Not dual chip, but writing to register {
                    register
                }."
            )

        match register:
            # frequencies, psg channels
            case _ if 0x00 <= register <= 0x05:
                self.set_ssg_freq(register, write, dual, ctx)

            # volume, psg channels
            case _ if 0x08 <= register <= 0x0A:
                self.set_ssg_vol(register, write, dual, ctx)

            # mode set & timer control
            case 0x27:
                ctx.debug.write("Encountered mode set.\n")

            # operators on/off, fm channels
            case 0x28:
                ctx.debug.write("Encountered operator on/off.\n")

            # fm channel instrument parameters
            case _ if (0x30 <= register <= 0x9F) or (0xB0 <= register <= 0xB2):
                self.set_fm_instrument_param(register, write, dual, ctx)

            # frequencies, fm channels
            case _ if 0xA0 <= register <= 0xA6:
                if not self.shown_instruments:
                    self.print_fm_instruments(ctx)
                self.set_fm_freq(register, write, dual, ctx)

            case _:
                ctx.debug.write("Unsupported register write!\n")

    def set_ssg_freq(self, reg: int, write: int, dual: bool, ctx: ContextManager):
        ch = int(reg >> 1) + 3 + (dual*6)
        if reg % 2 == 0:
            self.psg_freqs[ch] = (
                (self.psg_freqs[ch] & 0xF00) | (
                    write & 0x0FF)       # - fine
            )
        else:
            self.psg_freqs[ch] = (
                # - coarse
                ((write << 8) & 0xF00) | (self.psg_freqs[ch] & 0x0FF)
            )

        hz = ssgHz(self.psg_freqs[ch], self.CLOCK_SPEED)
        ctx.writeCell((self.NAME, ch), "note", hzToNoteName(hz) + "04")

    def set_ssg_vol(self, reg: int, write: int, dual: bool, ctx: ContextManager):
        ch = (reg >> 3) + 3 + (dual*6)
        self.psg_vols[ch] = write & 0b00001111

        # still gotta make sure this is right
        value = (hex(0x100 + self.psg_vols[ch])[-2:]).upper()
        ctx.writeCell((self.NAME, ch), "volume", value)

    def set_fm_freq(self, reg: int, write: int, dual: bool, ctx: ContextManager):
        ch = (reg & 0b00000011) + (dual*6)

        if reg & 0b11111100 == 0b10100000:
            self.fm_num_low[ch] = write
        else:
            self.fm_num_high[ch] = write

        self.fm_w[ch] = self.fm_num_low[ch] + \
            ((self.fm_num_high[ch] & 0b00000111) << 8)
        self.fm_block[ch] = (self.fm_num_high[ch] & 0b00111000) >> 3
        self.fm_freqs[ch] = self.fm_w[ch] * \
            (2**self.fm_block[ch])

        instrument = f"0{ch}" if not dual else f"0{ch-2}"

        hz = fmHz(self.fm_freqs[ch], self.fm_block[ch], self.CLOCK_SPEED)
        ctx.writeCell((self.NAME, ch), "note", hzToNoteName(hz) + instrument)

    def set_fm_instrument_param(self, reg: int, write: int, dual: bool, ctx: ContextManager):
        ch = reg & 0b00000011
        op = self.OPERATORS[(reg & 0b00001100) >> 2]
        param = (reg & 0xF0) >> 4

        # no newline is intentional! i add more to the line later
        ctx.debug.write(f"Ch. {ch}, op {op}: ")

        match param:
            case 0x3:  # detune and multiplier
                detune = (write & 0b01110000) >> 4
                multiple = (write & 0b00001111)
                self.fmi_detune[ch][op] = detune
                self.fmi_multiple[ch][op] = multiple

                ctx.debug.write(f"{detune=}, {multiple=}\n")

            case 0x4:  # total level
                total_level = (write & 0b01111111)
                self.fmi_total_level[ch][op] = total_level

                ctx.debug.write(f"{total_level=}\n")
            case 0x5:  # key scale and attack
                key_scale = (write & 0b11000000) >> 6
                attack = write & 0b00011111

                self.fmi_key_scale[ch][op] = key_scale
                self.fmi_attack[ch][op] = attack

                ctx.debug.write(f"{key_scale=}, {attack=}\n")
            case 0x6:
                decay = write & 0b00011111

                self.fmi_decay[ch][op] = decay

                ctx.debug.write(f"{decay=}\n")
            case 0x7:
                sustain = write & 0b00011111

                self.fmi_sustain[ch][op] = sustain

                ctx.debug.write(f"{sustain=}\n")
            case 0x8:
                sus_level = (write & 0b11110000) >> 4
                release = write & 0b00001111

                self.fmi_sustain_level[ch][op] = sus_level
                self.fmi_release[ch][op] = release

                ctx.debug.write(f"{sus_level=}, {release=}\n")
            case 0x9:
                ssg_envelope = write & 0b00001111

                self.fmi_ssg_envelope[ch][op] = ssg_envelope

                ctx.debug.write(f"{ssg_envelope=}\n")
            case 0xA:
                feedback = (write & 0b001111000) >> 3
                algorithm = write & 0b00000111

                self.fmi_feedback[ch] = feedback
                self.fmi_algorithm[ch] = algorithm

                ctx.debug.write(f"{feedback=}, {algorithm=}\n")

    def print_fm_instruments(self, ctx: ContextManager):
        channels = [0, 1, 2]
        if self.DUAL:
            channels += [6, 7, 8]

        ctx.debug.write("INSTRUMENT INFO\n")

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

            ctx.debug.write("\n---\n\n")

        self.shown_instruments = True
