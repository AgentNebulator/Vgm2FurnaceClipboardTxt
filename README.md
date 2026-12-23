- .vgm to furnace tracker clipboard converter
- original [vgm2txttrackers](https://hqrips.miraheze.org/wiki/Vgm2txttrackers) copyleft nitrofurano, aug'22
- python adaptation by agentnebulator and faces in the clouds (telescopeman)
- adapted for the use of high quality ripping on SiIvaGunner

Requires Python 3.12+.

-------------------------------

Currently supports:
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

We may incorporate a few more chips, with a focus on ones that don't have other good tools ...and excluding ones where it doesn't make sense to make rips in a tracker at all (looking at you, Genesis)!

Most notable inaccuracies:
- Fine pitch events (pitch bends and other detuning) are totally discarded across the board. The discarded info is written to debug so you can hopefully figure it out by cross-referencing.
- HuC6280 has weird buggy noise, so you may want to replace it with a rendered stem in your rip.
- HuC6280 has no sample support.
- VSU is very buggy especially with note lengths, you should adjust those by ear.
- WonderSwan samples are a bit buggy
- ES5503 doesn't export samples correctly, we'll need to do .fur writing to make that work.

See the Issues tab for a list of other known bugs.

ES5503 (Apple IIgs) requires LTVA1's Furnace-B fork. You can find that here: https://github.com/LTVA1/furnace/releases/tag/nightly-build

-------------------------------

AI disclosure: Claude was used for debugging help and deciphering the weird variable names from vgm2txttrackers.
