- .vgm to furnace tracker project file (& clipboard) converter
- original [vgm2txttrackers](https://hqrips.miraheze.org/wiki/Vgm2txttrackers) copyleft nitrofurano, aug'22
- python adaptation by agentnebulator and faces in the clouds (telescopeman)
- adapted for the use of high quality ripping on SiIvaGunner

Requires Python 3.11+.

-------------------------------

The program currently supports:
- YM2203
- Pokey 
- SAA1099
- HuC6280
- Virtual Boy (VSU)
- AY-3-8910 and variants
- WonderSwan
- SCC (K051649)
- Mikey (Lynx)
- ES5503 (Apple IIgs)
- SN76489 and variants (including T6W28 which I don't believe has other tools)
- Game Boy

We may incorporate a few more chips, with a focus on ones that don't have other good tools
...and excluding ones where it doesn't make sense to make rips in a tracker at all (looking at you, Genesis)!

The most notable inaccuracies and bugs are listed on the Issues page on GitHub.
If you run into any of these, we recommend either using a rendered stem to replace the part in your rip 
and/or fixing accuracy issues by ear.

Unavoidable workarounds:

- ES5503 (Apple IIgs) requires LTVA1's Furnace-B fork. You can find that here: https://github.com/LTVA1/furnace/releases/tag/nightly-build
- Game Boy legacy clipboard output has VERY inaccurate noise due to clipboard not supporting raw frequency notes.
- Conversely, raw frequency isn't supported yet in Furnace arpeggio macros, so you may be stuck editing Game Boy on Speed 1  if your track has lots of quick changes in raw frequency values that can't be converted to instruments.

-------------------------------

AI disclosure: Claude was used for debugging and research.
