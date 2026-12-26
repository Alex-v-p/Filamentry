import {
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  output,
  untracked,
  viewChild,
} from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { DemoState } from '../../../core/demo/demo-state';
import { FilamentDot } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { Surfaces } from '../../../shared/ui/surface';
import type { SpoolRef } from '../data/filament-types';
import { SampleClock } from '../data/sample-clock';
import { openSpoolList } from './spool-list';
import { OfferedSpools, SpoolRow, slotDetail, weighDetail } from './spool-options';

export type { OfferedSpools } from './spool-options';

export type PickedSpool =
  { kind: 'spool'; spool: SpoolRef } | { kind: 'empty' } | { kind: 'unknown' };

/**
 * The spool field with its list (H15.4 to H15.6): the order of the Filament list, the code in every
 * row. It reads the spools itself and saves nothing.
 */
@Component({
  selector: 'app-spool-picker',
  imports: [DemoMark, FilamentDot, Icon],
  host: { class: 'block' },
  template: `
    <div class="field">
      <span class="lab" id="spool-field-label">{{
        offersSlotContents() ? 'New spool' : 'Spool'
      }}</span>

      <button
        #field
        type="button"
        class="input gap-3 text-left"
        [class]="locked() ? 'border-line bg-hover text-ink-2' : ''"
        [attr.aria-disabled]="locked() || null"
        aria-haspopup="listbox"
        aria-describedby="spool-field-label"
        (click)="open()"
      >
        @if (chosen(); as row) {
          <app-filament-dot
            [colour]="row.spool.colour_hex"
            [unknownWeight]="row.amount.net_g === null"
          />

          <span class="grow">
            <span class="b">{{ row.spool.label }}</span>
            <span class="s m"> {{ row.spool.code }}</span>
            <app-demo-mark class="ml-2" [demo]="row.spool.is_demo" />
            <span class="s m block">{{ detailOf(row, true) }}</span>
          </span>
        } @else {
          <span class="grow" [class.m]="!contentWords()">
            {{ contentWords() || 'Choose a spool' }}
          </span>
        }

        <app-icon name="down" />
      </button>
    </div>
  `,
})
export class SpoolPicker {
  readonly spoolId = input<string | null>(null);

  readonly offers = input<OfferedSpools>('both');

  /** For a slot: also offers "Slot is empty" and "I don't know" (H15.5). */
  readonly offersSlotContents = input(false);

  /** A slot that was chosen to hold no spool of the list. */
  readonly content = input<'spool' | 'empty' | 'unknown' | null>(null);

  /** A save is under way or has no answer: the spool can't be changed. */
  readonly locked = input(false);

  readonly picked = output<PickedSpool>();

  /** "Add a spool called …", with what was typed. */
  readonly addRequested = output<string>();

  private readonly api = inject(ApiClient);

  private readonly sampleClock = inject(SampleClock);

  private readonly demoState = inject(DemoState);

  private readonly surfaces = inject(Surfaces);

  private readonly field = viewChild.required<ElementRef<HTMLButtonElement>>('field');

  private readonly list = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/filament'),
  });

  protected readonly contentWords = computed(() => {
    switch (this.content()) {
      case 'empty':
        return 'Slot is empty';
      case 'unknown':
        return 'I don’t know what’s in it';
      default:
        return null;
    }
  });

  protected readonly chosen = computed(
    () => this.list.data()?.items.find((row) => row.spool.id === this.spoolId()) ?? null,
  );

  constructor() {
    // A spool that was just added isn't in the list that was read before.
    effect(() => {
      const spoolId = this.spoolId();
      const rows = untracked(this.list.data)?.items;

      if (spoolId && rows && !rows.some((row) => row.spool.id === spoolId)) {
        untracked(() => this.list.reload());
      }
    });
  }

  focus(): void {
    this.field().nativeElement.focus();
  }

  /** Opens the list, as pressing the field does. */
  async open(): Promise<void> {
    if (this.locked()) {
      return;
    }

    // Amounts may have changed since the field was drawn.
    this.list.reload();

    const result = await openSpoolList(this.surfaces, this.field().nativeElement, {
      rows: computed(() => this.list.data()?.items),
      failed: computed(() => this.list.status() === 'failed'),
      retry: () => this.list.reload(),
      offers: this.offers(),
      offersSlotContents: this.offersSlotContents(),
      chosen: this.spoolId(),
      detail: (row) => this.detailOf(row, false),
    }).closed;

    if (!result || this.locked()) {
      return;
    }

    if (result.kind === 'add') {
      this.addRequested.emit(result.name);
    } else if (result.kind === 'spool') {
      this.picked.emit({ kind: 'spool', spool: result.row.spool });
    } else {
      this.picked.emit(result);
    }
  }

  protected detailOf(row: SpoolRow, inField: boolean): string {
    return this.offersSlotContents()
      ? slotDetail(row, inField)
      : weighDetail(
          row,
          this.sampleClock.nowFor(row.spool.is_demo, row.last_weighing?.measured_at),
          row.spool.is_demo && this.demoState.usesFullDates(),
        );
  }
}
