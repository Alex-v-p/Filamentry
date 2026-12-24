/** What "New collection" asks, from the contents list and from inside the picker. */
import type { Observable } from 'rxjs';

import type { Change } from '../tags/library-changes';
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
