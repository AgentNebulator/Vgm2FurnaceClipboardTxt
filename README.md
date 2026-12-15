- .vgm to furnace tracker clipboard converter
- copyleft nitrofurano, aug'22 ( https://hqrips.miraheze.org/wiki/Vgm2txttrackers )
- python adaptation, vgz support and TN comments by agentnebulator ( https://hqrips.miraheze.org/wiki/User:AgentNebulator/Vgm2FurnaceClipboardTxt_ym2203_02 )
- further adaptation and T2N comments by faces in the clouds (telescopeman)
- adapted for the use of high quality ripping on SiIvaGunner
-------------------------------

Using THIS documentation as a base https://vgmrips.net/wiki/VGM_Specification

-------------------------------
Bugs/issues:
  - Currently only supports YM2203 and Pokey only.
  - The fine pitch gets discarded
  - The instruments don't import at all, you'll currently need to use another tool to get those.

Current plans:
  - Incorporate most chips from the original vgm2txttrackers toolset
  - with a priority on ones that don't have other good tools
  - ...and excluding ones where it doesn't make sense to make rips in a tracker at all (looking at you, Genesis)

-------------------------------

AI disclosure: I used Claude for debugging help and deciphering the weird variable names.
