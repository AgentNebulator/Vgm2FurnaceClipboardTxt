import sys
import os
import math

# Python port by AgentNebulator
# TN: vgz support added by me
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


finp: str = ""
if len(sys.argv) >= 2:
    finp = sys.argv[1]
    # TN: vgz support, ensures gzip is present
    if not gzip and finp.endswith(".vgz"):
        raise Exception("Your Python environment does not have gzip. Decompress the .vgz file to .vgm first and try again.")
else:
    finp = "song.vgm"

USING_VGZ: bool = gzip and finp.endswith(".vgz")


cbstr: str = "org.tildearrow.furnace - Pattern Data (103)"

# - .vgm to furnace tracker clipboard converter - YM2203
# - copyleft nitrofurano, aug'22
# - python adaptation and TN comments by agentnebulator
# -------------------------------
# - bugs:
# - -
# -------------------------------

ltxtm: str = "...........|" * 6
# ltxtm: str = "...........|...........|...........|...........|...........|...........|"
ltxcr: str = ltxtm
instch: str = "0102030404040404"

# TN: +1 is because in sdlBasic dim arr[n]
# creates an array of n+1 elements for some reason
# i'm not sure if the extra one is used though?
# might be a mistake in this program
frqaa = [0 for _ in range(16+1)]
frqka = [0 for _ in range(16+1)]
volaa = [0 for _ in range(16+1)]
volka = [0 for _ in range(16+1)]
wfca = [[0 for _ in range(32+1)] for _ in range(32+1)]

hdrv = [0 for _ in range(256+1)]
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

# TN: unnecessary, list is already filled with 0
# frqaa[0:3] = [0,0,0]
# volaa[0:3] = [0,0,0]

patsz: int = 64
patc: int = 0
patid: int = 0
freqq: int = 0
# TN: declared later, removed duplication
# hdram: int = 0x40
# vgmv: int = 0
veof: int = 0

# TN: more unnecessary lines
# frqka[0:5] = [0, 0, 0, 0, 0]
# volka[0:5] = [0, 0, 0, 0, 0]


furnaceout: str = finp + "_furnaceclipboard.txt"
debugout: str = finp + "_furnaceclipboard_debug.txt"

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

# debug=1 #- remove this linecode later... xD
# TN: ???

# - fix: 0x0FE=440hz=A-4


def nttfrqo(freqb, opc) -> str:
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
    inputfile = gzip.open(finp, "rb")
else:
    inputfile = open(finp, "rb")

for i in range(256):
    hdrv[i] = int.from_bytes(inputfile.read(1), "little")

inputfile.close()

hdram: int = 0x040
vgmv = (hdrv[8] + hdrv[9]) * 256

if vgmv >= 0x0150:
    hdram = 0x080
if vgmv >= 0x0160:
    hdram = 0x0C0
if vgmv >= 0x0170:
    hdram = 0x100

# - wrong information???
# TN: yes that was in the original script
ttsam = (
    hdrv[0x18] + hdrv[0x19] * 256 + hdrv[0x1A] * 65536 + hdrv[0x1B] * 16777216
)
hsam: str = "PlayOrder=L0"
for i in range(ttsam // (frameInterval * patsz)):
    hsam = hsam + "," + str(i)

# TN: variable names are mine for clarity
if USING_VGZ:
    inputfile = gzip.open(finp, "rb")
else:
    inputfile = open(finp, "rb")

outputfile = open(furnaceout, "w")
debugfile = open(debugout, "w")

outputfile.write("---------8<----------------------------------------------\n")
outputfile.write("[Pattern00]\n")
outputfile.write(" \n")

outputfile.write(cbstr+"\n")
outputfile.write("0\n")

# - the amount of header bytes depends on vgm format version
for eee in range(hdram):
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
    debugfile.write(f"{q0}\n")

    match q0:
        case 0x66:  # - vgm end of file command
            debugfile.write("--vgm-eof--\n")
            outputfile.write(" \n")
            break
        # - delay 3 bytes (0..65535 samples)
        case 0x61:
            q0 = int.from_bytes(inputfile.read(1), "little")
            frameCount = frameCount + q0
            q0 = int.from_bytes(inputfile.read(1), "little")
            frameCount = frameCount + (q0 * 256)
            txou1 = f"    #({frameCount})"
            # debugfile.write(txou1+"\n")
            break
        # - 1 ntsc frame delay, 735 samples
        case 0x62:
            frameCount = frameCount + 735
            txou1 = f"    #({frameCount})"
            # debugfile.write(txou1+"\n")
            break
    # - 1 pal frame delay, 882 samples
        case 0x63:
            frameCount = frameCount + 882
            txou1 = f"    #({frameCount})"
            # debugfile.write(txou1+"\n")
            break
        case _ if q0 & 0xF0 == 0x70: # - delay 1 byte (1..16 samples)
            # sorry this is hacky
            frameCount = frameCount + (q0 & 0xF) + 1
            txou1 = f"    #({frameCount})"
            # debugfile.write(txou1+"\n")
            break
    

    

    # - updates frameout pulses
    while frameRuler < frameCount:

        # - creates a new pattern
        if patc > (patsz - 1):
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
            outputfile.write(cbstr + "\n")
            outputfile.write("0\n")

        # - writes a pattern line in each frame
        if trg == 0:
            debugfile.write("--frameout-unchanged--\n")
            outputfile.write(ltxtm+"\n")
        else:
            debugfile.write("--frameout--\n")
            outputfile.write(ltxcr+"\n")
            ltxcr = ltxtm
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
            qqch = int(q0 / 2) + 3
            q0 = int.from_bytes(inputfile.read(1), "little")
            if q0qq % 2 == 0:
                frqaa[qqch] = (
                    (frqaa[qqch] & 0xF00) | (q0 & 0x0FF)       # - fine
                )
            else:
                frqaa[qqch] = (
                    ((q0*256) & 0xF00) | (frqaa[qqch] & 0x0FF)  # - coarse
                )

            # TN: another weird adaptation
            index = 12 * qqch
            value = nttfrqo(frqaa[qqch], 0) + "00"
            ltxtm2 = ltxtm[:index] + value + ltxtm[index+len(value):]
            ltxcr = ltxcr[:index] + value + ltxcr[index+len(value):]
            debugfile.write(ltxtm2+"\n")
            trg = 1

        # -------------------------------------------------------------------------------
        # - volume on psg, channels 3 to 5

        if 8 <= q0 <= 10:
            chqq = (q0 - 8) + 3
            q0 = int.from_bytes(inputfile.read(1), "little")
            volaa[chqq] = q0 & 0x0F

            # TN: make sure this is correct, original used right$()
            index = (12*chqq)+5
            value = (hex(0x100 + volaa[chqq])[-2:]).upper()
            ltxtm2 = ltxtm[:index] + value + ltxtm[index+len(value):]
            ltxcr = ltxcr[:index] + value + ltxcr[index+len(value):]
            debugfile.write(ltxtm2+"\n")
            trg = 1

        # -------------------------------------------------------------------------------
        # -fnum1
        if q0 & 0xFC == 0xA0:
            q3 = q0 & 0x03
            q0 = int.from_bytes(inputfile.read(1), "little")
            fnuml[q3] = q0
            fnumw[q3] = fnuml[q3] + ((fnumh[q3] & 0x07) * 256)
            fblk[q3] = (fnumh[q3] & 0x38) / 8
            ffqv[q3] = fnumw[q3] * (2**fblk[q3])

            index = 12*q3
            value = nttfrqo(ffqv[q3], 1) + "00"
            ltxtm2 = ltxtm[:index] + value + ltxtm[index+len(value):]
            ltxcr = ltxcr[:index] + value + ltxcr[index+len(value):]
            debugfile.write(ltxtm2+"\n")
            trg = 1

        # -fnum2,block
        if q0 & 0xFC == 0xA4:
            q3 = q0 & 0x03
            q0 = int.from_bytes(inputfile.read(1), "little")
            fnumh[q3] = q0
            fnumw[q3] = fnuml[q3] + ((fnumh[q3] & 0x07) * 256)
            fblk[q3] = ((fnumh[q3] & 0x38) / 8)
            ffqv[q3] = fnumw[q3] * (2**fblk[q3])

            index = (12*q3)
            value = nttfrqo(ffqv[q3], 1) + "00"
            ltxtm2 = ltxtm[:index] + value + ltxtm[index+len(value):]
            ltxcr = ltxcr[:index] + value + ltxcr[index+len(value):]
            debugfile.write(ltxtm2+"\n")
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