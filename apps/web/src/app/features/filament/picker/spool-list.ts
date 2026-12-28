/** The list behind the spool field (H15.4 to H15.6, H31.4, H31.8). */
import { _IdGenerator } from '@angular/cdk/a11y';
import { Component, ElementRef, Signal, computed, inject, signal } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import { FilamentDot } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import {
  SurfaceFrame,
  SurfaceRef,
  Surfaces,
  injectSurface,
  nextIndex,
} from '../../../shared/ui/surface';
import { OfferedSpools, SpoolRow, findRows, offeredRows } from './spool-options';

export interface SpoolListData {
  /** Undefined while loading. */
  rows: Signal<readonly SpoolRow[] | undefined>;

  failed: Signal<boolean>;

  retry: () => void;

  offers: OfferedSpools;

  offersSlotContents: boolean;

  chosen: string | null;

  detail: (row: SpoolRow) => string;
}

export type SpoolListResult =
  | { kind: 'spool'; row: SpoolRow }
  | { kind: 'empty' }
  | { kind: 'unknown' }
  | { kind: 'add'; name: string };

interface Option {
  result: SpoolListResult;

  text: string;

  row: SpoolRow | null;
}

@Component({
  selector: 'app-spool-list',
  imports: [Button, DemoMark, FilamentDot, Icon, SurfaceFrame],
  template: `
    <app-surface-frame>
      <div class="col g8">
        <div class="input gap-2">
          <app-icon name="search" />

          <input
            type="text"
            role="combobox"
            autocomplete="off"
            aria-expanded="true"
            aria-autocomplete="list"
            aria-label="Find a spool or code"
            placeholder="Find a spool or code"
            data-surface-focus
            [attr.aria-controls]="id"
            [attr.aria-activedescendant]="options().length ? id + '-' + active() : null"
            [value]="typed()"
            (input)="type($event)"
            (keydown)="handleKey($event)"
          />
        </div>

        @if (isSamplePrinter) {
          <p class="s m">
            These are the slots of the sample printer. They take sample spools only, not your own.
          </p>
        }

        @if (surface.data.failed() && !surface.data.rows()) {
          <p class="st bad" role="alert"><app-icon name="warn" />The spools didn’t load</p>

          <button appButton small class="self-start" (click)="surface.data.retry()">
            Try again
          </button>
        } @else if (!surface.data.rows()) {
          <p class="s m" role="status">Loading your spools</p>
        } @else if (findsNothing()) {
          <p class="b" role="status">
            No {{ surface.data.offers === 'demo' ? 'sample ' : '' }}spool called “{{
              typed().trim()
            }}”
          </p>

          <!-- A place for sample spools takes no spool of your own, so it offers none. -->
          @if (surface.data.offers !== 'demo') {
            <p class="s m">Check the spelling, or add it now.</p>

            <button appButton small class="self-start" (click)="add()">
              Add a spool called “{{ typed().trim() }}”
            </button>
          }
        } @else if (noneOfOwn()) {
          <p class="b">No spool of your own fits.</p>

          <p class="s m">The sample spools aren’t offered.</p>

          <button appButton small class="self-start" (click)="add()">Add spool</button>
        }

        <ul role="listbox" aria-label="Spools" class="max-h-80 overflow-y-auto" [id]="id">
          @for (option of options(); track option.text; let index = $index) {
            <li
              role="option"
              class="row g12 min-h-11 cursor-pointer rounded-m px-3 py-1.5 hover:bg-hover"
              [class.bg-hover]="index === active()"
              [attr.aria-selected]="option.row?.spool?.id === surface.data.chosen"
              [id]="id + '-' + index"
              (mousedown)="$event.preventDefault()"
              (click)="choose(option)"
            >
              @if (option.row; as row) {
                <app-filament-dot
                  [colour]="row.spool.colour_hex"
                  [unknownWeight]="row.amount.net_g === null"
                />

                <span class="grow">
                  <span class="b">{{ row.spool.label }}</span>
                  <span class="s m"> {{ row.spool.code }}</span>
                  <app-demo-mark class="ml-2" [demo]="row.spool.is_demo" />
                  <span class="s m block">{{ surface.data.detail(row) }}</span>
                </span>
              } @else {
                <span class="grow">{{ option.text }}</span>
              }
            </li>
          }
        </ul>
      </div>
    </app-surface-frame>
  `,
})
class SpoolList {
  protected readonly surface = injectSurface<SpoolListData, SpoolListResult>();

  protected readonly id = inject(_IdGenerator).getId('spool-list-');

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  /** Its slots refuse the owner's own spools, so the list says why it hasn't got them. */
  protected readonly isSamplePrinter =
    this.surface.data.offers === 'demo' && this.surface.data.offersSlotContents;

  protected readonly typed = signal('');

  protected readonly active = signal(0);

  private readonly offered = computed(() =>
    offeredRows(this.surface.data.rows() ?? [], this.surface.data.offers),
  );

  protected readonly found = computed(() => findRows(this.offered(), this.typed()));

  protected readonly findsNothing = computed(
    () => this.typed().trim() !== '' && this.found().length === 0,
  );

  protected readonly noneOfOwn = computed(() => {
    const rows = this.surface.data.rows() ?? [];

    return this.surface.data.offers === 'own' && !this.offered().length && rows.length > 0;
  });

  protected readonly options = computed<Option[]>(() => {
    const spools: Option[] = this.found().map((row) => ({
      result: { kind: 'spool', row },
      text: row.spool.id,
      row,
    }));

    // Enter on a misspelled name may not choose "Slot is empty".
    if (!this.surface.data.offersSlotContents || this.findsNothing()) {
      return spools;
    }

    return [
      ...spools,
      { result: { kind: 'empty' }, text: 'Slot is empty', row: null },
      { result: { kind: 'unknown' }, text: 'I don’t know what’s in it', row: null },
    ];
  });

  protected type(event: Event): void {
    this.typed.set((event.target as HTMLInputElement).value);
    this.active.set(0);
  }

  protected handleKey(event: KeyboardEvent): void {
    const options = this.options();

    if (event.key === 'Enter') {
      event.preventDefault();

      if (options[this.active()]) {
        this.choose(options[this.active()]);
      }

      return;
    }

    // Home, End and letters belong to the text that is being typed.
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') {
      return;
    }

    const next = nextIndex(
      event,
      this.active(),
      options.map((option) => option.text),
    );

    if (next !== null) {
      event.preventDefault();
      this.active.set(next);
      this.element.querySelector(`#${this.id}-${next}`)?.scrollIntoView?.({ block: 'nearest' });
    }
  }

  protected choose(option: Option): void {
    this.surface.close(option.result);
  }

  protected add(): void {
    this.surface.close({ kind: 'add', name: this.typed().trim() });
  }
}

export function openSpoolList(
  surfaces: Surfaces,
  origin: HTMLElement,
  data: SpoolListData,
): SurfaceRef<SpoolListResult> {
  return surfaces.open<SpoolList, SpoolListData, SpoolListResult>(SpoolList, {
    kind: 'list',
    title: 'Choose a spool',
    origin,
    data,
  });
}
