/** What "New collection" asks, from the contents list and from inside the picker. */
import type { Router } from '@angular/router';
import type { Observable } from 'rxjs';

import type { Surfaces } from '../../../shared/ui/surface';
import { libraryLinks } from '../data/library-links';
import type { Change, LibraryChanges } from '../tags/library-changes';
import { openNameDialog } from '../tags/name-dialog';
import type { NameFormOptions } from '../tags/name-form';

export function newCollectionForm(
  send: (name: string, idempotencyKey: string) => Observable<Change>,
  saved: (change: Change, name: string) => void,
  reopen: () => void,
): NameFormOptions & { hint: (typed: string) => string } {
  return {
    id: 'library-new-collection',
    initial: '',
    version: null,
    what: 'The collection',
    unsaved: (name) => `The new collection “${name}” isn’t made yet.`,
    takenText: (existing) => `You already have a collection “${existing.name}”. Pick another name.`,
    hint: () => 'For example a room or a project',
    send,
    saved,
    reopen,
  };
}

export interface NewCollectionServices {
  surfaces: Surfaces;

  changes: LibraryChanges;

  router: Router;
}

export function reportCreated(
  { changes, router }: NewCollectionServices,
  change: Change,
  name: string,
): void {
  changes.report(change, {
    text: () => `Collection “${name}” created`,
    action: {
      label: 'Open',
      run: () => void router.navigateByUrl(libraryLinks.collection(change.id)),
    },
  });
}

/** The dialog on its own. It goes on with what was kept of a "New collection" that was closed. */
export function openNewCollectionDialog(
  services: NewCollectionServices,
  origin?: HTMLElement,
): void {
  openNameDialog(
    services.surfaces,
    'New collection',
    {
      ...newCollectionForm(
        (name, idempotencyKey) => services.changes.createCollection(name, idempotencyKey),
        (change, name) => reportCreated(services, change, name),
        () => openNewCollectionDialog(services),
      ),
      button: 'Create',
      busyText: 'Creating',
    },
    origin,
  );
}
