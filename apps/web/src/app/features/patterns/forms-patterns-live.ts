import { Component, computed, signal } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { NEVER, Observable, delay, of, throwError } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';
import { Button } from '../../shared/ui/button/button';
import {
  ChangedElsewhereNote,
  Choice,
  ConflictChoice,
  ConflictValues,
  CurrentRecord,
  EditFormDirective,
  GramsField,
  MistakeSummary,
  SaveProblem,
  SaveRequest,
  SaveStatusText,
  SegmentedField,
  TextAreaField,
  TextField,
  createEditForm,
  gramsText,
  lengthRule,
  nameRule,
  requiredRule,
  sameGrams,
} from '../../shared/ui/forms';

interface SpoolValues {
  name: string;
  weight: string | null;
  notes: string;
}

type Answer = 'works' | 'silent' | 'changed';

const ANSWER_AFTER_MS = 800;

/** One working form with a pretend server, to try the keys, the focus and the questions. */
@Component({
  selector: 'app-forms-patterns-live',
  imports: [
    Button,
    ChangedElsewhereNote,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    GramsField,
    MistakeSummary,
    SaveProblem,
    SaveStatusText,
    SegmentedField,
    TextAreaField,
    TextField,
  ],
  templateUrl: './forms-patterns-live.html',
})
export class FormsPatternsLive {
  protected readonly answers: Choice<Answer>[] = [
    { value: 'works', text: 'Saves' },
    { value: 'silent', text: 'Doesn’t answer' },
    { value: 'changed', text: 'Has a newer version' },
  ];

  protected readonly answer = signal<Answer | null>('works');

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
    readCurrent: () => of(this.record),
    readSaved: (saved) => saved,
  });

  protected readonly unchanged = computed(() => !this.form.changed());

  private send(request: SaveRequest<SpoolValues>): Observable<CurrentRecord<SpoolValues>> {
    if (this.answer() === 'silent') {
      return NEVER;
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

    return of(this.record).pipe(delay(ANSWER_AFTER_MS));
  }
}
