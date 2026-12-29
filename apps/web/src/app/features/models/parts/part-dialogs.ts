/** The forms and choices for parts and plate contents. */
import { Component, computed, inject, signal } from '@angular/core';
import { FormField, required } from '@angular/forms/signals';
import { Observable, of } from 'rxjs';

import { Button } from '../../../shared/ui/button/button';
import {
  ConflictChoice,
  ConflictValues,
  CurrentRecord,
  EditFormDirective,
  RecordGone,
  SelectField,
  StepperField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitIssue,
  SubmitSummary,
  TextField,
  createEditForm,
  nameRule,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import type { Done } from '../data/model-saves';
import { PURPOSE_CHOICES, PartKind } from './part-words';

export interface PartValues {
  name: string;

  quantity: number;

  kind: PartKind;
}

interface PartData {
  modelId: string;

  partId: string | null;

  version?: number;

  values: PartValues;

  button: string;

  send: (values: PartValues, key: string) => Observable<Done>;

  readCurrent?: () => Observable<CurrentRecord<EditablePart>>;

  saved: (done: Done, name: string) => void;
}

type EditablePart = Omit<PartValues, 'quantity'> & { quantity: number | null };

@Component({
  selector: 'app-part-values-dialog',
  imports: [
    Button,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    RecordGone,
    SelectField,
    StepperField,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g16" #editor="appEditForm" [appEditForm]="form">
        <app-text-field appSubmitField="name" label="Name" [formField]="form.fields.name" />

        <app-select-field
          appSubmitField="kind"
          label="Purpose"
          failedText="The purposes didn’t load"
          [options]="purposes"
          [value]="form.values().kind"
          (valueChange)="form.fields.kind().value.set($event ?? form.values().kind)"
        />

        <app-stepper-field
          appSubmitField="quantity"
          submitTarget="input"
          label="Needed"
          [least]="1"
          [most]="999"
          [formField]="form.fields.quantity"
        />

        @if (form.question()) {
          <app-conflict-values [form]="form" />
        } @else if (form.gone()) {
          <app-record-gone
            title="This part was removed"
            [typedText]="form.typedText()"
            (closed)="surface.close()"
          />
        }
      </form>

      @if (form.question()) {
        <app-conflict-choice surfaceMain [form]="form" what="The part" />
      } @else if (!form.gone()) {
        <app-submit-summary surfaceNote [feedback]="editor.submission" />
      }

      @if (!form.question() && !form.gone()) {
        <button surfaceOther appButton (click)="surface.requestClose()">
          {{ form.noAnswer() ? 'Close' : 'Cancel' }}
        </button>
      }

      @if (!form.question() && !form.gone()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          class="min-h-11"
          [saving]="form.saving()"
          (click)="editor.save()"
        >
          {{ surface.data.button }}
        </button>
      }
    </app-surface-frame>
  `,
})
class PartValuesDialog {
  protected readonly surface = injectSurface<PartData>();

  protected readonly purposes = PURPOSE_CHOICES;

  private readonly surfaces = inject(Surfaces);

  private readonly data = this.surface.data;

  protected readonly form = createEditForm<EditablePart, Done>({
    id: `part-${this.data.partId ?? `new-${this.data.modelId}`}`,
    item: { noun: 'model', id: this.data.modelId },
    record: { values: this.data.values, version: this.data.version ?? null },
    fields: {
      name: { label: 'Name', noun: 'the name' },
      quantity: { label: 'Needed', noun: 'the number needed' },
      kind: { label: 'Purpose', noun: 'the purpose' },
    },
    rules: (path) => {
      nameRule(path.name, 'Give this part a name.');
      required(path.quantity, { message: 'Enter how many are needed.' });
    },
    send: ({ values, idempotencyKey }) =>
      this.data.send(
        {
          name: values.name.trim(),
          quantity: values.quantity!,
          kind: values.kind,
        },
        idempotencyKey,
      ),
    readStored: (result) => of(result as unknown as Done),
    readCurrent: this.data.readCurrent,
    explain: (problem) =>
      problem.code === 'name_taken' ? { name: { message: problem.detail } } : null,
    whenClosed: {
      name: (values) => values.name.trim() || 'the part',
      about: 'Part',
      reopen: () =>
        openPartValues(
          this.surfaces,
          this.surface.title,
          this.data,
          document.activeElement as HTMLElement,
        ),
      saved: (done) => this.finish(done),
    },
    onSaved: (done) => {
      this.surface.close();
      this.finish(done);
    },
    onKeptOther: () => this.surface.close(),
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'The part isn’t saved.' : null,
  );

  private finish(done: Done): void {
    this.data.saved(done, this.form.values().name.trim());
  }
}

export function openPartValues(
  surfaces: Surfaces,
  title: string,
  data: PartData,
  origin: HTMLElement,
): void {
  surfaces.open<PartValuesDialog, PartData>(PartValuesDialog, {
    kind: 'dialog',
    title,
    origin,
    data,
  });
}

interface ChoiceData {
  label: string;

  text: string;

  button: string;

  choices: { value: string; text: string }[];
}

@Component({
  selector: 'app-part-choice-dialog',
  imports: [
    Button,
    SelectField,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame>
      <div class="col g16" [appSubmitFeedback]="feedback">
        <p class="m">{{ surface.data.text }}</p>

        <app-select-field
          appSubmitField="part_id"
          submitTarget="button"
          [label]="surface.data.label"
          failedText="The parts didn’t load"
          [options]="surface.data.choices"
          [(value)]="chosen"
        />
      </div>

      <app-submit-summary surfaceNote [feedback]="feedback" />

      <button surfaceOther appButton (click)="surface.close()">Cancel</button>

      <button surfaceMain appButton kind="primary" class="min-h-11" (click)="feedback.submit()">
        {{ surface.data.button }}
      </button>
    </app-surface-frame>
  `,
})
class PartChoiceDialog {
  protected readonly surface = injectSurface<ChoiceData, string>();

  protected readonly chosen = signal<string | null>(null);

  protected readonly feedback = new SubmitFeedback({
    validate: () => (this.chosen() ? [] : [{ field: 'part_id', message: 'Choose a part.' }]),
    submit: () => this.surface.close(this.chosen()!),
  });
}

export function askPartChoice(
  surfaces: Surfaces,
  title: string,
  data: ChoiceData,
  origin: HTMLElement,
): Promise<string | undefined> {
  return surfaces.open<PartChoiceDialog, ChoiceData, string>(PartChoiceDialog, {
    kind: 'dialog',
    title,
    origin,
    data,
  }).closed;
}

export interface PlateRow {
  /** Null for a line of the plate that is no part of this model now. `revisionId` names it. */
  partId: string | null;

  revisionId: string | null;

  name: string;

  copies: number;
}

interface ContentsData {
  plateName: string;

  rows: PlateRow[];

  unrecognised: number;
}

const keyOf = (row: PlateRow): string => (row.partId ?? row.revisionId)!;

/** Saving names everything on the plate, so the owner has to know about the unnamed pieces. */
function unrecognisedText(count: number): string {
  if (count === 0) {
    return '';
  }

  const pieces =
    count === 1 ? '1 piece on this plate isn’t' : `${count} pieces on this plate aren’t`;

  return `${pieces} recognised. Saving counts everything as named, so include it in the numbers below.`;
}

/** "What's on plate 06" (D10, Q20.5). */
@Component({
  selector: 'app-plate-contents-dialog',
  imports: [
    Button,
    StepperField,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame
      [unsaved]="isChanged() ? 'What’s on ' + surface.data.plateName + ' isn’t saved.' : null"
    >
      <div class="col g16" [appSubmitFeedback]="feedback">
        <p class="m">How many of each part are on this plate? 0 means it isn’t on it.</p>

        @if (hasUnlisted) {
          <p class="m">
            It also holds a part that was removed, or a part of another model. That stays, unless
            you make it 0.
          </p>
        }

        @if (unrecognisedText) {
          <p class="m">{{ unrecognisedText }}</p>
        }

        @for (row of surface.data.rows; track keyOf(row)) {
          <app-stepper-field
            [appSubmitField]="keyOf(row)"
            submitTarget="input"
            [label]="row.name"
            [least]="0"
            [most]="99"
            [value]="copies()[keyOf(row)]"
            (valueChange)="set(keyOf(row), $event)"
          />
        }
      </div>

      <app-submit-summary surfaceNote [feedback]="feedback" />

      <button surfaceOther appButton (click)="surface.requestClose()">Cancel</button>

      <button surfaceMain appButton kind="primary" class="min-h-11" (click)="feedback.submit()">
        Save
      </button>
    </app-surface-frame>
  `,
})
class PlateContentsDialog {
  protected readonly surface = injectSurface<ContentsData, PlateRow[]>();

  protected readonly keyOf = keyOf;

  protected readonly hasUnlisted = this.surface.data.rows.some((row) => row.partId === null);

  protected readonly copies = signal<Record<string, number | null>>(
    Object.fromEntries(this.surface.data.rows.map((row) => [keyOf(row), row.copies])),
  );

  protected readonly isChanged = computed(() =>
    this.surface.data.rows.some((row) => this.copies()[keyOf(row)] !== row.copies),
  );

  protected readonly unrecognisedText = unrecognisedText(this.surface.data.unrecognised);

  protected readonly feedback = new SubmitFeedback({
    validate: () => this.validate(),
    // Saving also confirms the contents of older prints that still have no piece counts.
    submit: () => {
      const contents = this.surface.data.rows.flatMap((row) => {
        const copies = this.copies()[keyOf(row)];
        return copies && copies > 0 ? [{ ...row, copies }] : [];
      });
      this.surface.close(contents);
    },
  });

  protected set(key: string, value: number | null): void {
    this.copies.update((copies) => ({ ...copies, [key]: value }));
  }

  private validate(): SubmitIssue[] {
    const rows = this.surface.data.rows;
    const issues = rows.flatMap((row) => {
      const field = keyOf(row);
      const copies = this.copies()[field];
      return copies === null || copies < 0 || copies > 99
        ? [{ field, message: `Enter 0 to 99 for ${row.name}.` }]
        : [];
    });

    if (!issues.length && !rows.some((row) => (this.copies()[keyOf(row)] ?? 0) > 0)) {
      return [
        {
          field: rows.length ? keyOf(rows[0]) : undefined,
          message: 'Enter at least one piece on this plate.',
        },
      ];
    }
    return issues;
  }
}

export function askPlateContents(
  surfaces: Surfaces,
  data: ContentsData,
  origin: HTMLElement,
): Promise<PlateRow[] | undefined> {
  return surfaces.open<PlateContentsDialog, ContentsData, PlateRow[]>(PlateContentsDialog, {
    kind: 'dialog',
    title: `What’s on ${data.plateName}`,
    origin,
    data,
  }).closed;
}
