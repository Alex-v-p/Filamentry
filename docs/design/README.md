# Approved design

The repository's copy of the approved design. Each destination has a spec (`D<n>.md`) and a flow table (`flows/D<n>.md`, one row per control). `D0.md` holds everything shared; a destination spec only says where it differs.

| Spec | Covers |
| --- | --- |
| [D0](D0.md) | Look, shell, navigation, shared patterns |
| [D1](D1.md) | Library |
| [D2](D2.md) | Model page |
| [D3](D3.md) | Add and import |
| [D4](D4.md) | Filament |
| [D5](D5.md) | Planner |
| [D6](D6.md) | Printer, and the form for a print's result |
| [D7](D7.md) | Alerts and camera detection |
| [D8](D8.md) | AI |
| [D9](D9.md) | Sign-in, setup, activity, settings, storage |
| [D10](D10.md), [data](D10-data.md) | Models with several parts |
| [The quick way](QUICK-WAY.md) | Everyday tap limits, changes since approval and what to redesign |

The version for the whole app is canvas 1798361565-6bc6. Alex approved D0, D1, D2 and D10 himself, including minor changes. D3 to D9 were approved on his behalf after an independent review, as he asked; his later comments become fixes. Some specs have a table "Left out by build for now": those parts wait for an API that doesn't exist yet.

- `kit/filamentry.css`, `kit/kit.mjs` and `kit/kit-ui.mjs` are the canvas sources of the tokens, icons and markup. The app's version lives in `apps/web/src/styles/` and `apps/web/src/app/shared/ui/`.
- The pictures of the boards are too large for Git. They are on the canvas named in each spec.
