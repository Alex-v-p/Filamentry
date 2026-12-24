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
- **Sign-in pages:** the web app has its own sign-in and setup pages. When a session ends while something is typed, "Sign in again" opens over the page and nothing typed is lost or saved by itself.
- **Setup guide:** how to set up and run Filamentry, at `/guide`, also before signing in.
- **Forms and lists:** shared fields, pickers, menus, dialogs and tables. Unsaved changes are asked about before a page closes, also with Back, and Back undoes a filter or closes what is open.
- **Watched folder:** says when it is out of reach or looks like another disk, and then changes nothing until you confirm. A moved or renamed file is followed only when there is one possible answer; otherwise you say where it is now, or to stop looking for it.
- **Demo data:** the strip says which printer is shown, sample prints and alerts can be told apart from your own, and with your own printer the alert count leaves demo alerts out.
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
- With an unlinked object on a plate shared by several models, every one of those models now shows its counts as unknown, not only the first.
- A nozzle that cools down in small steps within a minute now gives an alert too, and a restart, outage or pause no longer causes a false one.
- One failed look no longer hides a nozzle that cools down or keeps its alert open, pictures count while the printer refuses its status, and a Centauri Carbon 2 print whose name is late or missing stays one print.
- A finish that moves a little at a time gives an alert once it moved 10 minutes in all.
- Time in which Filamentry itself was off no longer counts as an outage of the printer or its camera.
- Pausing the monitoring closes an open pause or temperature alert, without saying that the problem ended.
- Saying how a print went handles its alerts. A note alone leaves the question open, also after merging two records of one print.
- When nobody saw a print end, the app shows between which two moments it ended, and leaves its duration unknown.
- An alert that became new again while you were looking at it stays new.
- The share of a print that the camera checked ends at the last printer status when nobody saw the print end.
- Centauri Carbon 2: a status without the print's name no longer cuts a print in two or joins two prints, and a print that waited for its name has no duration.
- The history stores a finished sentence for every change, with links to what it is about, and says whether the change can still be undone. It reads the same after something is renamed.
- The 3D viewer shows the colours of the filament, and says "Can't compare" for sizes when the unit of a file is unknown.
- When something you are editing was deleted on another device, a dialog says so and shows what you typed, so you can still copy it.
- Accepting a suggested tag that the model already has, also in another spelling, adds nothing, says so and no longer counts as rejecting it.
- Changing a suggested tag to one that the model already has adds nothing and closes the suggestion, instead of refusing it.
- Accepting all estimates is one entry in the history, with the prints that were saved and their grams.
- The dialog for a deleted item has one button, "Close", when nothing you typed can be shown.
- The time between two looks of the camera detection is always 30 seconds and no longer a setting.
- An alert can't be closed as an action of its own any more: it closes by itself or with "Looks fine".
- When the answer to a first setup or a new password gets lost, the API can look up whether it was saved, also before anybody is signed in. The API now tells a first password from one after a reset, and where to find the code.
- A new password says how many other devices it signed out, and the history counts wrong passwords in one entry per series.
- With `FILAMENTRY_HTTPS_ADDRESS` set, the server tells a page opened over http where the app can be opened safely.
