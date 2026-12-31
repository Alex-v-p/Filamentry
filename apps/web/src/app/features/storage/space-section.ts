import { Component, computed, input } from '@angular/core';

import type { components } from '../../core/api/generated/api';
import { sizeText } from '../../core/status/words';
import { Button } from '../../shared/ui/button/button';
import { SubmitFeedback, SubmitSummary } from '../../shared/ui/forms';
import { Backups, UsageRow, rowBackupText } from './backup-words';

export type Storage = components['schemas']['StorageOut'];

export type Clearable = 'previews' | 'cache';

interface Row {
  kind: components['schemas']['StoredKind'];

  name: string;

  text: string;

  size: string;

  /** Against the largest row; null when its size isn't known. */
  percent: number | null;

  clears: Clearable | null;

  backup: string;
}

const NAMES: Record<components['schemas']['StoredKind'], { name: string; text: string }> = {
  originals: {
    name: 'Original files',
    text: 'Your models as you added them, and photos of prints',
  },
  database: { name: 'Database', text: 'Names, notes, filament, plans, history and settings' },
  previews: { name: 'Previews', text: 'Pictures and light 3D views' },
  pictures: {
    name: 'Pictures with alerts',
    text: 'Kept 7 days, or as long as the print. Trial pictures too.',
  },
  cache: { name: 'Cache', text: 'Temporary files' },
};

const CLEAR_LABELS: Record<Clearable, string> = {
  previews: 'Clear previews',
  cache: 'Clear cache',
};

/** What is where: each kind of data, its size, and whether a backup holds it or it can be cleared. */
@Component({
  selector: 'app-space-section',
  imports: [Button, SubmitSummary],
  host: { class: 'col g12' },
  template: `
    <div class="row sp wrap g8">
      <h2 class="t2 max-[899.98px]:sr-only" tabindex="-1">Space used</h2>

      <p class="m">{{ summary() }}</p>
    </div>

    @if (isCounting()) {
      <p class="row g12" role="status">
        <span class="spin" aria-hidden="true"></span>

        <span><b>Adding up the space used.</b> <span class="m">This can take a minute.</span></span>
      </p>
    }

    <ul class="panel px-4 min-[900px]:px-5">
      <li class="s m hidden gap-6 py-2.5 min-[900px]:flex" aria-hidden="true">
        <span class="grow">What</span>

        <span class="w-28 text-right">Size</span>

        <span class="w-40"></span>
      </li>

      @for (row of rows(); track row.kind) {
        <li
          class="grid grid-cols-[1fr_auto] items-center gap-x-6 gap-y-2 border-line py-4 not-first:border-t min-[900px]:grid-cols-[minmax(0,1fr)_minmax(2rem,9.5rem)_7rem_10rem]"
        >
          <p class="b col-start-1 row-start-1">{{ row.name }}</p>

          <p class="s m col-span-2 row-start-3 min-[900px]:col-span-1 min-[900px]:row-start-2">
            {{ row.text }}
          </p>

          <div
            class="meter col-span-2 row-start-2 h-2 border-0 min-[900px]:col-span-1 min-[900px]:col-start-2 min-[900px]:row-span-2 min-[900px]:row-start-1"
            aria-hidden="true"
            [class.hatch]="row.percent === null"
          >
            @if (row.percent !== null) {
              <span class="bg-ink-2" [style.width.%]="row.percent"></span>
            }
          </div>

          <p
            class="col-start-2 row-start-1 text-right whitespace-nowrap min-[900px]:col-start-3 min-[900px]:row-span-2"
          >
            {{ row.size }}
          </p>

          <div
            class="col-span-2 row-start-4 min-[900px]:col-span-1 min-[900px]:col-start-4 min-[900px]:row-span-2 min-[900px]:row-start-1 min-[900px]:text-right"
          >
            @if (row.clears; as what) {
              <button
                appButton
                [busy]="clearing() === what"
                busyText="Clearing"
                (click)="feedback()[what].submit()"
              >
                {{ label(what) }}
              </button>
            } @else if (row.backup) {
              <p class="s m">{{ row.backup }}</p>
            }
          </div>

          @if (row.clears; as what) {
            <app-submit-summary class="col-span-full" [feedback]="feedback()[what]" />
          }
        </li>
      }
    </ul>

    @if (clearing()) {
      <p class="s m" role="status">You can leave this page.</p>
    }

    @if (hasDemoData()) {
      <p class="s m">Demo data is included.</p>
    }
  `,
})
export class SpaceSection {
  readonly storage = input.required<Storage>();

  readonly nowMs = input.required<number>();

  readonly clearing = input<Clearable | null>(null);

  readonly hasDemoData = input(false);

  readonly feedback = input.required<Record<Clearable, SubmitFeedback>>();

  /**
   * The first count isn't done yet. The database is only counted together with the rest and can
   * always be read, so another row without a size beside it is unknown, not still being added up.
   */
  protected readonly isCounting = computed(() => {
    const database = this.storage().rows.find((row) => row.kind === 'database');

    return !database || database.size_bytes === null;
  });

  /** "820 MB used by Filamentry, 182 GB free on the disk" */
  protected readonly summary = computed(() => {
    const { rows, disk } = this.storage();
    const sizes = rows.map((row) => row.size_bytes).filter((size) => size !== null);
    const used =
      sizes.length === rows.length
        ? `${sizeText(sizes.reduce((sum, size) => sum + size, 0))} used by Filamentry`
        : 'Space used by Filamentry unknown';
    const free =
      disk.free_bytes === null
        ? 'free space on the disk unknown'
        : `${sizeText(disk.free_bytes)} free on the disk`;

    return `${used}, ${free}`;
  });

  protected readonly rows = computed<Row[]>(() => {
    const { rows, backups } = this.storage();
    const largest = Math.max(0, ...rows.map((row) => row.size_bytes ?? 0));

    return rows.map((row) => this.rowOf(row, largest, backups));
  });

  protected label(what: Clearable): string {
    return CLEAR_LABELS[what];
  }

  private rowOf(row: UsageRow, largest: number, backups: Backups): Row {
    const { kind, size_bytes: size } = row;
    const clears = kind === 'previews' || kind === 'cache' ? kind : null;

    let percent: number | null = null;

    if (size !== null) {
      percent = largest > 0 ? (size / largest) * 100 : 0;
    }

    return {
      kind,
      ...NAMES[kind],
      size: size === null ? 'Unknown' : sizeText(size),
      percent,
      clears,
      backup:
        clears || (!backups.last_good && backups.can_read_folder)
          ? ''
          : rowBackupText(row, backups, this.nowMs()),
    };
  }
}
