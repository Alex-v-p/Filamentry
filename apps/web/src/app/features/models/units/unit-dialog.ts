/**
 * "Which unit is this file in?" (M30), and the owner's own size where there is no unit to ask (M31.6).
 * The unit changes what is shown and searched; it never changes a file or an estimate.
 */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { FormField, applyWhen, required, validate } from '@angular/forms/signals';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Button } from '../../../shared/ui/button/button';
import {
  ChangedElsewhereNote,
  CheckboxField,
  Choice,
  ConflictChoice,
  ConflictValues,
  CurrentRecord,
  EditFormDirective,
  RadioField,
  RecordGone,
  SubmitFieldDirective,
  SubmitSummary,
  TextField,
  createEditForm,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Done, ModelSaves } from '../data/model-saves';
import type { ModelStore } from '../data/model-store';
import type { ModelPageView } from '../data/model-types';
import { sidesOf } from '../data/model-words';
import { revisionIn } from '../data/revision-in';
import { SIDES, SIDE_NAMES, measuredBody, sideRule } from './measured';
import {
  NO_UNIT_VALUES,
  UNIT_FIELDS,
  UNIT_GROUPS,
  UnitChoice,
  UnitValues,
  questionAbout,
  sizeFor,
  sizeInUnit,
  storedUnit,
} from './unit-values';

const NO_SIDES = { x: null, y: null, z: null };

/** The part of `ModelStore` that the dialog needs; Compare gives that of another model. */
export type UnitPage = Pick<ModelStore, 'modelId' | 'data' | 'reload'>;

interface Data {
  store: UnitPage;

  /** `null`: the model has no revision, so the size belongs to the model. */
  revisionId: string | null;
}

@Component({
  selector: 'app-unit-dialog',
  imports: [
    Button,
    ChangedElsewhereNote,
    CheckboxField,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    RadioField,
    RecordGone,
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
        @if (question() !== 'own_size') {
          <app-radio-field
            appSubmitField="choice"
            label="Unit"
            [choices]="choices()"
            [formField]="form.fields.choice"
          />
        }

        @if (form.values().choice === 'measured') {
          @for (side of sides; track side.key) {
            <app-text-field
              [appSubmitField]="side.key"
              inputmode="decimal"
              [label]="side.label"
              [formField]="form.fields[side.key]"
            />
          }
        }

        @if (alsoLabel(); as label) {
          <app-checkbox-field [label]="label" [formField]="form.fields.also" />
        }

        @if (form.question()) {
          <app-conflict-values [form]="form" />
        } @else {
          <app-changed-elsewhere-note class="empty:hidden" [form]="form" />
        }

        @if (form.gone()) {
          <app-record-gone
            title="This was deleted on another device"
            [typedText]="form.typedText()"
            (closed)="surface.close()"
          />
        }
      </form>

      @if (form.question()) {
        <app-conflict-choice surfaceMain [form]="form" [what]="what()" />
      }

      @if (!form.question() && !form.gone()) {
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
          busyText="Saving"
          [saving]="form.saving()"
          (click)="editor.save()"
        >
          {{ question() === 'unit' ? 'Save unit' : 'Save size' }}
        </button>
      }
    </app-surface-frame>
  `,
})
class UnitDialog {
  protected readonly surface = injectSurface<Data>();

  private readonly store = this.surface.data.store;

  private readonly revisionId = this.surface.data.revisionId;

  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly surfaces = inject(Surfaces);

  protected readonly sides = SIDES.map((key) => ({ key, label: `${SIDE_NAMES[key]} in mm` }));

  private readonly size = computed(() => {
    const page = this.store.data();

    return page ? sizeFor(page, this.revisionId) : null;
  });

  protected readonly question = computed(() =>
    questionAbout(this.size(), this.revisionId !== null),
  );

  protected readonly what = computed(() => (this.question() === 'unit' ? 'The unit' : 'The size'));

  protected readonly choices = computed<Choice<UnitChoice>[]>(() => {
    const size = this.size();
    const numbers = size?.file_numbers ? sidesOf(size.file_numbers) : null;
    const rest: Choice<UnitChoice>[] = [
      { value: 'measured', text: 'I measured it myself' },
      { value: 'unknown', text: 'I don’t know' },
    ];

    if (this.question() !== 'unit') {
      return rest;
    }

    const named = (value: 'mm' | 'cm' | 'inch', name: string): Choice<UnitChoice> => {
      const result = sizeInUnit(numbers, value);
      const words = [result?.size, result?.comparison].filter(Boolean).join('. ');

      return { value, text: words ? `${name}: ${words}` : name };
    };

    return [
      named('mm', 'Millimetres'),
      named('cm', 'Centimetres'),
      named('inch', 'Inches'),
      ...rest,
    ];
  });

  /** "Also for revision a"; the line isn't there for a measured or unknown one. */
  protected readonly alsoLabel = computed(() => {
    const { choice, others } = this.form.values();
    const isUnit = choice !== null && choice !== 'measured' && choice !== 'unknown';

    return isUnit && others.length > 0
      ? `Also for revision ${others.map((one) => one.label).join(' and ')}`
      : null;
  });

  protected readonly form = createEditForm<UnitValues, Done>({
    id: `unit-${this.surface.data.revisionId ?? this.surface.data.store.modelId()}`,
    item: { noun: 'model', id: this.surface.data.store.modelId()! },
    record: { values: NO_UNIT_VALUES, version: 0 },
    fields: UNIT_FIELDS,
    groups: UNIT_GROUPS,
    rules: (path) => {
      required(path.choice, { message: 'Choose a unit, or enter what you measured.' });
      validate(path.x, ({ value, valueOf }) => {
        if (valueOf(path.choice) !== 'measured' || this.question() !== 'unit') {
          return null;
        }

        const values = { x: value(), y: valueOf(path.y), z: valueOf(path.z) };
        return measuredBody(values)
          ? null
          : {
              kind: 'required',
              message: 'Enter at least one side you measured.',
            };
      });
      // The sides are only on screen, and only sent, with that answer.
      applyWhen(
        path,
        ({ value }) => value().choice === 'measured',
        (measured) => {
          sideRule(measured.x, 'x');
          sideRule(measured.y, 'y');
          sideRule(measured.z, 'z');
        },
      );
    },
    send: (request) => this.send(request.values, request.version!, request.idempotencyKey),
    readStored: (result) => of(result as unknown as Done),
    readCurrent: () =>
      this.api
        .get('/api/v1/catalogue/models/{model_id}/page', {
          path: { model_id: this.store.modelId()! },
        })
        .pipe(map((page) => this.recordOf(page))),
    whenClosed: {
      name: () => (this.question() === 'unit' ? 'the unit' : 'the size'),
      about: 'Size',
      reopen: () =>
        openUnitDialog(this.surfaces, this.surface.data, document.activeElement as HTMLElement),
      saved: (done) => this.finish(done),
    },
    onSaved: (done) => {
      this.surface.close();
      this.finish(done);
    },
    onKeptOther: () => {
      this.surface.close();
      this.saves.keptOther(() => this.store.reload());
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? `${this.what()} isn’t saved.` : null,
  );

  constructor() {
    effect(() => {
      const page = this.store.data();

      const isThere =
        this.revisionId === null || page?.revisions.some((one) => one.id === this.revisionId);

      if (page && isThere) {
        // Changed fields stay as they are.
        untracked(() => this.form.refresh(this.recordOf(page)));
      }
    });
  }

  private recordOf(page: ModelPageView): CurrentRecord<UnitValues> {
    const revision = this.revisionId === null ? null : revisionIn(page, this.revisionId);

    return {
      values: storedUnit(page, this.revisionId),
      version: revision?.version ?? page.model.version,
      changedAt: null,
    };
  }

  private send(values: UnitValues, version: number, idempotencyKey: string) {
    const unit = values.choice === 'measured' ? null : values.choice;
    const measured = unit === null ? measuredBody(values) : null;

    if (!this.revisionId) {
      return this.api.put('/api/v1/library/models/{model_id}/size', {
        path: { model_id: this.store.modelId()! },
        body: { version, measured_mm: measured },
        idempotencyKey,
      });
    }

    const isKnownUnit = unit !== null && unit !== 'unknown';
    const also = isKnownUnit && values.also ? values.others.map((one) => one.id) : [];

    return this.api.put('/api/v1/library/revisions/{revision_id}/unit', {
      path: { revision_id: this.revisionId },
      body: {
        version,
        choice: unit,
        // Three empty sides take the owner's own size away.
        measured_mm: unit === null ? (measured ?? NO_SIDES) : null,
        also_revision_ids: also,
      },
      idempotencyKey,
    });
  }

  private finish(done: Done): void {
    this.saves.saved(done, `${this.question() === 'unit' ? 'Unit' : 'Size'} saved`, () =>
      this.store.reload(),
    );
  }
}

export function openUnitDialog(surfaces: Surfaces, data: Data, origin: HTMLElement): void {
  const page = data.store.data();
  const size = page ? sizeFor(page, data.revisionId) : null;
  const isUnit = questionAbout(size, data.revisionId !== null) === 'unit';

  surfaces.open<UnitDialog, Data>(UnitDialog, {
    kind: 'dialog',
    title: isUnit ? 'Which unit is this file in?' : 'Size',
    data,
    origin,
  });
}
