/**
 * "Which unit is this file in?" (M30), and the size of a model that has no file yet (M31.6).
 * The unit changes what is shown and searched; it never changes a file or an estimate.
 */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { FormField, required } from '@angular/forms/signals';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Button } from '../../../shared/ui/button/button';
import {
  CheckboxField,
  Choice,
  ConflictChoice,
  ConflictValues,
  EditFormDirective,
  RadioField,
  SaveProblem,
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
import { sidesOf } from '../data/model-words';
import { SIDES, SIDE_NAMES, measuredBody, sideRule } from './measured';
import { UnitChoice, sizeInUnit } from './unit-values';

interface Data {
  store: ModelStore;

  /** `null`: the model has no revision, so the size belongs to the model. */
  revisionId: string | null;
}

interface Values {
  choice: UnitChoice | null;

  x: string;

  y: string;

  z: string;

  also: boolean;
}

const NOTHING: Values = { choice: null, x: '', y: '', z: '', also: true };

@Component({
  selector: 'app-unit-dialog',
  imports: [
    Button,
    CheckboxField,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    RadioField,
    SaveProblem,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g16" #editor="appEditForm" [appEditForm]="form">
        <app-radio-field label="Unit" [choices]="choices()" [formField]="form.fields.choice" />

        @if (form.values().choice === 'measured') {
          @for (side of sides; track side.key) {
            <app-text-field
              inputmode="decimal"
              [label]="side.label"
              [formField]="form.fields[side.key]"
            />
          }
        }

        @if (others().length) {
          <app-checkbox-field [label]="alsoLabel()" [formField]="form.fields.also" />
        }

        @if (form.question()) {
          <app-conflict-values [form]="form" />
        } @else {
          <app-save-problem [form]="form" what="The unit" />
        }
      </form>

      @if (form.question()) {
        <app-conflict-choice surfaceMain [form]="form" what="The unit" />
      }

      @if (!form.question()) {
        <button surfaceOther appButton (click)="surface.requestClose()">
          {{ form.noAnswer() ? 'Close' : 'Cancel' }}
        </button>
      }

      @if (!form.question()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          busyText="Saving"
          [saving]="form.saving()"
          [unavailable]="!canSave()"
          (click)="editor.save()"
        >
          Save unit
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

  private readonly revision = computed(() =>
    this.store.data()?.revisions.find((one) => one.id === this.revisionId),
  );

  private readonly size = computed(() =>
    this.revisionId ? this.revision()?.size : this.store.data()?.size,
  );

  /** A file that states its unit, and a model without a file, can only be measured. */
  protected readonly choices = computed<Choice<UnitChoice>[]>(() => {
    const size = this.size();
    const numbers = size?.file_numbers ? sidesOf(size.file_numbers) : null;
    const rest: Choice<UnitChoice>[] = [
      { value: 'measured', text: 'I measured it myself' },
      { value: 'unknown', text: 'I don’t know' },
    ];

    if (!this.revisionId || size?.file_has_unit) {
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

  /** The other revisions that have no unit; the line isn't there for a measured or unknown one. */
  protected readonly others = computed(() => {
    const choice = this.form.values().choice;

    if (!this.revisionId || choice === 'unknown' || choice === null || choice === 'measured') {
      return [];
    }

    return (this.store.data()?.revisions ?? []).filter(
      (one) => one.id !== this.revisionId && one.size.origin === 'assumed_mm',
    );
  });

  protected readonly alsoLabel = computed(() => {
    const names = this.others().map((one) => one.label);

    return `Also for revision ${names.join(' and ')}`;
  });

  protected readonly form = createEditForm<Values, Done>({
    id: `unit-${this.surface.data.revisionId ?? this.surface.data.store.modelId()}`,
    item: { noun: 'model', id: this.surface.data.store.modelId()! },
    record: { values: NOTHING, version: 0 },
    fields: {
      choice: { label: 'Unit', noun: 'the unit' },
      x: { label: 'Width', noun: 'the width' },
      y: { label: 'Depth', noun: 'the depth' },
      z: { label: 'Height', noun: 'the height' },
      also: { label: 'Other revisions', noun: 'the other revisions' },
    },
    rules: (path) => {
      required(path.choice, { message: 'Choose a unit, or enter what you measured.' });
      sideRule(path.x, 'x');
      sideRule(path.y, 'y');
      sideRule(path.z, 'z');
    },
    send: (request) => this.send(request.values, request.version!, request.idempotencyKey),
    readStored: (result) => of(result as unknown as Done),
    readCurrent: () =>
      this.api
        .get('/api/v1/catalogue/models/{model_id}/page', {
          path: { model_id: this.store.modelId()! },
        })
        .pipe(
          map((page) => {
            const revision = page.revisions.find((one) => one.id === this.revisionId);

            return {
              values: NOTHING,
              version: revision?.version ?? page.model.version,
              changedAt: null,
            };
          }),
        ),
    whenClosed: {
      name: () => 'the unit',
      about: 'Unit',
      reopen: () =>
        openUnitDialog(this.surfaces, this.surface.data, document.activeElement as HTMLElement),
      saved: (done) => this.finish(done),
    },
    onSaved: (done) => {
      this.surface.close();
      this.finish(done);
    },
  });

  protected readonly canSave = computed(() => {
    const values = this.form.values();

    if (values.choice === 'measured') {
      return measuredBody(values) !== null;
    }

    return values.choice !== null;
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'The unit isn’t saved.' : null,
  );

  constructor() {
    effect(() => {
      const version = this.revisionId ? this.revision()?.version : this.store.data()?.model.version;

      if (version !== undefined) {
        untracked(() => this.form.load({ values: NOTHING, version }));
      }
    });
  }

  private send(values: Values, version: number, idempotencyKey: string) {
    const measured = values.choice === 'measured' ? measuredBody(values) : null;

    if (!this.revisionId) {
      return this.api.put('/api/v1/library/models/{model_id}/size', {
        path: { model_id: this.store.modelId()! },
        body: { version, measured_mm: measured },
        idempotencyKey,
      });
    }

    const also = values.also ? this.others().map((one) => one.id) : [];

    return this.api.put('/api/v1/library/revisions/{revision_id}/unit', {
      path: { revision_id: this.revisionId },
      body: {
        version,
        choice: values.choice === 'measured' ? null : values.choice,
        measured_mm: measured,
        also_revision_ids: also,
      },
      idempotencyKey,
    });
  }

  private finish(done: Done): void {
    this.saves.saved(done, 'Unit saved', () => this.store.reload());
  }
}

export function openUnitDialog(surfaces: Surfaces, data: Data, origin: HTMLElement): void {
  surfaces.open<UnitDialog, Data>(UnitDialog, {
    kind: 'dialog',
    title: data.revisionId ? 'Which unit is this file in?' : 'Size',
    data,
    origin,
  });
}
