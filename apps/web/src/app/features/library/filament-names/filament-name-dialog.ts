/** "Set colour" and "Set material": the grams are shown, only the name is chosen (B26.11). */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { validate } from '@angular/forms/signals';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  ColourField,
  EditFormDirective,
  FilamentColour,
  SaveProblem,
  TextField,
  createEditForm,
} from '../../../shared/ui/forms';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { LibraryChanges } from '../tags/library-changes';
import {
  FACT_WORDS,
  FilamentFact,
  FilamentName,
  UnnamedFilament,
  colourName,
  hasNoEstimate,
  unnamedFilaments,
} from './filament-name-words';

export interface FilamentNameData {
  plateId: string;

  fact: FilamentFact;

  reopen: () => void;
}

/** What was chosen, by filament number; one without a choice has no entry. */
interface NameValues {
  chosen: Record<number, FilamentColour | string>;
}

/** Trying again can't help with these: the file names the filament, or there is no estimate. */
const FINAL_REFUSALS = new Set(['named_by_file', 'no_estimate']);

@Component({
  selector: 'app-filament-name-dialog',
  imports: [
    Button,
    ColourField,
    EditFormDirective,
    SaveProblem,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <app-surface-frame>
      <form
        class="col g16"
        #editor="appEditForm"
        [appEditForm]="form"
        [saveUnavailable]="!canSave()"
      >
        @if (plate.data(); as loaded) {
          @for (filament of filaments(); track filament.channel) {
            <div class="col g8">
              <p class="s m">{{ about(filament) }}</p>

              @if (data.fact === 'colour') {
                <app-colour-field
                  [label]="words.field"
                  [mistake]="isMissing(filament) ? 'Choose a colour.' : null"
                  [value]="colourOf(filament.channel)"
                  (valueChange)="choose(filament.channel, $event)"
                />
              } @else {
                <app-text-field
                  [label]="words.field"
                  hint="Such as PLA or PETG"
                  [mistake]="isMissing(filament) ? 'Enter the material.' : null"
                  [value]="materialOf(filament.channel)"
                  (valueChange)="choose(filament.channel, $event)"
                />
              }
            </div>
          } @empty {
            <p>
              {{
                isWithoutEstimate(loaded)
                  ? 'This plate has no estimate yet.'
                  : 'The file names this already.'
              }}
            </p>
          }
        } @else if (plate.problem(); as problem) {
          <p role="alert">{{ problem.detail }}</p>

          <button type="button" class="btn sm self-start" (click)="plate.reload()">
            Try again
          </button>
        } @else {
          <p class="m">Loading</p>
        }

        <app-save-problem [form]="form" [what]="words.what" />
      </form>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        {{ form.noAnswer() ? 'Close' : 'Cancel' }}
      </button>

      <button
        surfaceMain
        appButton
        kind="primary"
        busyText="Saving"
        [saving]="form.saving()"
        [disabled]="!canSave() && !form.noAnswer()"
        (click)="editor.save()"
      >
        Save
      </button>
    </app-surface-frame>
  `,
})
export class FilamentNameDialog {
  protected readonly surface = injectSurface<FilamentNameData>();

  protected readonly data = this.surface.data;

  protected readonly words = FACT_WORDS[this.data.fact];

  protected readonly isWithoutEstimate = hasNoEstimate;

  private readonly api = inject(ApiClient);

  private readonly changes = inject(LibraryChanges);

  private readonly toasts = inject(Toasts);

  protected readonly plate = createResource({
    params: () => this.data.plateId,
    load: (plateId) =>
      this.api.get('/api/v1/imports/plates/{plate_id}', { path: { plate_id: plateId } }),
  });

  protected readonly filaments = computed(() => {
    const plate = this.plate.data();

    return plate ? unnamedFilaments(plate, this.data.fact) : [];
  });

  protected readonly form = createEditForm<NameValues, unknown>({
    id: `library-filament-${this.data.fact}-${this.data.plateId}`,
    record: { values: { chosen: {} }, version: null },
    fields: { chosen: { label: this.words.field, noun: `the ${this.data.fact}` } },
    rules: (path) => {
      validate(path.chosen, () =>
        this.filaments().some((filament) => !this.nameOf(filament))
          ? { kind: 'missing', message: `Name the ${this.data.fact} of every filament.` }
          : undefined,
      );
    },
    send: (request) =>
      this.api.post('/api/v1/imports/plates/{plate_id}/filament-names', {
        path: { plate_id: this.data.plateId },
        body: { channels: this.namesOf(request.values) },
        idempotencyKey: request.idempotencyKey,
      }),
    readStored: (result) => of(result),
    whenClosed: {
      name: () => `the ${this.data.fact}`,
      about: this.words.title,
      reopen: this.data.reopen,
      saved: () => this.report(),
    },
    onSaved: () => {
      this.surface.close();
      this.report();
    },
  });

  private readonly isRefusedForGood = computed(() =>
    FINAL_REFUSALS.has(this.form.problem()?.code ?? ''),
  );

  protected readonly canSave = computed(
    () => this.filaments().length > 0 && !this.isRefusedForGood(),
  );

  constructor() {
    // The file got a name or lost its estimate meanwhile: the list behind is read again.
    effect(() => {
      if (this.isRefusedForGood()) {
        untracked(() => this.changes.changed());
      }
    });
  }

  protected about({ channel, grams }: UnnamedFilament): string {
    const amount = formatGramsAmount(grams, 'exact') ?? 'Grams unknown';

    return this.filaments().length > 1 ? `Filament ${channel}, ${amount}` : amount;
  }

  protected colourOf(channel: number): FilamentColour | null {
    const chosen = this.form.values().chosen[channel];

    return typeof chosen === 'object' ? chosen : null;
  }

  protected materialOf(channel: number): string {
    const chosen = this.form.values().chosen[channel];

    return typeof chosen === 'string' ? chosen : '';
  }

  protected choose(channel: number, value: FilamentColour | string | null): void {
    this.form.fields.chosen().value.update((chosen) => {
      const next = { ...chosen };

      // Emptying a field again is no change, so closing then asks nothing.
      if (value) {
        next[channel] = value;
      } else {
        delete next[channel];
      }

      return next;
    });
  }

  /** From the first "Save" on, an empty field says so. */
  protected isMissing(filament: UnnamedFilament): boolean {
    return this.form.attempts() > 0 && this.nameOf(filament) === null;
  }

  private nameOf(filament: UnnamedFilament): FilamentName | null {
    return this.nameIn(this.form.values(), filament);
  }

  private namesOf(values: NameValues): FilamentName[] {
    return this.filaments().flatMap((filament) => this.nameIn(values, filament) ?? []);
  }

  private nameIn({ chosen }: NameValues, { channel }: UnnamedFilament): FilamentName | null {
    const value = chosen[channel];

    if (this.data.fact === 'colour') {
      return value && typeof value === 'object' ? colourName(channel, value) : null;
    }

    const material = typeof value === 'string' ? value.trim() : '';

    return material ? { channel, material } : null;
  }

  private report(): void {
    this.changes.changed();
    this.toasts.success(this.words.saved);
  }
}
