import { Component, computed, effect, inject, untracked } from '@angular/core';
import { FormField, validate } from '@angular/forms/signals';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import { Clock } from '../../../core/format/clock';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback/note';
import {
  EditFormDirective,
  SubmitFieldDirective,
  SubmitSummary,
  createEditForm,
} from '../../../shared/ui/forms';
import { SpoolGramsField } from './spool-grams-field';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { dayMonth } from './dates';
import { emptyWeightNote } from './plan-words';
import { SpoolChanges } from './spool-changes';
import { isLess } from '../text/compare-grams';
import { exactGrams } from '../text/amount-text';

type Correction = components['schemas']['TareCorrectionView'];

export interface EmptyWeightData {
  spoolId: string;

  /** The button that opened it, which gets the focus back. */
  origin?: HTMLElement;
}

export interface EmptyWeightSaved {
  tareG: string;
}

interface TareValues {
  tare: string | null;
}

const MOST_WEIGHINGS = 5;

const LARGEST_EMPTY_WEIGHT = '2000';

/** "That's more than the 392 g you weighed on 13 Jan." (H18.14). Null: another refusal. */
function tooHeavyText(problem: ApiProblem | null, nowMs: number): string | null {
  if (problem?.code !== 'below_empty_weight') {
    return null;
  }

  const { gross_g: gross, measured_at: measuredAt } = problem.context as Record<string, string>;

  return `That’s more than the ${exactGrams(gross)} you weighed on ${dayMonth(measuredAt, nowMs)}.`;
}

/** The weight of the empty spool (H18.8, H18.19, H31.10). It saves at once. */
@Component({
  selector: 'app-empty-weight-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    SpoolGramsField,
    Note,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame [heading]="heading()" [unsaved]="unsaved()">
      <form class="col g12" #editor="appEditForm" [appEditForm]="form">
        <app-spool-grams-field
          appSubmitField="tare"
          label="Empty spool"
          [formField]="form.fields.tare"
          [hint]="hint()"
          [mistake]="refusedPreview()"
        />

        @if (isGuess()) {
          <p class="s m">Once confirmed, the weighings of {{ label() }} count as measured.</p>
        }

        @if (preview.data(); as change) {
          @if (change.readings.length) {
            <div>
              <p class="b">{{ changesTitle(change.readings.length) }}</p>

              <ul class="s">
                @for (reading of change.readings.slice(0, most); track reading.weigh_in_id) {
                  <li>{{ readingText(reading) }}</li>
                }
              </ul>

              @if (change.readings.length > most) {
                <p class="s m">and {{ change.readings.length - most }} more</p>
              }
            </div>
          }
        }

        @if (planNote(); as note) {
          <app-note [kind]="note.kind" [heading]="note.title" [body]="note.text" />
        }
      </form>

      <app-submit-summary surfaceNote [feedback]="editor.submission" />

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        {{ form.noAnswer() ? 'Close' : 'Cancel' }}
      </button>

      <button
        surfaceMain
        appButton
        kind="primary"
        busyText="Saving"
        [saving]="form.saving()"
        (click)="editor.save()"
      >
        {{ buttonText() }}
      </button>
    </app-surface-frame>
  `,
})
export class EmptyWeightDialog {
  private readonly api = inject(ApiClient);

  private readonly changes = inject(SpoolChanges);

  private readonly surfaces = inject(Surfaces);

  private readonly clock = inject(Clock);

  protected readonly surface = injectSurface<EmptyWeightData, EmptyWeightSaved>();

  private readonly spoolId = this.surface.data.spoolId;

  protected readonly most = MOST_WEIGHINGS;

  private readonly spool = createResource({
    params: () => this.spoolId,
    load: (id) => this.api.get('/api/v1/spools/{spool_id}', { path: { spool_id: id } }),
  });

  private readonly page = createResource({
    params: () => this.spoolId,
    load: (id) => this.api.get('/api/v1/filament/spools/{spool_id}', { path: { spool_id: id } }),
  });

  protected readonly label = computed(() => this.spool.data()?.label ?? 'this spool');

  protected readonly heading = computed(() => `Empty weight of ${this.label()}`);

  protected readonly isGuess = computed(() => this.spool.data()?.tare_is_guess ?? false);

  protected readonly form = createEditForm<TareValues, Correction>({
    id: `empty-weight-${this.surface.data.spoolId}`,
    record: { values: { tare: null }, version: null },
    fields: { tare: { label: 'Empty spool', noun: 'the empty weight' } },
    rules: (path) => {
      validate(path.tare, ({ value }) => {
        const tare = value();

        if (tare !== null && !isLess(LARGEST_EMPTY_WEIGHT, tare)) {
          return undefined;
        }

        return { kind: 'range', message: 'Enter 0 to 2,000 g.' };
      });
    },
    send: (request) =>
      this.api.put('/api/v1/spools/{spool_id}/tare', {
        path: { spool_id: this.spoolId },
        body: { tare_g: request.values.tare! },
        idempotencyKey: request.idempotencyKey,
      }),
    readStored: (result) => of(result as unknown as Correction),
    explain: (problem) => {
      const text = tooHeavyText(problem, this.clock.now());

      return text ? { tare: { message: text } } : null;
    },
    whenClosed: {
      name: () => `the empty weight of ${this.label()}`,
      about: 'Empty weight',
      reopen: () => void openEmptyWeightDialog(this.surfaces, { spoolId: this.spoolId }),
      saved: () => this.changes.changed(),
    },
    onSaved: (correction) => this.finish(correction),
  });

  private readonly wanted = computed(() => {
    const { tare } = this.form.values();
    const saved = this.spool.data()?.saved_tare_g ?? null;

    if (tare === null || !this.form.changed() || tare === saved) {
      return undefined;
    }

    return isLess(LARGEST_EMPTY_WEIGHT, tare) ? undefined : tare;
  });

  protected readonly preview = createResource({
    params: () => this.wanted(),
    load: (tare) =>
      this.api.post('/api/v1/spools/{spool_id}/tare/preview', {
        path: { spool_id: this.spoolId },
        body: { tare_g: tare },
      }),
  });

  protected readonly refusedPreview = computed(() =>
    tooHeavyText(this.preview.problem(), this.clock.now()),
  );

  protected readonly hint = computed(() => {
    const spool = this.spool.data();

    if (!spool) {
      return '';
    }

    if (spool.tare_is_guess) {
      const copied = spool.tare_copied_from ? `, copied from ${spool.tare_copied_from}` : '';

      return `A guess${copied}. Read it off the maker’s label, or weigh an empty spool of the same kind.`;
    }

    return spool.saved_tare_g === null
      ? 'Not entered before'
      : `Was ${exactGrams(spool.saved_tare_g)}`;
  });

  protected readonly planNote = computed(() => {
    const page = this.page.data();
    const change = this.preview.data();

    return page && change ? emptyWeightNote(page, change.after) : null;
  });

  protected readonly buttonText = computed(() => {
    const { tare } = this.form.values();
    const verb = this.isGuess() ? 'Confirm' : 'Change to';

    return tare === null ? verb : `${verb} ${exactGrams(tare)}`;
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'You haven’t saved this empty weight.' : null,
  );

  constructor() {
    effect(() => {
      const spool = this.spool.data();

      if (spool) {
        // An unchanged guess can still be confirmed.
        untracked(() =>
          this.form.load({
            values: { tare: spool.saved_tare_g },
            version: spool.tare_is_guess ? null : spool.version,
          }),
        );
      }
    });
  }

  protected changesTitle(count: number): string {
    return `This changes ${count} ${count === 1 ? 'weighing' : 'weighings'}`;
  }

  protected readingText(reading: Correction['readings'][number]): string {
    const day = dayMonth(reading.measured_at, this.clock.now());
    const before = exactGrams(reading.previous_net_g);

    return `${day}: ${before} becomes ${exactGrams(reading.net_g)}`;
  }

  private finish(correction: Correction): void {
    const wasConfirmed = this.isGuess() && correction.previous_tare_g === correction.tare_g;
    const count = correction.readings.length;
    let text = `${this.label()} saved`;

    if (wasConfirmed) {
      text = `Empty weight of ${this.label()} confirmed`;
    } else if (count > 0) {
      text = `Empty weight changed, ${count} ${count === 1 ? 'weighing' : 'weighings'} updated`;
    }

    this.changes.changed();
    this.surface.close({ tareG: correction.tare_g });
    this.changes.announce(text, correction.event_id);
  }
}

/** May lie on the weigh drawer, which keeps what was typed. `closed` is undefined without a save. */
export function openEmptyWeightDialog(
  surfaces: Surfaces,
  data: EmptyWeightData,
): SurfaceRef<EmptyWeightSaved> {
  return surfaces.open<EmptyWeightDialog, EmptyWeightData, EmptyWeightSaved>(EmptyWeightDialog, {
    kind: 'dialog',
    title: 'Empty weight',
    origin: data.origin,
    keepsBelow: true,
    data,
  });
}
