/** The forms and choices for parts and plate contents. */
import { Component, computed, inject, signal } from '@angular/core';
import { FormField, required } from '@angular/forms/signals';
import { Observable, firstValueFrom, of } from 'rxjs';

import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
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

export type ContentsSaid = components['schemas']['ContentsSaidOut'];

export interface PlateContentsRecord {
  rows: PlateRow[];
  unrecognised: number;
  version: number;
}

interface ContentsData {
  plateName: string;
  record: PlateContentsRecord;
  send: (
    rows: PlateRow[],
    version: number,
    key: string,
    dismissUnassigned?: boolean,
  ) => Observable<ContentsSaid>;
  readLatest: () => Observable<PlateContentsRecord>;
  saved: (result: ContentsSaid | null) => void;
}

const keyOf = (row: PlateRow): string => (row.partId ?? row.revisionId)!;

/** Saving names everything on the plate, so the owner has to know about the unnamed pieces. */
function unrecognisedText(count: number): string {
  if (count === 0) {
    return '';
  }

  const pieces =
    count === 1 ? '1 piece on this plate isn’t' : `${count} pieces on this plate aren’t`;

  return `${pieces} recognised. Include it in the counts or leave the counts unchanged for later.`;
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
      <div
        class="col g16"
        [appSubmitFeedback]="feedback"
        [attr.inert]="feedback.busy() || feedback.waiting() ? '' : null"
      >
        <p class="m">How many of each part are on this plate? 0 means it isn’t on it.</p>

        @if (hasUnlisted()) {
          <p class="m">
            It also holds a part that was removed, or a part of another model. That stays, unless
            you make it 0.
          </p>
        }

        @if (unrecognisedText(); as text) {
          <p class="m">{{ text }}</p>
          <label class="row g8 min-h-11">
            <input
              type="checkbox"
              [checked]="dismissUnassigned()"
              (change)="dismissUnassigned.set($any($event.target).checked)"
            />
            Ignore unrecognised pieces on this plate
          </label>
        }

        @for (line of removedEdits(); track $index) {
          <p class="s m">{{ line }}</p>
        }

        @for (row of record().rows; track keyOf(row)) {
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

      <button
        surfaceMain
        appButton
        kind="primary"
        class="min-h-11"
        [saving]="feedback.busy()"
        (click)="feedback.submit()"
      >
        Save
      </button>
    </app-surface-frame>
  `,
})
class PlateContentsDialog {
  protected readonly surface = injectSurface<ContentsData>();

  private readonly pending = inject(PendingSaves);

  private readonly current = signal<TrackedSave<ContentsSaid> | null>(null);

  protected readonly record = signal(this.surface.data.record);

  protected readonly keyOf = keyOf;

  protected readonly hasUnlisted = computed(() =>
    this.record().rows.some((row) => row.partId === null),
  );

  protected readonly copies = signal<Record<string, number | null>>(
    Object.fromEntries(this.record().rows.map((row) => [keyOf(row), row.copies])),
  );

  protected readonly removedEdits = signal<string[]>([]);
  protected readonly dismissUnassigned = signal(false);

  private needsRefresh = false;

  protected readonly isChanged = computed(
    () =>
      this.dismissUnassigned() ||
      this.record().rows.some((row) => this.copies()[keyOf(row)] !== row.copies),
  );

  protected readonly unrecognisedText = computed(() =>
    unrecognisedText(this.record().unrecognised),
  );

  protected readonly feedback = new SubmitFeedback({
    validate: () => this.validate(),
    noAnswer: () => this.current()?.isWaiting() ?? false,
    checkAgain: async () => {
      const current = this.current();
      if (current) {
        await this.pending.lookUp(current);
      }
    },
    submit: () => this.save(),
  });

  constructor() {
    this.surface.followSaving(this.feedback.busy);
  }

  private async save(): Promise<void> {
    if (this.needsRefresh) {
      await this.refresh();
      return;
    }

    const { rows, version } = this.record();
    const contents = rows.flatMap((row) => {
      const copies = this.copies()[keyOf(row)];
      return copies && copies > 0 ? [{ ...row, copies }] : [];
    });
    const save = this.pending.startQuick(
      { contents, version, dismiss: this.dismissUnassigned() },
      (body, key) =>
        body.dismiss
          ? this.surface.data.send(body.contents, body.version, key, true)
          : this.surface.data.send(body.contents, body.version, key),
      (stored) => of(stored as unknown as ContentsSaid),
    );
    this.current.set(save);
    const end = await save.send();
    if (end) {
      await this.finish(end);
    } else {
      void save.ended.then(async (result) => {
        await this.finish(result);
        if (this.surface.isOpen() && !this.feedback.busy()) {
          this.feedback.present(false);
        }
      });
    }
  }

  private async finish(end: SaveEnd<ContentsSaid>): Promise<void> {
    this.current.set(null);
    if (end.kind === 'done') {
      this.surface.close();
      await this.surface.closed;
      this.surface.data.saved(end.saved);
      return;
    }
    if (end.kind === 'removed') {
      this.surface.close();
      return;
    }
    if (this.surface.isOpen() && ['changed_elsewhere', 'line_gone'].includes(end.problem.code)) {
      this.needsRefresh = true;
      await this.refresh();
    } else {
      this.feedback.refuse(end.problem);
    }
  }

  private async refresh(): Promise<void> {
    try {
      const latest = await firstValueFrom(withAnswerLimit(this.surface.data.readLatest()));
      const typed = this.copies();
      const changed = this.record().rows.filter((row) => typed[keyOf(row)] !== row.copies);
      const edited = new Set(changed.map(keyOf));
      const available = new Set(latest.rows.map(keyOf));

      this.copies.set(
        Object.fromEntries(
          latest.rows.map((row) => {
            const key = keyOf(row);
            return [key, edited.has(key) ? typed[key] : row.copies];
          }),
        ),
      );
      this.removedEdits.update((previous) => [
        ...previous,
        ...changed
          .filter((row) => !available.has(keyOf(row)))
          .map((row) => `${row.name} was removed. You entered ${typed[keyOf(row)] ?? 'no count'}.`),
      ]);
      this.dismissUnassigned.set(false);
      this.record.set(latest);
      this.needsRefresh = false;
      this.feedback.refuse(
        new ApiProblem({
          kind: 'problem',
          status: 409,
          code: 'changed_elsewhere',
          detail: 'The plate changed. Review the counts, then save again.',
        }),
      );
    } catch (error) {
      this.feedback.refuse(ApiProblem.from(error));
    }
  }

  protected set(key: string, value: number | null): void {
    this.copies.update((copies) => ({ ...copies, [key]: value }));
  }

  private validate(): SubmitIssue[] {
    const rows = this.record().rows;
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
): void {
  surfaces.open<PlateContentsDialog, ContentsData>(PlateContentsDialog, {
    kind: 'dialog',
    title: `What’s on ${data.plateName}`,
    origin,
    data,
  });
}
