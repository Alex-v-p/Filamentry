# Changelog

## Unreleased

First version in progress. No finished screens yet; the parts below work through the API and the worker.

- **Sign-in:** one password behind a one-time setup code, sessions with sign-out everywhere, delayed retries, password reset with `python -m filamentry.auth.reset`.
- **Saves:** when the answer to a save gets lost, the API can look up whether it was stored, was refused (and why) or never arrived.
- **Activity:** a searchable history of what changed, when and by whom.
- **Library:** models with one or more parts, revisions, fit results, sources, tags, collections, favourites, files stored once, and search in English and Dutch that shows why something matched.
- **Imports:** STL, 3MF and G-code read in a separate, limited process; plates, slices, estimates, previews, proposals for parts and a watched folder.
- **Filament:** spools with short codes, weigh-ins, slots, reservations and a ledger that deducts only what the owner confirms.
- **Printer:** read-only monitoring with the synthetic replay, print history, matching, prints to confirm and a camera relay.
- **Alerts:** a local inbox with one alert per problem. An outage that returns within 10 minutes stays the same alert, and each kind can be muted.
- **Centauri Carbon 2:** a read-only provider, off by default. It is unverified and has never been tested on a real printer.
- **AI:** optional, with an OpenAI-compatible or a sample provider: questions, suggestions to review and visual detection.
- **Web app:** the frame around every page: navigation for desktop and phone, printer status, offline notice, keyboard shortcuts, light and dark. The destinations themselves still say that they aren't built yet.
- **Forms and lists:** shared fields, pickers, menus, dialogs and tables. Unsaved changes are asked about before a page closes, also with Back, and Back undoes a filter or closes what is open.
- **Operations:** API, worker, database, web app and printer replay in Docker Compose.
- Objects with one shape but different names are asked about instead of being merged into one part, and a part you split stays split after a later import.
- Objects from a file only join a part by themselves when that is certain; for all others the app asks and keeps their names and copies.
- Answering an older import late no longer puts an older version back, and an answer about parts counts for every waiting file with the same objects.
- A sliced file that writes 0 g for a filament it uses now shows the grams and the plate total as unknown, not 0 g.
- After a server error the app no longer says that nothing was changed when a save may have been stored, and trying again never saves it twice.
- Confirming a print twice can no longer make the print and the filament history differ.
- A print with unknown plate contents is shown as unknown, not as 0 prints.
- Long camera trials no longer interrupt printer watching.
- A tag you typed or refused yourself no longer leaves a suggestion stuck.
- A save without an answer is looked up: nothing is stored twice and nothing you typed is lost.
- Closing a form, drawer or dialog with something typed in it asks first, whichever way you close it.
