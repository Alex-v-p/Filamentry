import { Signal } from '@angular/core';
import { SchemaFn } from '@angular/forms/signals';
import { Observable } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import { FieldMistake } from '../fields/field-base';
import { FieldConflict, FieldDescriptions } from './merge';

export interface LoadedRecord<Model> {
  values: Model;

  /** The record's version number; `null` for something new. */
  version: number | null;
}

/** The record as it is on the server now. */
export interface CurrentRecord<Model> extends LoadedRecord<Model> {
  /** When it was changed there, as a UTC instant; `null` when that isn't known. */
  changedAt: string | null;
}

export interface SaveRequest<Model> extends LoadedRecord<Model> {
  idempotencyKey: string;

  /** Only what differs from the values the save starts from, for a PATCH. */
  changes: Partial<Model>;

  /** After "Use mine" or "Use the other": the values that were not used, for Activity. */
  notUsed: Partial<Model> | null;
}

/** Mistakes the server found, per field. */
export type FieldRefusals<Model> = Partial<
  Record<keyof Model & string, Pick<FieldMistake, 'message' | 'summary'>>
>;

export interface EditFormOptions<Model extends object, Saved> {
  /** Unique per form and record, such as `edit-model-12`. */
  id: string;

  /** What the form is about, for "You changed the name of Black E.". */
  subject?: string;

  /** For the question before leaving: "New plans keep using the old time." */
  whatStays?: string;

  record: LoadedRecord<Model>;
  fields: FieldDescriptions<Model>;
  rules?: SchemaFn<Model>;
  send: (request: SaveRequest<Model>) => Observable<Saved>;

  /**
   * For new records: an earlier try can have added the record although its answer never came. Saves
   * what the owner changed since then to that record; `added` is the answer of the earlier try.
   * Without this the owner is told that it was already added.
   */
  sendToAdded?: (added: Saved, request: SaveRequest<Model>) => Observable<Saved>;

  /** Needed for records with a version: reads the record again after a refused save. */
  readCurrent?: () => Observable<CurrentRecord<Model>>;

  /** Needed for a form that stays open after saving: the new record in the answer. */
  readSaved?: (saved: Saved) => LoadedRecord<Model>;

  /** Turns a refusal such as "this name is taken" into mistakes of fields. */
  explain?: (problem: ApiProblem) => FieldRefusals<Model> | null;

  onSaved?: (saved: Saved) => void;

  /** After "Use the other": close the form, "Kept the value from the other device". */
  onKeptOther?: () => void;
}

/**
 * - `kept_other`: the owner chose the other device's values.
 * - `invalid`: there are mistakes, and they are shown now.
 * - `asking`: both sides changed the same field; see `question`.
 * - `gone`: the record was deleted elsewhere.
 * - `busy`: a save was already under way.
 */
export type SaveOutcome =
  'saved' | 'kept_other' | 'invalid' | 'failed' | 'asking' | 'gone' | 'busy';

export interface ConflictQuestion<Model> {
  conflicts: readonly FieldConflict<Model>[];
  changedAt: string | null;
}

/** One line of the list on top of a long form. */
export interface FormMistake {
  text: string;
  element: HTMLElement | null;
  focus: () => void;
}

/** An `EditForm` without the types of its values, for the pieces that work with every form. */
export interface AnyEditForm {
  readonly fieldCount: number;
  readonly attempts: Signal<number>;
  readonly mistakes: Signal<FormMistake[]>;
  readonly saving: Signal<boolean>;
  readonly slow: Signal<boolean>;
  readonly problem: Signal<ApiProblem | null>;
  readonly savedAt: Signal<string | null>;
  readonly question: Signal<ConflictQuestion<never> | null>;
  readonly changedElsewhere: Signal<ConflictQuestion<never> | null>;

  save(): Promise<SaveOutcome>;
  useMine(): Promise<SaveOutcome>;
  useOther(): Promise<SaveOutcome>;
  dismissQuestion(): void;
  showChangedElsewhere(): void;
  typedText(): string;
  rememberField(element: HTMLElement): void;
  focusLastField(): void;
}
