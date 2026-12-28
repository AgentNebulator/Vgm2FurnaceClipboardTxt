from __future__ import annotations
import io
import wave
from furnacehelper import DIV_ENGINE_VERSION
from typing import TYPE_CHECKING
from collections.abc import Hashable

if TYPE_CHECKING:
    # jank way to avoid circular dependency
    from context import ContextManager

# It doesn't matter that this is different from DIV_ENGINE_VERSION (260), the format is the same
DIV_INSTRUMENT_VERSION = 232


# INSTRUMENT MACROS
#
def macroBlock(code: int, values: list[int], wordSize: int = 2,
               loop: int = 0xFF, release: int = 0xFF, speed: int = 1) -> bytearray:
    # code, length, loop, release, mode, flags, delay, speed, then length*wordSize of data
    # 8-bit unsigned, 16-bit signed, 32-bit signed
    sizeBits = {1: 0, 2: 2, 4: 3}[wordSize]
    block = bytes([code, len(values), loop, release,
                   0x00,  # mode: 0 normal, 1 ADSR, 2 LFO
                   sizeBits << 6,  # bits 6-7 word size, 1-2 type, 0 open in editor
                   0x00,  # delay
                   speed])
    for v in values:
        block += v.to_bytes(wordSize, "little", signed=(wordSize > 1))
    return bytearray(block)


def macroFeature(*blocks: bytearray) -> tuple[bytes, bytearray]:
    payload = bytearray()
    for block in blocks:
        payload += block
    payload += bytes([0xFF])
    return b"MA", payload


# SAMPLES

class Sample:
    def __init__(self, data: bytes, name: str, rate: int):
        self.data = data
        self.name = name
        self.rate = rate

    def get_sample_data(self) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wfile:
            wfile.setnchannels(1)
            # 8-bit, which the WAV spec defines as unsigned
            wfile.setsampwidth(1)
            wfile.setframerate(self.rate)
            wfile.writeframes(self.data)
        return buffer.getvalue()


def sampleFeature(sampleIndex: int) -> tuple[bytes, bytearray]:
    payload = bytearray()
    payload += sampleIndex.to_bytes(2, "little")   # initSample
    payload += bytes([0b010])                      # useSample, bit 1
    # waveLen, unused without useWave
    payload += bytes([0])
    return b"SM", payload


# WAVETABLES

class Wavetable:
    def __init__(self, samples: list[int], maximum: int, name: str = ""):
        self.samples = list(samples)    # make a copy
        self.maximum = maximum          # chip-specific
        self.name = name

    def get_wavetable_data(self, file: bool = True) -> bytearray:
        # get the data to write to a file from the raw samples
        length = len(self.samples)
        body = bytearray()
        body += self.name.encode("utf-8") + b"\x00"
        body += length.to_bytes(4, "little")  # len
        body += (0).to_bytes(4, "little")  # minimum amplitude, is always zero
        body += self.maximum.to_bytes(4, "little")  # maximum amplitude
        for sample in self.samples:
            body += sample.to_bytes(4, "little")  # one 4-byte int each

        data = bytearray()  # the data to write

        if file:
            # file-only header data
            data += b"-Furnace waveta-"  # 16-byte magic
            data += DIV_ENGINE_VERSION.to_bytes(2, "little")
            data += (0).to_bytes(2, "little")  # reserved

        data += b"WAVE"
        data += len(body).to_bytes(4, "little")  # block size
        data += body
        return data


# INSTRUMENTS

class Instrument:
    TYPE: int  # .fui instrument type number
    MAGIC: bytes = b"FINS"  # mainline Furnace compatibility
    SONG_MAGIC: bytes = b"INS2"
    VERSION: int = DIV_INSTRUMENT_VERSION

    def features(self, ctx: ContextManager) -> list[tuple[bytes, bytearray]]:
        """Each feature block as (2-char code, payload)."""
        raise NotImplementedError(
            f"{type(self).__name__} has no features yet!")

    def key(self) -> Hashable:
        # Identity for dedupe. equal keys must mean interchangeable instruments.
        # Basically just every attribute
        return tuple(
            (name, tuple(value) if isinstance(value, list) else value)
            for name, value in sorted(self.__dict__.items()))

    def get_instrument_data(self, ctx: ContextManager, file: bool = True) -> bytearray:
        # SOURCE: https://github.com/tildearrow/furnace/blob/master/papers/newIns.md

        # get this first so we can accurately record the size field
        featuralData = bytearray()
        for code, payload in self.features(ctx):
            featuralData += code
            featuralData += len(payload).to_bytes(2, "little")
            featuralData += payload

        data = bytearray()
        if file:
            data += self.MAGIC
        else:
            # TODO: does this change on Furnace-B? it shouldn't but idk
            data += self.SONG_MAGIC
            data += len(featuralData).to_bytes(4, "little")

        data += self.VERSION.to_bytes(2, "little")
        data += self.TYPE.to_bytes(2, "little")
        data += featuralData

        return data


class SampleInstrument(Instrument):
    TYPE = 4   # DIV_INS_AMIGA — Furnace's "Generic Sample"

    def __init__(self, sampleIndex: int):
        self.sampleIndex = sampleIndex

    def features(self, ctx) -> list[tuple[bytes, bytearray]]:
        return [sampleFeature(self.sampleIndex)]
