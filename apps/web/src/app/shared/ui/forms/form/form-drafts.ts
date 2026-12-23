import { Injectable, effect, inject } from '@angular/core';

import { survivesJson } from '../../../../core/api/idempotency';
import { SessionStore } from '../../../../core/auth/session-store';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import type { AnsweredQuestion } from './conflict-question';
import { LoadedRecord } from './edit-form-types';
import { FieldDescriptions, isNewerVersion, keysOf } from './merge';
import type { SaveAttempt, UnsentSave } from './save-run';

/** What has to survive the sign-in page: the typed values and what they were based on. */
export interface FormDraft<Model> {
  values: Partial<Model>;
  base: Partial<Model>;
  version: number | null;

  /** The answer to a question about a newer version, when its save found a mistake. */
  answered?: AnsweredQuestion<Model> | null;

  /** The save that got no answer, or that needs the sign-in first. */
  save?: DraftSave<Model>;
}

/** A save with its key: a second try after signing in is still the same save. */
export interface DraftSave<Model> extends UnsentSave<Model> {
  /** It may have worked, so it is looked up before anything else. */
  isUnanswered: boolean;

  /** False when a password or a file is missing here: then it can only be looked up. */
  canRepeat: boolean;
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
    const { discards } = inject(PendingSaves);

    // Signing out also drops what a form left behind that didn't open again since the last sign-in.
    effect(() => {
      if (discards() > 0) {
        this.forgetAll();
      }
    });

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

  // The newer version can be the draft's own save, as long as nobody knows whether it worked.
  const isNewer = isNewerVersion(record.version, draft.version) && !draft.save?.isUnanswered;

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
  answered: AnsweredQuestion<Model> | null,
  save?: DraftSave<Model>,
): FormDraft<Model> {
  return {
    values: withoutSecrets(fields, values),
    base: withoutSecrets(fields, base.values),
    version: base.version,
    answered: answered && keptAnswer(fields, answered),
    save,
  };
}

/** A save as it can be kept outside the form. */
export function draftSaveOf<Model>(
  fields: FieldDescriptions<Model>,
  { attempt, key }: UnsentSave<Model>,
  isUnanswered: boolean,
): DraftSave<Model> {
  const canRepeat = !hasSecrets(fields, attempt.values) && survivesJson(attempt);

  return { attempt: keptAttempt(fields, attempt), key, isUnanswered, canRepeat };
}

/** Whether a password was typed: then the same values can't be sent once the form is gone. */
export function hasSecrets<Model>(fields: FieldDescriptions<Model>, values: Model): boolean {
  return keysOf(fields).some((key) => !!fields[key].secret && !!values[key]);
}

export function keptAttempt<Model>(
  fields: FieldDescriptions<Model>,
  attempt: SaveAttempt<Model>,
): SaveAttempt<Model> {
  return {
    ...attempt,
    // Without its secrets it is only ever compared and shown, never sent.
    values: withoutSecrets(fields, attempt.values) as Model,
    base: withoutSecrets(fields, attempt.base) as Model,
    notUsed: attempt.notUsed && withoutSecrets(fields, attempt.notUsed as Model),
    answered: attempt.answered && keptAnswer(fields, attempt.answered),
  };
}

function keptAnswer<Model>(
  fields: FieldDescriptions<Model>,
  { question, otherKeys }: AnsweredQuestion<Model>,
): AnsweredQuestion<Model> | null {
  const { base, mine, current, changedAt, unreadable } = question;

  // These hold the values as text.
  const conflicts = question.conflicts.filter(({ keys }) =>
    keys.every((key) => !fields[key].secret),
  );
  const keptKeys = conflicts.flatMap(({ keys }) => keys);

  if (!conflicts.length) {
    return null;
  }

  return {
    otherKeys: otherKeys.filter((key) => keptKeys.includes(key)),
    question: {
      base: withoutSecrets(fields, base) as Model,
      mine: withoutSecrets(fields, mine) as Model,
      current: { ...current, values: withoutSecrets(fields, current.values) as Model },
      conflicts,
      changedAt,
      unreadable,
    },
  };
}

function withoutSecrets<Model>(fields: FieldDescriptions<Model>, values: Model): Partial<Model> {
  const keys = keysOf(fields).filter((key) => !fields[key].secret && key in (values as object));

  return Object.fromEntries(keys.map((key) => [key, values[key]])) as Partial<Model>;
}
