# D10 / B14: models with several parts, the shape the screens need
Status: design's proposal to build. Needs, not endpoint names. Build owns the contract.

## Records
| Record | Holds | Notes |
|---|---|---|
| Model | name, sources, tags, collections, notes | always has at least one part |
| Part | name, order, **needed per set** (integer ≥ 1), **kind**: needed · test print · optional | A model with one part shows no part level anywhere. A part is not a mesh piece inside a file: the two sleeve halves are one part |
| Part revision | files, dimensions, note, fit result (fits, poor fit, not checked), **in use** flag | exactly one revision in use per part. The catalogue's model versions become revisions of the single part |
| Plate | project-local number kept as text ("06"), name, slicer project version, **contents**: list of part revision + copies | many-to-many: one plate can hold several parts, one part can be on several plates. A plate can hold contents that are "not recognised" |
| Estimate | per plate, per filament it was made for (colour and material) and per colour channel (grams, seconds), with its origin: slicer or entered by the owner | grams per part are known only when the plate holds that part alone; otherwise "Unknown, plate total 135.23 g" |
| Project | one or more models with **sets** (how many complete copies) | progress belongs to the project, so building a second enclosure starts at 0 |
| Print result per plate item | copies that came out good, copies failed | asked when a print is confirmed; default: all good for a success, none for a failure |

## Derived (never stored by the web app)
- needed = needed per set × sets; done = good copies in this project whose revision counts in it; on a plate now; planned; still to do = needed − done, never below 0; spare = done above needed.
- A part is ready when done ≥ needed. A project is finished when all needed parts are ready. The date of an edit that completes it is the date it was finished. A finished or stopped project keeps its own copy of parts and numbers. Test prints and optional parts never block "finished"; test prints can hold plates back through a fit check.
- Pieces done / needed is the headline ("9 of 14 pieces"), plates done is secondary. A plate confirmed as Good or Partly good with unknown contents counts as done; its pieces stay unknown ("4 of 14, unknown for 1 plate").

## Colour and material
- A part holds accepted colours and at most one matching group per model; a project copies them and decides from then on.
- Another colour than the plate was sliced in: the owner's OK plus figures for that colour, typed or from a file. Another material: the OK plus a sliced file for it. The OK belongs to one planned print; a second try or another copy asks again. The figures stay with the plate.
- A plate can be tied to one spool, or to the brand, family or finish of a spool, per project (D5, K26.10 and K26.29).
- An estimate names the file it came from. The plate stores which file is its project and why (the only one, by date, or the owner's answer): D3.md, "Which file is the project of the plate". A `.gcode.3mf` never is. When it counts as current: D3.md, "When figures count as current"; an old estimate is never planned or newly reserved (one exception in D5.md, "What then moves, the one named exception"). One from a sliced file without the plate's shape (every `.gcode`, and a `.gcode.3mf` that doesn't hold it) also holds "confirmed by the owner" with the time, per file and plate; without it, it can't be planned, and a later change to the plate makes it old.

## Changing one part's revision
- Other parts are untouched.
- Plates that contain the old revision become "holds an older version" and cannot be planned until a new slice is attached, or the owner says "Print revision 1 anyway" (only for that build).
- A print whose contents are filled in later gets the revision that was in use when it was printed. A piece that is named "a new revision" or "a new part" after its plate was printed gets the revision that was just named.
- Pieces already printed from the old revision: the owner chooses per revision and project, once for all its prints, **keep them** (count as done) or **print again** (go back to still to do; history stays). The answer also covers a print of the old revision that is running or not confirmed yet.

## Reprinting a part
- One part on its own plate: that plate can be planned again.
- A part that shared a plate: either reprint the whole plate (the extra pieces become spares) or make a new plate in OrcaSlicer and attach it. The app says which, it never splits a plate itself.

## Import
- Objects in a 3MF map to parts by object name and shape. The owner confirms the grouping once: merge objects into one part, split, rename, set needed, mark as test or optional. Same shape on several plates = one part, needed = the sum of copies.
- A later import of the same project maps to the existing parts by shape hash, then name; differences are shown (new revision, new part, missing part), nothing is removed.

## The fixture enclosure in this shape
| Part | Kind | Needed | Plates (copies) | Colour |
|---|---|---|---|---|
| Frame | needed | 1 | 04 (1) | White |
| Drive rail | needed | 8 | 03 (2), 07 (2), 08 (2), 09 (2) | White |
| Rear sleeve | needed | 1 | 05 (1) | Black |
| Front hood | needed | 1 | 06 (1) | Black |
| Grille | needed | 1 | 06 (1) | Black |
| Lower panel | needed | 1 | 10 (1) | Black |
| Upper panel | needed | 1 | 11 (1) | Black |
| Clip test | test print | 1 | 01 (1) | Black |
| Sleeve test | test print | 1 | 01 (1) | Black |
| Four-bay gauge | test print | 1 | 02 (1) | White |
| Nut holder | optional | 1 | 12 (1) | White |

7 needed parts, 14 needed pieces. Plate 06 holds two parts, Drive rail is spread over four plates. The split of plates 01 and 06 into parts and "pair = 2 pieces" come from the plate names in `plates.csv`; they are demo data.

## Demo story (one timeline, used on every D10 screen)
1. Import `nas-enclosure.3mf` and its sliced file: 12 plates, 11 parts confirmed.
2. Plan accepted Thu 15 Jan 18:10 (order 01, 02, 10, 04, 03, 11, 05, 07, 08, 06, 09).
3. Sun 18 Jan 17:05: 01, 02, 10, 04, 03, 11, 05 confirmed. Pieces done: Lower panel, Frame, 2 rails, Upper panel, Rear sleeve = 6 of 14. The owner finds the Rear sleeve too tight.
4. New revision of Rear sleeve only: revision 2 replaces revision 1, "print again". Done 5 of 14. Plate 05 needs a new slice.
5. Plate 06 (Front hood and Grille) runs Sun night and fails Mon 19 Jan; 44 g of Black B measured, 114 g left. Neither piece is good. Retry needs 150 g on one spool: not available, the plan says so.
6. A new black spool "Black E" (code B-08, 1,000 g on it) is added. Plates 06 and 05 (new slice) are planned again.
7. Finished on Tue 20 Jan 04:09: 14 of 14 pieces, history shows one failed print and one replaced part.

Other branches, not part of the timeline: Q10 and Q19 (plate 06 finishes Mon 06:01, hood good, grille failed, 136 g weighed, Black B 22 g left), Q22.1 (one of two rails bad), Q23.4 to Q23.10 (white or PLA).
The two prints outside the plan of Thursday (label, test clip) belong to D6 and are left out of the amounts here, except in Q23.11 and Q23.12. Times follow D5: the test clip ran first, so plate 01 ran Thu 19:45 to 21:54 and plate 02 Thu 22:09 to Fri 01:02. No D10 board shows those two times. Slots: Lower panel used slot 3 (Black C), Upper panel slot 4 (Black D), the hood and grille slot 3 (Black B), the second try slot 4 (Black E). White on D10 boards: 584 g, 249 g before plate 03, 124 g before plate 09, 82 g after it.
Invented: temperatures and times of looking on Q8, Q9, Q10, Q29 and Q33, the weighing of 136 g, the white figures of Q23.8, the new slice of plate 05, the plate "13 Name plate" of Q20.16 (figures of the door sign in D3), the ties on Q23.13.
