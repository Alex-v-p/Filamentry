/** Spool labels (H10, H25, H30). */
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, input, linkedSignal, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Observable, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { PreferenceStore } from '../../../core/preferences/preference-store';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { LoadContent, LoadSkeleton, LoadState, SkeletonRows } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { protectChanges } from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import { LabelChoices } from './label-choices';
import { SpoolLabel, chosenAtFirst, loadLabels } from './label-data';
import { LabelPaper } from './label-paper';
import { LabelPreview } from './label-preview';
import { LabelPrintout } from './label-printout';
import { SheetId, isSheetId, labelPages, labelsPerPage, sheetById } from './label-sheets';

@Component({
  selector: 'app-labels-page',
  imports: [
    Icon,
    LabelChoices,
    LabelPaper,
    LabelPreview,
    LabelPrintout,
    LoadContent,
    LoadSkeleton,
    LoadState,
    NgTemplateOutlet,
    RouterLink,
    SkeletonRows,
  ],
  host: { class: 'page col g24' },
  template: `
    @if (!viewport.isPhone()) {
      <nav class="row g8 s" aria-label="Breadcrumb">
        <a class="link" [routerLink]="filament">Filament</a>
        <app-icon name="right" [size]="15" />
        <span class="m">Spool labels</span>
      </nav>
    }

    <div class="row g12 wrap">
      <div class="grow">
        <h1 class="t1" tabindex="-1">Print spool labels</h1>

        <p class="m">
          @if (viewport.isPhone()) {
            Plain text on paper. Choose the spools, then print from your phone or open this page on
            a computer.
          } @else {
            Plain text on paper, so several black spools stay apart. Each code belongs to one spool
            and is never used again.
          }
        </p>
      </div>

      @if (!viewport.isPhone() && labels.data()?.length) {
        <ng-container [ngTemplateOutlet]="printButton" />
      }
    </div>

    <app-load-state
      [resource]="labels"
      failedTitle="Your spools didn’t load"
      safeText="Nothing is lost, your weights are safe."
      what="Loading your spools"
    >
      <ng-template appLoadSkeleton>
        <app-skeleton-rows />
      </ng-template>

      <ng-template appLoadContent>
        @if (!labels.data()!.length) {
          <div class="panel col g12 items-start p-6">
            <p class="b">No spools to print labels for</p>
            <p class="s m">Add a spool first.</p>
            <a class="btn" [routerLink]="addSpool">Add spool</a>
          </div>
        } @else {
          <div
            class="grid grid-cols-1 gap-10 min-[1100px]:grid-cols-[minmax(0,1fr)_minmax(0,680px)]"
          >
            <div class="col g32 min-w-0">
              <app-label-choices
                [labels]="labels.data()!"
                [chosen]="chosen()"
                (ticked)="tick($event)"
                (allSelected)="selectAll()"
              />

              <app-label-paper
                [sheetId]="sheetId()"
                (sheetIdChange)="sheetChoice.set($event)"
                [(firstText)]="firstText"
                [isWrong]="firstFree() === null"
              />
            </div>

            @if (pages().length) {
              <app-label-preview class="min-w-0" [sheet]="sheet()" [pages]="pages()" />
            }
          </div>

          @if (viewport.isPhone()) {
            <div class="mt-6">
              <ng-container [ngTemplateOutlet]="printButton" />
            </div>
          }

          <app-label-printout [sheet]="sheet()" [pages]="pages()" />
        }
      </ng-template>
    </app-load-state>

    <ng-template #printButton>
      <div class="col g4">
        <button
          type="button"
          class="btn pri"
          [attr.aria-disabled]="!canPrint() || null"
          [attr.aria-describedby]="reasonId()"
          (click)="print()"
        >
          <app-icon name="file" />
          {{ printText() }}
        </button>

        @if (!chosen().size) {
          <p class="s m" id="labels-reason">Choose a spool first</p>
        }
      </div>
    </ng-template>

    @if (hasFailedToPrint()) {
      <div class="note bad" role="alert">
        <app-icon name="warn" />

        <div>
          <p class="b">No labels printed</p>
          <p class="s">The sheet couldn’t be made. Your choices are still here.</p>
        </div>
      </div>
    }
  `,
})
export class LabelsPage {
  /** Record ids with commas, from the address; without them the page chooses. */
  readonly spools = input<string>();

  protected readonly viewport = inject(Viewport);

  private readonly connection = inject(Connection);

  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  protected readonly sheetChoice = inject(PreferenceStore).preference<SheetId>(
    'labelSheet',
    'a4-24',
    isSheetId,
  );

  protected readonly filament = filamentLinks.filament;

  protected readonly addSpool = filamentLinks.addSpool;

  private readonly asked = computed(() => (this.spools() ?? '').split(',').filter(Boolean));

  protected readonly labels = createResource<readonly string[], SpoolLabel[]>({
    params: () => this.asked(),
    load: (asked) => loadLabels(this.api, asked),
  });

  /** Ticked when the page opened; a later refresh keeps what the owner ticked. */
  private readonly chosenFirst = linkedSignal<SpoolLabel[] | undefined, Set<string> | null>({
    source: () => this.labels.data(),
    computation: (labels, previous) =>
      previous?.value ?? (labels ? chosenAtFirst(labels, this.asked()) : null),
  });

  private readonly ticked = linkedSignal<Set<string> | null, Set<string>>({
    source: () => this.chosenFirst(),
    computation: (first) => new Set(first ?? []),
  });

  protected readonly chosen = this.ticked.asReadonly();

  protected readonly sheetId = this.sheetChoice.value;

  protected readonly sheet = computed(() => sheetById(this.sheetId()));

  /** Back to 1 with another sheet. */
  protected readonly firstText = linkedSignal<SheetId, string>({
    source: () => this.sheetId(),
    computation: () => '1',
  });

  /** Null when it isn't a label of this sheet. */
  protected readonly firstFree = computed(() => {
    const first = Number(this.firstText().trim());

    return Number.isInteger(first) && first >= 1 && first <= labelsPerPage(this.sheet())
      ? first
      : null;
  });

  private readonly picked = computed(() =>
    (this.labels.data() ?? []).filter((label) => this.chosen().has(label.id)),
  );

  protected readonly pages = computed(() =>
    labelPages(
      this.sheet(),
      this.picked(),
      this.sheet().hasFirstFree ? (this.firstFree() ?? 1) : 1,
    ),
  );

  protected readonly printText = computed(() => {
    const count = this.chosen().size;

    if (!count) {
      return 'Print labels';
    }

    return `Print ${count} ${count === 1 ? 'label' : 'labels'}`;
  });

  private readonly isFirstWrong = computed(
    () => this.sheet().hasFirstFree && this.firstFree() === null,
  );

  protected readonly canPrint = computed(
    () => this.chosen().size > 0 && !this.isFirstWrong() && !this.connection.isOffline(),
  );

  protected readonly reasonId = computed(() => {
    if (this.connection.isOffline()) {
      return OFFLINE_REASON_ID;
    }

    if (!this.chosen().size) {
      return 'labels-reason';
    }

    // The error under "First free label on the sheet" says why.
    return this.isFirstWrong() ? 'first-free-text' : null;
  });

  protected readonly hasFailedToPrint = signal(false);

  /** What was last printed, as ticks and first label, so that leaving doesn't ask about it. */
  private readonly printed = signal<string | null>(null);

  private readonly choiceNow = computed(() =>
    JSON.stringify([[...this.chosen()].sort(), this.firstText()]),
  );

  private readonly choiceAtFirst = computed(() =>
    JSON.stringify([[...(this.chosenFirst() ?? [])].sort(), '1']),
  );

  constructor() {
    protectChanges(() => {
      const isChanged =
        this.chosenFirst() !== null &&
        this.choiceNow() !== this.choiceAtFirst() &&
        this.choiceNow() !== this.printed();

      return isChanged ? 'You chose labels that aren’t printed yet.' : null;
    });
  }

  protected tick(id: string): void {
    this.ticked.update((ticked) => {
      const next = new Set(ticked);

      if (!next.delete(id)) {
        next.add(id);
      }

      return next;
    });
  }

  protected selectAll(): void {
    this.ticked.set(new Set((this.labels.data() ?? []).map((label) => label.id)));
  }

  /** Opens the print window; the date of these labels is stored as it opens. */
  protected print(): void {
    if (!this.canPrint()) {
      return;
    }

    const spoolIds = this.picked().map((label) => label.id);

    this.hasFailedToPrint.set(false);

    try {
      window.print();
    } catch {
      this.hasFailedToPrint.set(true);
      return;
    }

    this.printed.set(this.choiceNow());

    void this.saves.run({
      doing: 'storing the date of these labels',
      notDone: 'The print date of these labels isn’t saved.',
      send: (idempotencyKey) => this.markPrinted(spoolIds, idempotencyKey),
      readStored: () => of(null),
      done: () => ({ text: 'Print window opened' }),
    });
  }

  private markPrinted(spoolIds: string[], idempotencyKey: string): Observable<unknown> {
    return this.api.post('/api/v1/filament/labels/printed', {
      body: { spool_ids: spoolIds },
      idempotencyKey,
    });
  }
}
