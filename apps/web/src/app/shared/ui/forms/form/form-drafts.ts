import { Injectable, effect, inject } from '@angular/core';

import { SessionStore } from '../../../../core/auth/session-store';
import { LoadedRecord } from './edit-form-types';
import { FieldDescriptions, isNewerVersion, keysOf } from './merge';

/** What has to survive the sign-in page: the typed values and what they were based on. */
export interface FormDraft<Model> {
  values: Partial<Model>;
  base: Partial<Model>;
  version: number | null;
}

const PREFIX = 'filamentry.draft.';

/** Long enough to come back to the page and open its form again. */
const FORGET_AFTER_MS = 60_000;

/**
 * Half-filled forms, kept in this browser tab only while a sign-in is needed. A form takes its
 * draft back when it opens again; what nobody took is removed soon after signing in.
 */
@Injectable({ providedIn: 'root' })
export class FormDrafts {
  private readonly session = inject(SessionStore);

  constructor() {
    effect((onCleanup) => {
      if (this.session.state() !== 'signed_in') {
        return;
      }

      const timer = setTimeout(() => this.forgetAll(), FORGET_AFTER_MS);

      onCleanup(() => clearTimeout(timer));
    });
  }

  needsSignIn(): boolean {
    return this.session.state() === 'signed_out';
  }

  keep<Model>(id: string, draft: FormDraft<Model>): void {
    try {
      sessionStorage.setItem(PREFIX + id, JSON.stringify(draft));
    } catch {
      // Storage can be blocked or full. The form itself still holds everything.
    }
  }

  /** Reads and removes it. */
  take<Model>(id: string): FormDraft<Model> | null {
    if (this.needsSignIn()) {
      return null;
    }

    try {
      const stored = sessionStorage.getItem(PREFIX + id);

      this.forget(id);

      return JSON.parse(stored ?? 'null') as FormDraft<Model> | null;
    } catch {
      return null;
    }
  }

  forget(id: string): void {
    try {
      sessionStorage.removeItem(PREFIX + id);
    } catch {
      // Nothing was stored either.
    }
  }

  private forgetAll(): void {
    try {
      Object.keys(sessionStorage)
        .filter((key) => key.startsWith(PREFIX))
        .forEach((key) => sessionStorage.removeItem(key));
    } catch {
      // Nothing was stored either.
    }
  }
}

/** The record as it was loaded, or the draft from before a sign-in was needed. */
export function withDraft<Model>(record: LoadedRecord<Model>, draft: FormDraft<Model> | null) {
  if (!draft) {
    return { values: record.values, base: record, newer: null };
  }

  const isNewer = isNewerVersion(record.version, draft.version);

  return {
    values: { ...record.values, ...draft.values },
    base: { values: { ...record.values, ...draft.base }, version: draft.version },
    newer: isNewer ? { ...record, changedAt: null } : null,
  };
}

/** Everything but the secrets, such as passwords. */
export function draftOf<Model>(
  fields: FieldDescriptions<Model>,
  values: Model,
  base: LoadedRecord<Model>,
): FormDraft<Model> {
  const keys = keysOf(fields).filter((key) => !fields[key].secret);
  const pickKept = (model: Model) =>
    Object.fromEntries(keys.map((key) => [key, model[key]])) as Partial<Model>;

  return { values: pickKept(values), base: pickKept(base.values), version: base.version };
}
