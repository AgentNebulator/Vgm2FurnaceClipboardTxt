import sys
import os
import math

CHIP_CLOCKS = {
    0x0C: 'PSG',      0x10: 'YM2413',   0x2C: 'YM2612',   0x30: 'YM2151',
    0x38: 'SegaPCM',  0x40: 'RF5C68',   0x44: 'YM2203',   0x48: 'YM2608',
    0x4C: 'YM2610',   0x50: 'YM3812',   0x54: 'YM3526',   0x58: 'Y8950',
    0x5C: 'YMF262',   0x60: 'YMF278B',  0x64: 'YMF271',   0x68: 'YMZ280B',
    0x6C: 'RF5C164',  0x70: 'PWM',      0x74: 'AY8910',   0x80: 'GBDMG',
    0x84: 'NESAPU',   0x88: 'MultiPCM', 0x8C: 'UPD7759',  0x90: 'OKIM6258',
    0x98: 'OKIM6295', 0x9C: 'K051649',  0xA0: 'K054539',  0xA4: 'HuC6280',
    0xA8: 'C140',     0xAC: 'K053260',  0xB0: 'Pokey',    0xB4: 'QSound',
    0xB8: 'SCSP',     0xC0: 'WSwan',    0xC4: 'VSU',      0xC8: 'SAA1099',
    0xCC: 'ES5503',   0xD0: 'ES5506',   0xD8: 'X1_010',   0xDC: 'C352',
    0xE0: 'GA20',     0xE4: 'Mikey',    0xE8: 'K007232',  0xEC: 'K005289',
    0xF0: 'OKIM5205', 0xF4: 'OKIM5232', 0xF8: 'BSMT2000', 0xFC: 'ICS2115',
}

CHIP_SPECIFIC_COMMANDS = {
    'PSG':      [0x50, 0x4F, 0x30, 0x3F],
    'YM2413':   [0x51, 0xA1],
    'YM2612':   [0x52, 0x53, 0xA2, 0xA3, 0xE0] + list(range(0x80, 0x90)),
    'YM2151':   [0x54, 0xA4],
    'YM2203':   [0x55, 0xA5],
    'YM2608':   [0x56, 0x57, 0xA6, 0xA7],
    'YM2610':   [0x58, 0x59, 0xA8, 0xA9],
    'YM3812':   [0x5A, 0xAA],
    'YM3526':   [0x5B, 0xAB],
    'Y8950':    [0x5C, 0xAC],
    'YMZ280B':  [0x5D, 0xAD],
    'YMF262':   [0x5E, 0x5F, 0xAE, 0xAF],
    'YMF278B':  [0xD0],
    'YMF271':   [0xD1],
    'K051649':  [0xD2],
    'K054539':  [0xD3],
    'C140':     [0xD4],
    'ES5503':   [0xD5],
    'ES5506':   [0xBE, 0xD6],
    'RF5C68':   [0xB0, 0xC1],
    'RF5C164':  [0xB1, 0xC2],
    'PWM':      [0xB2],
    'GBDMG':    [0xB3],
    'NESAPU':   [0xB4],
    'MultiPCM': [0xB5, 0xC3],
    'UPD7759':  [0xB6],
    'OKIM6258': [0xB7],
    'OKIM6295': [0xB8],
    'HuC6280':  [0xB9],
    'K053260':  [0xBA],
    'Pokey':    [0xBB],
    'WSwan':    [0xBC, 0xC6],
    'SAA1099':  [0xBD],
    'GA20':     [0xBF],
    'SegaPCM':  [0xC0],
    'QSound':   [0xC4],
    'SCSP':     [0xC5],
    'VSU':      [0xC7],
    'X1_010':   [0xC8],
    'BSMT2000': [0xC9],
    'C352':     [0xE1],
    'AY8910':   [0xA0, 0x31],
    'Mikey':    [0x40],
    'K007232':  [0x41],
    'K005289':  [0x42],
    'OKIM5232': [0x43],
    'ICS2115':  [0x44],
    'OKIM5205': [0x32],
}

# currently does ym2203 only
# TN: vgz support added by AgentNebulator
try:
    import gzip
except ImportError:
    gzip = None


# TN: had to adapt this because i got a log of 0 exception
def log(n):
    if n == 0:
        return 1
    else:
        return math.log(n)


inputFilename: str = ""
if len(sys.argv) >= 2:
    inputFilename = sys.argv[1]
    # TN: vgz support, ensures gzip is present
    if not gzip and inputFilename.endswith(".vgz"):
        raise Exception("Your Python environment does not have gzip. Decompress the .vgz file to .vgm first and try again.")
else:
    inputFilename = "song.vgm"

USING_VGZ: bool = gzip and inputFilename.endswith(".vgz")


clipboardString: str = "org.tildearrow.furnace - Pattern Data (103)"

# - .vgm to furnace tracker clipboard converter - YM2203
# - copyleft nitrofurano, aug'22
# - python adaptation and TN comments by agentnebulator
# - further adaptation and T2N comments by faces in the clouds
# -------------------------------
# - bugs:
# - -
# -------------------------------

lineTextTemplate: str = "...........|" * 6
lineTextCurrent: str = lineTextTemplate
instch: str = "0102030404040404"

# TN: +1 is because in sdlBasic dim arr[n]
# creates an array of n+1 elements for some reason
# i'm not sure if the extra one is used though?
# might be a mistake in this program
psgFrequency = [0 for _ in range(16+1)]
frqka = [0 for _ in range(16+1)]
psgVolume = [0 for _ in range(16+1)]
volka = [0 for _ in range(16+1)]
wfca = [[0 for _ in range(32+1)] for _ in range(32+1)]

headerValue = [0 for _ in range(256+1)]
wfc0 = [0 for _ in range(32+1)]
wfc1 = [0 for _ in range(32+1)]
wfc2 = [0 for _ in range(32+1)]
wfc3 = [0 for _ in range(32+1)]
wfc4 = [0 for _ in range(32+1)]

fnuml = [0 for _ in range(16+1)]
fnumh = [0 for _ in range(16+1)]
fblk = [0 for _ in range(16+1)]
fnumw = [0 for _ in range(16+1)]
ffqv = [0 for _ in range(16+1)]


patternSize: int = 64
patc: int = 0
patid: int = 0
freqq: int = 0
veof: int = 0

furnaceout: str = inputFilename + "_furnaceclipboard.txt"
debugout: str = inputFilename + "_furnaceclipboard_debug.txt"

frameCount: int = 0
frameRuler: int = 300
trg: int = 0

frameInterval: int = 735 # T2N: NTSC speed

if len(sys.argv) >= 3:
    # TN: fixed a bug here to properly support -pal
    if sys.argv[2] == "1" or sys.argv[2].upper() == "-PAL":
        frameInterval = 882

debug: int = 0
if len(sys.argv) >= 4:
    # TN: fixed a bug here to properly support -debug
    if sys.argv[3] == "1" or sys.argv[3].upper() == "-DEBUG":
        debug = 1


def noteFrequencyOutput(freqb, opc) -> str:
    e: str = ""
    e += "C-1C#1D-1D#1E-1F-1F#1G-1G#1A-1A#1B-1"
    e += "C-2C#2D-2D#2E-2F-2F#2G-2G#2A-2A#2B-2"
    e += "C-3C#3D-3D#3E-3F-3F#3G-3G#3A-3A#3B-3"
    e += "C-4C#4D-4D#4E-4F-4F#4G-4G#4A-4A#4B-4"
    e += "C-5C#5D-5D#5E-5F-5F#5G-5G#5A-5A#5B-5"
    e += "C-6C#6D-6D#6E-6F-6F#6G-6G#6A-6A#6B-6"
    e += "C-7C#7D-7D#7E-7F-7F#7G-7G#7A-7A#7B-7"
    e += "B-7B-7B-7B-7B-7B-7B-7B-7B-7B-7B-7B-7"
    e += "B-7B-7B-7B-7B-7B-7B-7B-7B-7B-7B-7B-7..."

    tmq: int = 0

    if opc == 0:
        tmq = 141 - int((log(freqb * .99) / log(2)) * 12)
    else:
        tmq = int((log(freqb) / log(2)) * 12) - 112 - 12

    if tmq < 1:
        tmq = 1

    # TN: i think it might be a bug that the max is 97
    # because it makes the whole last row of e inaccessible
    # should be 109 if that's the case
    if tmq > 97:
        tmq = 97

    # TN: weird adaptation here hope it works
    indexcool: int = (tmq * 3) - 3
    return e[indexcool:indexcool+3]


if USING_VGZ:
    inputfile = gzip.open(inputFilename, "rb")
else:
    inputfile = open(inputFilename, "rb")

for i in range(256):
    headerValue[i] = int.from_bytes(inputfile.read(1), "little")

inputfile.close()

# fixes weirdness with "wrong information"
# the header size is dependent on the version of the VGM
rawDataOffset = int.from_bytes(headerValue[0x34:0x38], "little")
dataOffset = 0x34 + rawDataOffset if rawDataOffset else 0x40
headerAmount = dataOffset

extraOffset = int.from_bytes(headerValue[0xBC:0xC0], "little")
limit = min(dataOffset, 0xBC + extraOffset if extraOffset else dataOffset) # how far it's safe to read clock fields

myChips = {}
for chipOffset, chipName in CHIP_CLOCKS.items():
    if chipOffset + 4 > limit:
        continue
    rawClock = int.from_bytes(headerValue[chipOffset:chipOffset+4], "little")
    isDualChip = bool(rawClock & 0x40000000)
    clock = rawClock & 0x3FFFFFFF
    if 1_000_000 <= clock <= 100_000_000:
        myChips[chipName] = clock

myChipCommands = []
for chip in myChips:
    for command in CHIP_SPECIFIC_COMMANDS[chip]:
        myChipCommands.append(command)
#print(myChipCommands)

totalSamples = (
    headerValue[0x18] + headerValue[0x19] * 256 + headerValue[0x1A] * 65536 + headerValue[0x1B] * 16777216
)

# TN: variable names are mine for clarity
if USING_VGZ:
    inputfile = gzip.open(inputFilename, "rb")
else:
    inputfile = open(inputFilename, "rb")

outputfile = open(furnaceout, "w")
debugfile = open(debugout, "w")

outputfile.write("---------8<----------------------------------------------\n") # idk what the point of this is
outputfile.write("[Pattern00]\n")
outputfile.write(" \n")

outputfile.write(clipboardString+"\n")
outputfile.write("0\n")

# - the amount of header bytes depends on vgm format version
for eee in range(headerAmount):
    # - read offset byte first
    q0 = int.from_bytes(inputfile.read(1), "little")

txou1: str = f"    #({frameCount})"

# TN: the loop will break when inputfile ends
while True:

    q0bytes: bytes = inputfile.read(1)
    q0: int = 0
    if q0bytes == b"":
        break
    q0 = int.from_bytes(q0bytes, "little")
    # debugfile.write(f"{q0}\n")

    match q0:
        case _ if q0 in myChipCommands:
            print(q0)
            pass
            # handed later
        case 0x61: # - delay 3 bytes (0..65535 samples)
            q0 = int.from_bytes(inputfile.read(1), "little")
            frameCount = frameCount + q0
            q0 = int.from_bytes(inputfile.read(1), "little")
            frameCount = frameCount + (q0 * 256)
            txou1 = f"    #({frameCount})"
            # debugfile.write(txou1+"\n")
        case 0x62: # - 1 ntsc frame delay, 735 samples
            frameCount = frameCount + 735
            txou1 = f"    #({frameCount})"
            # debugfile.write(txou1+"\n")
        case 0x63: # - 1 pal frame delay, 882 samples
            frameCount = frameCount + 882
            txou1 = f"    #({frameCount})"
            # debugfile.write(txou1+"\n")
        case 0x66:  # - vgm end of file command
            debugfile.write("--vgm-eof--\n")
            outputfile.write(" \n")
            break # It's the end of the file so #imout
        case 0x67: # data blocks
            # "VGM command 0x67 specifies a data block.
            # These are used to store large amounts of data,
            # which can be used in parallel with the normal
            # VGM data stream. The data block format is:
            # 0x67 0x66 tt ss ss ss ss (data)"

            inputfile.read(2) # skip those first two bytes of the block
            blockSize = int.from_bytes(inputfile.read(4), "little")
            inputfile.read(blockSize) # skip the payload
            # Sorry this sucks it'll lose a bunch of data but I just want it to run lol
        case _:
            if q0 & 0xF0 == 0x70:
                frameCount = frameCount + (q0 & 0xF) + 1
                txou1 = f"    #({frameCount})"

            # a bunch of unhandled commands, sorted by size
            elif 0x30 <= q0 <= 0x3F or q0 in (0x4F, 0x50, 0x94):
                inputfile.read(1)
            elif 0x40 <= q0 <= 0x4E or 0x51 <= q0 <= 0x5F or 0xA0 <= q0 <= 0xBF:
                inputfile.read(2)
            elif 0xC0 <= q0 <= 0xDF:
                inputfile.read(3)
            elif q0 in (0x90, 0x91, 0x95) or 0xE0 <= q0 <= 0xFF:
                inputfile.read(4)
            elif q0 == 0x92:
                inputfile.read(5)
            elif q0 == 0x93:
                inputfile.read(10)
            elif 0x80 <= q0 <= 0x8F:
                pass        # YM2612 DAC + wait, zero operands
            #else:
                #debugfile.write(f"SCARY UNKNOWN VALUE {q0}\n")

            

    # - updates frameout pulses
    while frameRuler < frameCount:

        # - creates a new pattern
        if patc > (patternSize - 1):
            outputfile.write(" \n")
            patid = patid + 1
            patc = 0
            # TN: make sure this is correct, original used right$()
            txou9: str = f"[Pattern{(hex(0x100 + patid)[-2:]).upper()}]"
            outputfile.write(
                "---------8<----------------------------------------------\n"
            )
            outputfile.write(txou9 + "\n")
            outputfile.write("" + "\n")
            outputfile.write(clipboardString + "\n")
            outputfile.write("0\n")

        # - writes a pattern line in each frame
        if trg == 0:
            debugfile.write("--frameout-unchanged--\n")
            outputfile.write(lineTextTemplate+"\n")
        else:
            debugfile.write("--frameout--\n")
            outputfile.write(lineTextCurrent+"\n")
            lineTextCurrent = lineTextTemplate
            trg = 0

        frameRuler = frameRuler + frameInterval
        patc = patc + 1

    # -------------------------------------------------------------------------------
    # -------------------------------------------------------------------------------
    # - ym2203

    # - token 0x55 gets registers and values to ym2203 output
    if q0 == 0x55:
        q0 = int.from_bytes(inputfile.read(1), "little")

        # -------------------------------------------------------------------------------
        # - frequencies/notes on psg - channel 3 to 5

        if 0 <= q0 <= 5:
            q0qq = q0
            psgChannelIndex = int(q0 / 2) + 3
            q0 = int.from_bytes(inputfile.read(1), "little")
            if q0qq % 2 == 0:
                psgFrequency[psgChannelIndex] = (
                    (psgFrequency[psgChannelIndex] & 0xF00) | (q0 & 0x0FF)       # - fine
                )
            else:
                psgFrequency[psgChannelIndex] = (
                    ((q0*256) & 0xF00) | (psgFrequency[psgChannelIndex] & 0x0FF)  # - coarse
                )

            # TN: another weird adaptation
            index = 12 * psgChannelIndex
            value = noteFrequencyOutput(psgFrequency[psgChannelIndex], 0) + "00"
            lineTextTemplate2 = lineTextTemplate[:index] + value + lineTextTemplate[index+len(value):]
            lineTextCurrent = lineTextCurrent[:index] + value + lineTextCurrent[index+len(value):]
            debugfile.write(lineTextTemplate2+"\n")
            trg = 1

        # -------------------------------------------------------------------------------
        # - volume on psg, channels 3 to 5

        elif 8 <= q0 <= 10:
            chqq = (q0 - 8) + 3
            q0 = int.from_bytes(inputfile.read(1), "little")
            psgVolume[chqq] = q0 & 0x0F

            # TN: make sure this is correct, original used right$()
            index = (12*chqq)+5
            value = (hex(0x100 + psgVolume[chqq])[-2:]).upper()
            lineTextTemplate2 = lineTextTemplate[:index] + value + lineTextTemplate[index+len(value):]
            lineTextCurrent = lineTextCurrent[:index] + value + lineTextCurrent[index+len(value):]
            debugfile.write(lineTextTemplate2+"\n")
            trg = 1

        # -------------------------------------------------------------------------------
        # -fnum1
        elif q0 & 0xFC == 0xA0:
            fmChannelIndex = q0 & 0x03
            q0 = int.from_bytes(inputfile.read(1), "little")
            fnuml[fmChannelIndex] = q0
            fnumw[fmChannelIndex] = fnuml[fmChannelIndex] + ((fnumh[fmChannelIndex] & 0x07) * 256)
            fblk[fmChannelIndex] = (fnumh[fmChannelIndex] & 0x38) / 8
            ffqv[fmChannelIndex] = fnumw[fmChannelIndex] * (2**fblk[fmChannelIndex])

            index = 12*fmChannelIndex
            value = noteFrequencyOutput(ffqv[fmChannelIndex], 1) + "00"
            lineTextTemplate2 = lineTextTemplate[:index] + value + lineTextTemplate[index+len(value):]
            lineTextCurrent = lineTextCurrent[:index] + value + lineTextCurrent[index+len(value):]
            debugfile.write(lineTextTemplate2+"\n")
            trg = 1

        # -fnum2,block
        elif q0 & 0xFC == 0xA4:
            fmChannelIndex = q0 & 0x03
            q0 = int.from_bytes(inputfile.read(1), "little")
            fnumh[fmChannelIndex] = q0
            fnumw[fmChannelIndex] = fnuml[fmChannelIndex] + ((fnumh[fmChannelIndex] & 0x07) * 256)
            fblk[fmChannelIndex] = ((fnumh[fmChannelIndex] & 0x38) / 8)
            ffqv[fmChannelIndex] = fnumw[fmChannelIndex] * (2**fblk[fmChannelIndex])

            index = (12*fmChannelIndex)
            value = noteFrequencyOutput(ffqv[fmChannelIndex], 1) + "00"
            lineTextTemplate2 = lineTextTemplate[:index] + value + lineTextTemplate[index+len(value):]
            lineTextCurrent = lineTextCurrent[:index] + value + lineTextCurrent[index+len(value):]
            debugfile.write(lineTextTemplate2+"\n")
            trg = 1
    # -------------------------------------------------------------------------------
    # -------------------------------------------------------------------------------

inputfile.close()
outputfile.close()
debugfile.close()

# TN: no way it just removes the debug file
# at the very end if you have debug disabled
# LOL
if debug == 0:
    os.remove(debugout)