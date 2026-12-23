# Changelog

## Unreleased

First version in progress. No finished screens yet; the parts below work through the API and the worker.

- **Sign-in:** one password behind a one-time setup code, sessions with sign-out everywhere, delayed retries, password reset with `python -m filamentry.auth.reset`.
- **Activity:** a searchable history of what changed, when and by whom.
- **Library:** models with one or more parts, revisions, fit results, sources, tags, collections, favourites, files stored once, and search in English and Dutch that shows why something matched.
- **Imports:** STL, 3MF and G-code read in a separate, limited process; plates, slices, estimates, previews, proposals for parts and a watched folder.
- **Filament:** spools with short codes, weigh-ins, slots, reservations and a ledger that deducts only what the owner confirms.
- **Printer:** read-only monitoring with the synthetic replay, print history, matching, prints to confirm and a camera relay.
- **AI:** optional, with an OpenAI-compatible or a sample provider: questions, suggestions to review and visual detection.
- **Web app:** the frame around every page: navigation for desktop and phone, printer status, offline notice, keyboard shortcuts, light and dark. The destinations themselves still say that they aren't built yet.
- **Forms and lists:** shared fields, pickers, menus, dialogs and tables. Unsaved changes are asked about before a page closes, also with Back, and Back undoes a filter or closes what is open.
- **Operations:** API, worker, database, web app and printer replay in Docker Compose.
