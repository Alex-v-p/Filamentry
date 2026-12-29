/**
 * The picks of one popover, panel or sheet. Nothing applies until its main button; closing drops
 * them without a question (D0, filters).
 */
import { signal } from '@angular/core';

import type { SubmitIssue } from '../../../shared/ui/forms';
import { LibraryFilters, NARROWING_NAMES } from '../data/library-filters';
import { FilterDefinition, ListField, clearedFilter } from './filter-catalogue';

const SIZE_MISTAKE = '“At most” is smaller than “At least”. Change one of them.';

const SIZE_UNUSABLE_MISTAKE = 'Enter a size from 0.1 to 10,000 mm, with one decimal at most.';

const MOST_AMOUNT = 10_000;

/** A comma or a point, as typed; the address writes a point. */
function withPoint(text: string): string {
  return text.trim().replace(',', '.');
}

export class FilterDraft {
  readonly filters;

  constructor(applied: LibraryFilters) {
    this.filters = signal<LibraryFilters>(applied);
  }

  change(changes: Partial<LibraryFilters>): void {
    this.filters.update((filters) => ({ ...filters, ...changes }));
  }

  isTicked(field: ListField, value: string): boolean {
    const filters = this.filters();
    const values: readonly string[] = filters[field];

    // "A revision fits" and the switch "Proven fit" are one and the same.
    return values.includes(value) || (field === 'fit' && value === 'fits' && filters.proven);
  }

  toggle(field: ListField, value: string): void {
    const values: readonly string[] = this.filters()[field];
    const next = this.isTicked(field, value)
      ? values.filter((one) => one !== value)
      : [...values, value];

    if (field === 'fit') {
      const kept = this.filters().proven && value !== 'fits' ? [...next, 'fits'] : next;

      this.setFit([...new Set(kept)] as LibraryFilters['fit']);
      return;
    }

    this.change({ [field]: next });
  }

  setProven(proven: boolean): void {
    const others = this.filters().fit.filter((one) => one !== 'fits');

    this.setFit(proven ? ['fits'] : others);
  }

  setFits(isOn: boolean): void {
    this.change(isOn ? { fits: this.filters().fits || 'free' } : { fits: '', loaded: false });
  }

  /** A typed size takes the place of the quick choices, and the other way round. */
  toggleSize(value: LibraryFilters['size'][number]): void {
    const { size } = this.filters();
    const next = size.includes(value) ? size.filter((one) => one !== value) : [...size, value];

    this.change({ size: next, minmm: '', maxmm: '' });
  }

  typeSize(name: 'minmm' | 'maxmm', text: string): void {
    this.change({ [name]: text, size: [] });
  }

  clear(definition: FilterDefinition): void {
    this.change(clearedFilter(definition));
  }

  /** The picks as they can be applied or counted: what is typed wrong is left out. */
  usable(): LibraryFilters {
    const filters = this.filters();

    return {
      ...filters,
      maxg: amount(filters.maxg, 2),
      minmm: amount(filters.minmm, 1),
      maxmm: amount(filters.maxmm, 1),
    };
  }

  /**
   * What the main button writes to the address: the filters only, so that the words, the order
   * and the number shown are left to the address.
   */
  changes(): Partial<LibraryFilters> {
    const filters = this.usable();

    return Object.fromEntries(NARROWING_NAMES.map((name) => [name, filters[name]]));
  }

  issues(): SubmitIssue[] {
    const { maxg, minmm, maxmm } = this.filters();
    const least = amount(minmm, 1);
    const most = amount(maxmm, 1);
    const issues: SubmitIssue[] = [];

    if (maxg.trim() && !amount(maxg, 2)) {
      issues.push({ field: 'maxg', message: gramsMistake(maxg) });
    }
    if (minmm.trim() && !least) {
      issues.push({ field: 'minmm', message: SIZE_UNUSABLE_MISTAKE });
    }
    if (maxmm.trim() && !most) {
      issues.push({ field: 'maxmm', message: SIZE_UNUSABLE_MISTAKE });
    } else if (least && most && Number(most) < Number(least)) {
      issues.push({ field: 'maxmm', message: SIZE_MISTAKE });
    }

    return issues;
  }

  private setFit(fit: LibraryFilters['fit']): void {
    const isProvenOnly = fit.length === 1 && fit[0] === 'fits';

    this.change({ proven: isProvenOnly, fit: isProvenOnly ? [] : fit });
  }
}

function gramsMistake(text: string): string {
  const written = withPoint(text);

  if (!/^-?\d+(\.\d+)?$/.test(written)) {
    return 'Enter a number in grams, like 24 or 12.5.';
  }
  if (Number(written) > MOST_AMOUNT) {
    return 'Enter at most 10,000 g.';
  }
  if (Number(written) <= 0) {
    return 'Enter grams above 0.';
  }
  if (/\.\d{3,}$/.test(written)) {
    return 'Use at most two decimal places for grams.';
  }
  return 'Enter grams without extra leading zeros.';
}

/** A number above 0 up to 10,000 with at most `decimals` decimals, else empty. */
export function amount(text: string, decimals: 1 | 2): string {
  const written = withPoint(text);
  const pattern = decimals === 1 ? /^\d{1,5}(\.\d)?$/ : /^\d{1,5}(\.\d{1,2})?$/;
  const value = Number(written);

  return pattern.test(written) && value > 0 && value <= MOST_AMOUNT ? written : '';
}
