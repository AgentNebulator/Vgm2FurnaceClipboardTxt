- .vgm to furnace tracker clipboard converter
- original [vgm2txttrackers](https://hqrips.mirahezce.org/wiki/Vgm2txttrackers) copyleft nitrofurano, aug'22 (  )
- python adaptation by agentnebulator and faces in the clouds (telescopeman)
- adapted for the use of high quality ripping on SiIvaGunner

-------------------------------

Currently only supports YM2203, Pokey, SAA1099, and HuC6280 only. We plan to incorporate most chips from the original vgm2txttrackers tools, with a priority on ones that don't have other good tools ...and excluding ones where it doesn't make sense to make rips in a tracker at all (looking at you, Genesis)!

Most notable inaccuracies:
- Fine pitch events are totally discarded
- Octaves may be offset by one
- HuC6280 has weird buggy noise, so you may want to replace it with a rendered stem in your rip.
- HuC6280 has no sample support.
See the Issues tab for a list of other known bugs.

-------------------------------

AI disclosure: Claude was used for debugging help and deciphering the weird variable names from vgm2txttrackers.
