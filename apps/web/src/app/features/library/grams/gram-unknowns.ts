/**
 * The models that could match but aren't counted: "No estimate yet" and "Material unknown", with
 * "How grams are counted" beside them.
 */
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, input } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { Status } from '../../../shared/ui/feedback';
import { FilamentNaming } from '../filament-names/filament-naming';
import { andList } from '../filters/filter-words';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { ModelRow } from '../list/model-row';
import { GramRow, gramsWords, rowName } from './gram-text';
import type { GramsAnswer } from './gram-results';
import { countingRules } from './counting-rules';

@Component({
  selector: 'app-gram-unknowns',
  imports: [ModelRow, NgTemplateOutlet, Status],
  templateUrl: './gram-unknowns.html',
  host: { class: 'block' },
})
export class GramUnknowns {
  readonly answer = input.required<GramsAnswer>();

  protected readonly viewport = inject(Viewport);

  protected readonly store = inject(LibraryStore);

  private readonly address = inject(LibraryAddress);

  private readonly naming = inject(FilamentNaming);

  protected readonly limit = computed(() => `${this.address.filters().maxg} g`);

  protected readonly rules = computed(() => countingRules(this.address.filters()));

  protected readonly listedIds = computed(() => {
    const { matches, no_estimate, material_unknown } = this.answer();

    return [...matches, ...no_estimate, ...material_unknown].map((row) => row.model.id);
  });

  protected setMaterial(row: GramRow, event: Event): void {
    const origin = event.currentTarget as HTMLElement;

    this.naming.open(row.plate!.plate_id, 'material', rowName(row), origin);
  }

  protected filament(row: GramRow): string {
    return [row.colour_name, row.material].filter(Boolean).join(' ');
  }

  /** "12.50 g of black, but the file doesn't say it's PETG." */
  protected unsaidMaterial(row: GramRow): string {
    const colour = row.colour_name ? ` of ${row.colour_name.toLowerCase()}` : '';
    const materials = this.address.filters().material.filter((one) => one !== 'unknown');
    const wanted = andList(materials).replace(/ and /, ' or ');

    return `${gramsWords(row)}${colour}, but the file doesn’t say it’s ${wanted}.`;
  }
}
