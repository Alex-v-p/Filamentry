/** "Set colour" and "Set material": the grams are shown, only the name is chosen (B26.11). */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { FieldTree, FormField, validate } from '@angular/forms/signals';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  ColourField,
  EditFormDirective,
  FilamentColour,
  SaveProblem,
  SubmitFieldDirective,
  SubmitSummary,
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

  /** The model, with the plate when it has several: "NAS enclosure, plate 01". */
  subject: string;

  fact: FilamentFact;

  reopen: () => void;
}

/** A swatch or own colour, or a material; null and '' are nothing chosen. */
type Choice = FilamentColour | string | null;

/** By filament number. Every filament that is asked about gets an entry, for its field. */
interface NameValues {
  chosen: Record<number, Choice>;
}

/** Trying again can't help with these: the file names the filament, or there is no estimate. */
const FINAL_REFUSALS = new Set(['named_by_file', 'no_estimate']);

@Component({
  selector: 'app-filament-name-dialog',
  imports: [
    Button,
    ColourField,
    EditFormDirective,
    FormField,
    SaveProblem,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <app-surface-frame>
      <form class="col g16" #editor="appEditForm" [appEditForm]="form">
        <p class="b [overflow-wrap:anywhere]">{{ data.subject }}</p>

        @if (plate.data(); as loaded) {
          <section class="col g16" appSubmitField="chosen">
            @for (filament of filaments(); track filament.channel) {
              <div class="col g8">
                <p class="s m">{{ about(filament) }}</p>

                @if (data.fact === 'colour') {
                  @if (colourField(filament.channel); as field) {
                    <app-colour-field [label]="words.field" [formField]="field" />
                  }
                } @else {
                  @if (materialField(filament.channel); as field) {
                    <app-text-field
                      [label]="words.field"
                      hint="Such as PLA or PETG"
                      [formField]="field"
                    />
                  }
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
          </section>
        } @else if (plate.problem(); as problem) {
          <p role="alert">{{ problem.detail }}</p>

          <button type="button" class="btn sm self-start" (click)="plate.reload()">
            Try again
          </button>
        } @else {
          <p class="m">Loading</p>
        }

        @if (isRefusedForGood()) {
          <app-save-problem [form]="form" [what]="words.what" />
        }
      </form>

      @if (!isRefusedForGood()) {
        <app-submit-summary surfaceNote [feedback]="editor.submission" />
      }

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        {{ canEdit() && !form.noAnswer() ? 'Cancel' : 'Close' }}
      </button>

      @if (canEdit() && !form.noAnswer()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          busyText="Saving"
          [saving]="form.saving()"
          (click)="editor.save()"
        >
          Save
        </button>
      }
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
    fields: {
      chosen: {
        label: this.words.field,
        noun: `the ${this.data.fact}`,
        // An empty field that was only added for its filament is no change.
        same: (first, second) =>
          JSON.stringify(this.namesIn(first)) === JSON.stringify(this.namesIn(second)),
      },
    },
    rules: (path) =>
      validate(path.chosen, ({ value }) =>
        this.namesIn(value()).length
          ? null
          : {
              kind: 'missing',
              message:
                this.data.fact === 'material'
                  ? 'Enter at least one material.'
                  : 'Choose at least one colour.',
            },
      ),
    send: (request) =>
      this.api.post('/api/v1/imports/plates/{plate_id}/filament-names', {
        path: { plate_id: this.data.plateId },
        body: { channels: this.namesIn(request.values.chosen) },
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

  protected readonly isRefusedForGood = computed(() =>
    FINAL_REFUSALS.has(this.form.problem()?.code ?? ''),
  );

  protected readonly canEdit = computed(
    () => this.filaments().length > 0 && !this.isRefusedForGood(),
  );

  constructor() {
    // A field needs its entry first. Again after the form starts over, which empties them.
    effect(() => {
      const { chosen } = this.form.values();

      const added = this.filaments().filter(({ channel }) => !(channel in chosen));

      if (added.length > 0) {
        const empty = this.data.fact === 'colour' ? null : '';

        untracked(() =>
          this.form.fields.chosen().value.update((current) => ({
            ...current,
            ...Object.fromEntries(added.map(({ channel }) => [channel, empty])),
          })),
        );
      }
    });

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

  protected colourField(channel: number): FieldTree<FilamentColour | null> | undefined {
    return this.form.fields.chosen[channel] as FieldTree<FilamentColour | null> | undefined;
  }

  protected materialField(channel: number): FieldTree<string> | undefined {
    return this.form.fields.chosen[channel] as FieldTree<string> | undefined;
  }

  /** What is sent: from the values alone, so that a second try never differs from the first. */
  private namesIn(chosen: NameValues['chosen']): FilamentName[] {
    return Object.entries(chosen).flatMap(
      ([channel, choice]) => this.nameIn(Number(channel), choice) ?? [],
    );
  }

  private nameIn(channel: number, choice: Choice): FilamentName | null {
    if (this.data.fact === 'colour') {
      return choice && typeof choice === 'object' ? colourName(channel, choice) : null;
    }

    const material = typeof choice === 'string' ? choice.trim() : '';

    return material ? { channel, material } : null;
  }

  private report(): void {
    this.changes.changed();
    this.toasts.success(this.words.saved);
  }
}
