# Approved design

The repository's copy of what Alex approved. Each destination has a spec (`D<n>.md`) and a flow table (`flows/D<n>.md`, one row per control). `D0.md` holds everything shared; a destination spec only says where it differs.

| Spec | Covers | Status |
| --- | --- | --- |
| [D0](D0.md) | Look, shell, navigation, shared patterns | approved |
| [D1](D1.md) | Library | approved |
| [D2](D2.md) | Model detail | approved |
| [D10](D10.md), [data](D10-data.md) | Models with several parts | approved, except the boards below |

Being corrected by design, don't build yet: Q4, Q9, Q10, Q17, Q19, Q26, Q28, A9 and M40. D3 to D9 are not approved yet and are not in this folder.

- `kit/filamentry.css`, `kit/kit.mjs` and `kit/kit-ui.mjs` are the canvas sources of the tokens, icons and markup. The app's version lives in `apps/web/src/styles/` and `apps/web/src/app/shared/ui/`.
- The pictures of the boards are too large for Git. They are on the canvas named in each spec.
