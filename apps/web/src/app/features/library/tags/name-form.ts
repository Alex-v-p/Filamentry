/** The one-field form behind "New collection", "Rename" and "Save this search". */
import { signal } from '@angular/core';
import { Observable, of } from 'rxjs';
import { maxLength, required } from '@angular/forms/signals';

import { CurrentRecord, createEditForm } from '../../../shared/ui/forms';
import type { Change } from './library-changes';

export const LONGEST_NAME = 60;

export interface NameValues {
  name: string;
}

/** What has the name already, from the refusal `name_taken`. */
export interface Existing {
  id: string;

  name: string;

  version: number;
}

export interface NameFormOptions {
  /** Unique per form and record. */
  id: string;

  initial: string;

  /** Null for a new one. */
  version: number | null;

  /** A shorter limit than that of most names, with its own words. */
  limit?: { length: number; message: string };

  /** "The collection", for "The collection isn’t saved". */
  what: string;

  /** For the question before closing, such as "The new collection “Garden” isn’t made yet." */
  unsaved: (name: string) => string;

  send: (name: string, idempotencyKey: string, version: number | null) => Observable<Change>;

  /** Why the name can't be used. Without it the server's own words show. */
  takenText?: (existing: Existing) => string;

  /** Needed for a rename: reads the newest name after another device changed it. */
  readCurrent?: () => Observable<CurrentRecord<NameValues>>;

  saved: (change: Change, name: string) => void;

  reopen: () => void;
}

/** Call in an injection context. */
export function createNameForm(options: NameFormOptions) {
  const existing = signal<Existing | null>(null);
  let sentName = options.initial;

  const limit = options.limit ?? {
    length: LONGEST_NAME,
    message: `A name has at most ${LONGEST_NAME} characters.`,
  };

  const form = createEditForm<NameValues, Change>({
    id: options.id,
    record: { values: { name: options.initial }, version: options.version },
    fields: { name: { label: 'Name', noun: 'the name' } },
    rules: (path) => {
      required(path.name, { message: 'Enter a name.' });
      maxLength(path.name, limit.length, { message: limit.message });
    },
    send: (request) => {
      sentName = request.values.name;
      existing.set(null);

      return options.send(sentName, request.idempotencyKey, request.version);
    },
    readStored: (result) => of(result as unknown as Change),
    readCurrent: options.readCurrent,
    explain: (problem) => {
      const { takenText } = options;

      if (problem.code !== 'name_taken' || !takenText) {
        return null;
      }

      const found = problem.context as unknown as Existing;
      const message = takenText(found);

      existing.set(found);

      return { name: { message, summary: message } };
    },
    whenClosed: {
      name: ({ name }) => name || 'the name',
      about: options.what,
      reopen: options.reopen,
      saved: (change) => options.saved(change, sentName),
    },
    onSaved: (change) => options.saved(change, sentName),
  });

  return { form, existing: existing.asReadonly() };
}
