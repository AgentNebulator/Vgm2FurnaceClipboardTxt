from typing import NamedTuple

class FurnaceChip(NamedTuple):
    # chip info
    name: str
    chipId: int
    channels: int
    fork: str | None = None   # None means mainline Furnace supports it

# big table definitions and stuff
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

# enum name -> (file id, channel count, display name)
# VGM header chip name -> (Furnace enum, Furnace file id, channel count)
# None means Furnace does not support the chip
# Furnace ids come from furnace_chips.py (generated from src/engine/sysDef.cpp)
VGM_TO_FURNACE: dict[str, FurnaceChip | None] = {
    "PSG":          FurnaceChip("SMS", 0x3, 4),
    "T6W28":        FurnaceChip("T6W28", 0xbf, 4),
    "YM2413":       FurnaceChip("OPLL", 0x89, 9),
    "YM2612":       FurnaceChip("YM2612", 0x83, 6),
    "YM2151":       FurnaceChip("YM2151", 0x82, 8),
    "SegaPCM":      FurnaceChip("SEGAPCM", 0x9b, 16),
    "RF5C68":       FurnaceChip("RF5C68", 0x95, 8),
    "YM2203":       FurnaceChip("YM2203", 0x8d, 6),
    "YM2608":       FurnaceChip("YM2608", 0x8e, 16),
    "YM2610":       FurnaceChip("YM2610B", 0x9e, 16),
    "YM3812":       FurnaceChip("OPL2", 0x90, 9),
    "YM3526":       FurnaceChip("OPL", 0x8f, 9),
    "Y8950":        FurnaceChip("Y8950", 0xb2, 10),
    "YMF262":       FurnaceChip("OPL3", 0x91, 18),
    "YMF278B":      FurnaceChip("OPL4", 0xae, 42),
    "YMF271":      None,
    "YMZ280B":      FurnaceChip("YMZ280B", 0xb8, 8),
    "RF5C164":     None,
    "PWM":         None,
    "AY8910":       FurnaceChip("AY8910", 0x80, 3),
    "GBDMG":        FurnaceChip("GB", 0x4, 4),
    "NESAPU":       FurnaceChip("NES", 0x6, 5),
    "MultiPCM":     FurnaceChip("MULTIPCM", 0x92, 28),
    "UPD7759":     None,
    "OKIM6258":     FurnaceChip("MSM6258", 0xab, 1),
    "OKIM6295":     FurnaceChip("MSM6295", 0xaa, 4),
    "K051649":      FurnaceChip("SCC", 0xa1, 5),
    "K054539":     None,
    "HuC6280":      FurnaceChip("PCE", 0x5, 6),
    "C140":         FurnaceChip("C140", 0xce, 24),
    "K053260":      FurnaceChip("K053260", 0xcc, 4),
    "Pokey":        FurnaceChip("POKEY", 0x94, 4),
    "QSound":       FurnaceChip("QSOUND", 0xe0, 19),
    "SCSP":        None,    # This is supported by another fork but you should just do that in a DAW so idc
    "WSwan":        FurnaceChip("SWAN", 0x96, 4),
    "VSU":          FurnaceChip("VBOY", 0x9c, 6),
    "SAA1099":      FurnaceChip("SAA1099", 0x97, 6),
    "ES5503":       FurnaceChip("ES5503", 0xd2, 32, fork="Furnace-B"),
    "ES5506":       FurnaceChip("ES5506", 0xb1, 32),
    "X1_010":       FurnaceChip("X1_010", 0xb0, 16),
    "C352":        None,    # This is supported by another fork but you should just do that in a DAW so idc
    "GA20":         FurnaceChip("GA20", 0xc7, 4),
    "Mikey":        FurnaceChip("LYNX", 0xa8, 4),
    "K007232":      FurnaceChip("K007232", 0xc6, 2),
    "K005289":     None,
    "OKIM5205":    None,
    "OKIM5232":     FurnaceChip("MSM5232", 0xbc, 8),
    "BSMT2000":    None,
    "ICS2115":     None
}

# Commands to ignore if we're not dealing with a specific chip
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

COMMAND_TO_CHIP = {item: k for k, v in CHIP_SPECIFIC_COMMANDS.items()
                   for item in v}

CHIP_NAME_ALIASES = {"PSG": "T6W28"} # same chip in VGM but not in Furnace

def vgmOperandCount(command) -> int:
    # How many bytes follow a command
    if command in (0x62, 0x63, 0x66) or 0x70 <= command <= 0x7F or 0x80 <= command <= 0x8F:
        return 0
    if 0x30 <= command <= 0x3F or command in (0x4F, 0x50, 0x94):
        return 1
    if command == 0x61 or 0x40 <= command <= 0x4E or 0x51 <= command <= 0x5F or 0xA0 <= command <= 0xBF:
        return 2
    if 0xC0 <= command <= 0xDF:
        return 3
    if command in (0x90, 0x91, 0x95) or 0xE0 <= command <= 0xFF:
        return 4
    if command == 0x92:
        return 5
    if command == 0x93:
        return 10
    if command == 0x68:
        return 11
    return 0
