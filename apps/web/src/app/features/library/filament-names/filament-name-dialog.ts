/** "Set colour" and "Set material": the grams are shown, only the name is chosen (B26.11). */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { ColourField, FilamentColour, TextField } from '../../../shared/ui/forms';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import {
  FACT_WORDS,
  FilamentFact,
  FilamentName,
  UnnamedFilament,
  colourName,
  unnamedFilaments,
} from './filament-name-words';

export interface FilamentNameData {
  plateId: string;

  fact: FilamentFact;

  save: (names: FilamentName[]) => void;
}

@Component({
  selector: 'app-filament-name-dialog',
  imports: [ColourField, SurfaceFrame, SurfaceMain, SurfaceOther, TextField],
  template: `
    <app-surface-frame>
      @if (plate.data()) {
        <div class="col g16">
          @for (filament of filaments(); track filament.channel) {
            <div class="col g8">
              <p class="s m">{{ about(filament) }}</p>

              @if (data.fact === 'colour') {
                <app-colour-field
                  [label]="words.field"
                  [mistake]="isMissing(filament) ? 'Choose a colour.' : null"
                  [value]="colours()[filament.channel] ?? null"
                  (valueChange)="setColour(filament.channel, $event)"
                />
              } @else {
                <app-text-field
                  [label]="words.field"
                  hint="Such as PLA or PETG"
                  [mistake]="isMissing(filament) ? 'Enter the material.' : null"
                  [value]="materials()[filament.channel] ?? ''"
                  (valueChange)="setMaterial(filament.channel, $event)"
                />
              }
            </div>
          } @empty {
            <p>The file names this already.</p>
          }
        </div>
      } @else if (plate.problem(); as problem) {
        <p role="alert">{{ problem.detail }}</p>
      } @else {
        <p class="m">Loading</p>
      }

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        Cancel
      </button>

      <button
        surfaceMain
        type="button"
        class="btn pri"
        [disabled]="filaments().length === 0"
        (click)="save()"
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

  private readonly api = inject(ApiClient);

  protected readonly plate = createResource({
    params: () => this.data.plateId,
    load: (plateId) =>
      this.api.get('/api/v1/imports/plates/{plate_id}', { path: { plate_id: plateId } }),
  });

  protected readonly filaments = computed(() => {
    const plate = this.plate.data();

    return plate ? unnamedFilaments(plate, this.data.fact) : [];
  });

  protected readonly colours = signal<Record<number, FilamentColour | null>>({});

  protected readonly materials = signal<Record<number, string>>({});

  /** Set by the first "Save": from then on an empty field says so. */
  private readonly hasTried = signal(false);

  protected about({ channel, grams }: UnnamedFilament): string {
    const amount = formatGramsAmount(grams, 'exact') ?? 'Grams unknown';

    return this.filaments().length > 1 ? `Filament ${channel}, ${amount}` : amount;
  }

  protected setColour(channel: number, colour: FilamentColour | null): void {
    this.colours.update((colours) => ({ ...colours, [channel]: colour }));
  }

  protected setMaterial(channel: number, material: string): void {
    this.materials.update((materials) => ({ ...materials, [channel]: material }));
  }

  protected isMissing(filament: UnnamedFilament): boolean {
    return this.hasTried() && this.nameOf(filament) === null;
  }

  protected save(): void {
    this.hasTried.set(true);

    const names = this.filaments().map((filament) => this.nameOf(filament));

    if (names.every((name) => name !== null)) {
      this.surface.close();
      this.data.save(names);
    }
  }

  private nameOf({ channel }: UnnamedFilament): FilamentName | null {
    if (this.data.fact === 'colour') {
      const colour = this.colours()[channel];

      return colour ? colourName(channel, colour) : null;
    }

    const material = this.materials()[channel]?.trim();

    return material ? { channel, material } : null;
  }
}
