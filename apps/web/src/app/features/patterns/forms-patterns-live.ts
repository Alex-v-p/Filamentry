import { Component, Injectable, computed, inject, signal } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { Observable, delay, of, throwError } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';
import { PendingSaves } from '../../core/saves/pending-saves';
import { SaveOutcome, SaveOutcomes } from '../../core/saves/save-outcomes';
import { Button } from '../../shared/ui/button/button';
import {
  ChangedElsewhereNote,
  CurrentRecord,
  EditFormDirective,
  GramsField,
  MistakeSummary,
  SaveProblem,
  SaveRequest,
  SaveStatusText,
  SelectField,
  TextAreaField,
  TextField,
  askConflictsInDialog,
  createEditForm,
  gramsText,
  lengthRule,
  nameRule,
  requiredRule,
  sameGrams,
} from '../../shared/ui/forms';
import { PickOption, UnsavedChanges } from '../../shared/ui/surface';

interface SpoolValues {
  name: string;
  weight: string | null;
  notes: string;
}

type Answer = 'works' | 'lost' | 'silent' | 'refused' | 'changed';

const ANSWER_AFTER_MS = 800;

const LOOK_UP_AFTER_MS = 4_000;

const NO_ANSWER = new ApiProblem({
  kind: 'unreachable',
  status: 0,
  code: 'unreachable',
  detail: '',
});

const DISK_FULL = new ApiProblem({
  kind: 'problem',
  status: 507,
  code: 'disk_full',
  detail: 'The server’s disk is full.',
});

/** Knows which keys were saved, and takes its time to say so. */
@Injectable()
class PretendServer {
  readonly saved = new Map<string, CurrentRecord<SpoolValues>>();

  read(key: string): Observable<SaveOutcome> {
    const state = this.saved.has(key) ? 'done' : 'closed';

    return of<SaveOutcome>({ state, result: {} }).pipe(delay(LOOK_UP_AFTER_MS));
  }
}

/** One working form with a pretend server, to try the keys, the focus and the questions. */
@Component({
  selector: 'app-forms-patterns-live',
  imports: [
    Button,
    ChangedElsewhereNote,
    EditFormDirective,
    FormField,
    GramsField,
    MistakeSummary,
    SaveProblem,
    SaveStatusText,
    SelectField,
    TextAreaField,
    TextField,
  ],
  templateUrl: './forms-patterns-live.html',
  // Its own, so that no look-up of this example leaves the page.
  providers: [PendingSaves, PretendServer, { provide: SaveOutcomes, useExisting: PretendServer }],
})
export class FormsPatternsLive {
  protected readonly answers: PickOption<Answer>[] = [
    { value: 'works', text: 'Saves' },
    { value: 'lost', text: 'Saves, answer lost' },
    { value: 'silent', text: 'Never gets it' },
    { value: 'refused', text: 'Says no' },
    { value: 'changed', text: 'Has a newer version' },
  ];

  protected readonly answer = signal<Answer | null>('works');

  private readonly server = inject(PretendServer);

  private record: CurrentRecord<SpoolValues> = {
    values: { name: 'Black E', weight: '1214.00', notes: '' },
    version: 1,
    changedAt: null,
  };

  protected readonly form = createEditForm<SpoolValues, CurrentRecord<SpoolValues>>({
    id: 'patterns-spool',
    subject: 'Black E',
    record: this.record,
    fields: {
      name: { label: 'Name', noun: 'the name' },
      weight: {
        label: 'Weight on the scale',
        noun: 'the weight',
        same: sameGrams,
        show: (weight) => (weight === null ? 'Unknown' : `${gramsText(weight)} g`),
      },
      notes: { label: 'Notes', noun: 'the notes', plural: true },
    },
    rules: (path) => {
      nameRule(path.name, 'Give the spool a name.');
      requiredRule(path.weight, 'Enter the weight.');
      lengthRule(path.notes);
    },
    send: (request) => this.send(request),
    readStored: () => of(this.record),
    readCurrent: () => of(this.record),
    // The pretend server is gone with the page, so nothing goes on after it.
    whenClosed: {
      name: ({ name }) => name,
      about: 'Example spool',
      reopen: () => undefined,
      saved: () => undefined,
    },
    readSaved: (saved) => saved,
    // The pretend server forgets everything at a reload.
    keepsNothing: true,
  });

  protected readonly unchanged = computed(() => !this.form.changed());

  private readonly unsaved = inject(UnsavedChanges);

  constructor() {
    // On a page the question about a newer version is a dialog (P10.13).
    askConflictsInDialog(this.form, {
      title: 'This spool changed on another device',
      what: 'The spool',
    });
  }

  /** Cancel is one of the ways of closing, so it asks too (P19). */
  protected async cancel(): Promise<void> {
    if (await this.unsaved.confirmLeaving()) {
      this.form.discard();
    }
  }

  private send(request: SaveRequest<SpoolValues>): Observable<CurrentRecord<SpoolValues>> {
    const known = this.server.saved.get(request.idempotencyKey);

    if (known) {
      return of(known);
    }

    if (this.answer() === 'silent') {
      return throwError(() => NO_ANSWER);
    }

    if (this.answer() === 'refused') {
      return throwError(() => DISK_FULL);
    }

    if (this.answer() === 'changed') {
      this.answer.set('works');
      this.record = {
        values: { ...this.record.values, name: 'Black F' },
        version: this.record.version! + 1,
        changedAt: '2026-01-15T17:14:00Z',
      };
    }

    if (request.version !== this.record.version) {
      const refusal = new ApiProblem({
        kind: 'problem',
        status: 409,
        code: 'changed_elsewhere',
        detail: '',
      });

      return throwError(() => refusal);
    }

    this.record = {
      values: { ...this.record.values, ...request.changes },
      version: this.record.version! + 1,
      changedAt: null,
    };

    this.server.saved.set(request.idempotencyKey, this.record);

    return this.answer() === 'lost'
      ? throwError(() => NO_ANSWER)
      : of(this.record).pipe(delay(ANSWER_AFTER_MS));
  }
}
