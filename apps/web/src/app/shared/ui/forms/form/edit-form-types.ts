import { Signal } from '@angular/core';
import { SchemaFn } from '@angular/forms/signals';
import { Observable } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import { SaveOutcome as ServerOutcome } from '../../../../core/saves/save-outcomes';
import type { ItemRef } from '../../../../core/saves/typed-text';
import { FieldMistake } from '../fields/field-base';
import { FieldConflict, FormShape } from './merge';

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
  override_tokens?: string[];

  /** Only what differs from the values the save starts from, for a PATCH. */
  changes: Partial<Model>;

  /** After "Use mine" or "Use the other": the values that were not used, for Activity. */
  notUsed: Partial<Model> | null;
}

/** Mistakes the server found, per field. */
export type FieldRefusals<Model> = Partial<
  Record<keyof Model & string, Pick<FieldMistake, 'message' | 'summary'>>
>;

export type SaveOutcomeResult = ServerOutcome['result'];

/** How the messages speak of a form that is closed, and what they lead to. */
export interface WhenClosed<Model, Saved> {
  /** In a sentence: "Black E", "the weight of Black B". */
  name: (values: Model) => string;

  /** Its line in the list "Not saved", such as "356 g". By default the name. */
  title?: (values: Model) => string;

  /** "New spool", "Weight of Black B" */
  about: string;

  /** Opens the form again; it finds its values by itself. */
  reopen: () => void;

  /**
   * After a reload the page that knew `reopen` and `saved` is gone. The address then opens the form
   * again; by default the one the form was opened at, so a form without an address needs this.
   */
  address?: string;

  /** After a reload, after "No answer about": "adding Black E". By default "saving Black E". */
  doing?: (values: Model) => string;

  /** After a reload: "Black E added". By default "Black E saved". */
  savedText?: (values: Model) => string;

  /** It was saved after all: the normal message, such as "Black E added" with Undo. */
  saved: (saved: Saved) => void;
}

export interface EditFormOptions<Model extends object, Saved> extends FormShape<Model> {
  /** Unique per form and record, such as `edit-model-12`. */
  id: string;

  /**
   * The record the form changes, such as `{ noun: 'model', id: 12 }`; leave it out for something
   * new. With it, "Open again" still shows the typed text when the record was deleted meanwhile: the
   * page that reads the record reports that to `GoneItems` (`shared/ui/toast`). The dialog shows
   * each value with the `show` of its field or group, so a value that is an object needs one.
   */
  item?: ItemRef;

  /** What the form is about, for "You changed the name of Black E.". */
  subject?: string;

  /** For the question before leaving: "New plans keep using the old time." */
  whatStays?: string;

  record: LoadedRecord<Model>;
  rules?: SchemaFn<Model>;
  send: (request: SaveRequest<Model>) => Observable<Saved>;

  /** `send` counts the time by itself, such as with `withUploadLimit`. */
  hasOwnLimit?: boolean;

  /**
   * Reads the saved thing afresh, after a save without an answer turned out to have worked. The
   * stored `result` can be empty or only an ID.
   */
  readStored: (result: SaveOutcomeResult) => Observable<Saved>;

  /** What goes on when the form is closed while nobody knows whether it was saved. */
  whenClosed: WhenClosed<Model, Saved>;

  /** Needed for records with a version: reads the record again after a refused save. */
  readCurrent?: () => Observable<CurrentRecord<Model>>;

  /**
   * For a section with a rule of its own for a newer version, such as accepting a plan. The form
   * then combines nothing, asks nothing and never saves again by itself: it shows the refusal.
   */
  neverCombines?: boolean;

  /**
   * Nothing about it stays in the browser, not over a reload and not during a sign-in: no values, no
   * key and no result. For changing the password and the first setup.
   */
  keepsNothing?: boolean;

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
 * - `no_answer`: it may have worked. The fields stay locked while the app looks it up.
 * - `busy`: a save was already under way, or the form was closed meanwhile.
 */
export type SaveOutcome =
  'saved' | 'kept_other' | 'invalid' | 'failed' | 'asking' | 'gone' | 'no_answer' | 'busy';

export interface ConflictQuestion<Model> {
  conflicts: readonly FieldConflict<Model>[];
  changedAt: string | null;
}

/** One line of the list on top of a long form. */
export interface FormMistake {
  field?: string;
  message?: string;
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

  /** Nobody knows whether the last save worked. The fields are locked and Cancel is "Close". */
  readonly noAnswer: Signal<boolean>;

  /** Why it isn't saved. */
  readonly problem: Signal<ApiProblem | null>;

  /** "Choose the file again": what wasn't kept while the form was gone. Null when nothing is missing. */
  readonly fillInAgain?: Signal<string | null>;

  /** Rises when a look-up finds mistakes in fields, while nobody was waiting for them. */
  readonly lateMistakes: Signal<number>;
  readonly savedAt: Signal<string | null>;
  readonly question: Signal<ConflictQuestion<never> | null>;
  readonly changedElsewhere: Signal<ConflictQuestion<never> | null>;

  readonly unchangedEdit?: Signal<boolean>;
  readonly values?: Signal<unknown>;
  checkAgain?(): Promise<void>;
  save(overrideTokens?: string[]): Promise<SaveOutcome>;
  useMine(): Promise<SaveOutcome>;
  useOther(): Promise<SaveOutcome>;
  dismissQuestion(): void;
  showChangedElsewhere(): void;
  typedText(): string;
  rememberField(element: HTMLElement): void;
  focusLastField(): void;
}
