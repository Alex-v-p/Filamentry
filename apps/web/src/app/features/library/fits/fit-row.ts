/** One model of "Fits filament on hand" as a row: the reason, and its button when there is one. */
import {
  Component,
  DestroyRef,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { finalize } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { filamentLinks } from '../../filament/data/filament-links';
import { modelLinks } from '../../models/data/model-links';
import { ADD_FILES_IS_BUILT } from '../../models/files/open-add-files';
import { openEstimate } from '../../models/plates/estimate-dialog';
import { printerLinks } from '../../printer/printer-links';
import type { FilamentFact } from '../filament-names/filament-name-words';
import { FilamentNaming } from '../filament-names/filament-naming';
import { libraryLinks } from '../data/library-links';
import { LibraryAddress } from '../data/library-address';
import { LibraryFacts } from '../data/library-facts';
import { ModelRow } from '../list/model-row';
import { LibraryStore } from '../data/library-store';
import type { OfflineFitRow } from '../data/offline-view';
import { planWarnings } from '../tiles/plan-warning';
import { CannotJudge, fitLine, fitStatus, reasonSentence, shortfallSentence } from './fit-words';

interface FitLink {
  words: string;
  path: string;
  query?: Record<string, string>;
}

@Component({
  selector: 'app-fit-row',
  imports: [Button, ModelRow, RouterLink, Status],
  host: { class: 'block' },
  template: `
    <app-model-row [model]="row().model" [listedIds]="listedIds()">
      @if (sentence(); as text) {
        <p class="s m">{{ text }}</p>
      }

      @if (status(); as state) {
        <app-status [kind]="state.kind" [icon]="state.icon" [words]="state.words" />
      }

      @for (warning of warnings(); track $index) {
        <app-status kind="warn" icon="warn" [words]="warning" />
      }

      @if (nextLink(); as link) {
        <a rowEnd class="btn sm relative" [routerLink]="link.path" [queryParams]="link.query">
          {{ link.words }}
        </a>
      }

      @if (canAddEstimate()) {
        <button
          rowEnd
          appButton
          small
          class="relative"
          [busy]="isLoadingEstimate()"
          busyText="Loading"
          (click)="addEstimate($event.currentTarget)"
        >
          Add estimate
        </button>
      }

      @switch (action()) {
        @case ('old_estimate') {
          <a rowEnd class="btn sm relative" [routerLink]="modelLink()">Open model</a>
        }

        @case ('no_colour') {
          @if (plateId()) {
            <button rowEnd type="button" class="btn sm relative" (click)="name('colour', $event)">
              Set colour
            </button>
          }
        }

        @case ('no_material') {
          @if (plateId()) {
            <button rowEnd type="button" class="btn sm relative" (click)="name('material', $event)">
              Set material
            </button>
          }
        }

        @case ('too_few_pieces') {
          <a rowEnd class="btn sm relative" [routerLink]="modelLink()">Open model</a>
        }

        @case ('check_ran_out') {
          <button
            rowEnd
            appButton
            small
            class="relative"
            [busy]="isChecking()"
            busyText="Checking"
            (click)="checkAgain.emit()"
          >
            Check again
          </button>
        }
      }
    </app-model-row>
  `,
})
export class FitRowView {
  readonly row = input.required<OfflineFitRow>();

  readonly listedIds = input<readonly string[]>([]);

  readonly isChecking = input(false);

  readonly checkAgain = output<void>();

  private readonly address = inject(LibraryAddress);

  private readonly store = inject(LibraryStore);

  private readonly naming = inject(FilamentNaming);

  private readonly libraryFacts = inject(LibraryFacts);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly api = inject(ApiClient);

  private readonly destroyRef = inject(DestroyRef);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly modelId = computed(() => this.row().model.id);

  private readonly facts = this.libraryFacts.of(this.modelId);

  protected readonly warnings = computed(() =>
    this.row().verdict.state === 'fits' ? planWarnings(this.facts()) : [],
  );

  constructor() {
    effect((onCleanup) => {
      const modelId = this.modelId();

      onCleanup(untracked(() => this.libraryFacts.watch(modelId, this.element)));
    });
  }

  protected readonly modelLink = computed(() => libraryLinks.model(this.row().model.id));

  protected readonly sentence = computed(() => {
    const { verdict, isUnchecked, isWithoutFigures } = this.row();

    // The server may have looked at it before, so this claims nothing about that.
    if (isWithoutFigures) {
      return 'Needs a connection';
    }

    if (isUnchecked) {
      return 'Not checked yet, this needs a connection';
    }

    if (verdict.state === 'fits') {
      return fitLine(verdict);
    }

    if (verdict.state === 'does_not_fit') {
      return shortfallSentence(verdict, this.address.filters().loaded);
    }

    return verdict.reason ? reasonSentence(verdict.reason) : null;
  });

  /** What the button does; naming a filament and checking again need the server. */
  protected readonly action = computed(() => {
    const code = this.row().verdict.reason?.code;
    const needsServer = code !== 'old_estimate' && code !== 'too_few_pieces';

    return needsServer && this.store.isOffline() ? undefined : code;
  });

  protected readonly plateId = computed(() => this.row().verdict.reason?.plate?.plate_id);

  protected readonly isLoadingEstimate = signal(false);

  protected readonly canAddEstimate = computed(
    () =>
      !!this.plateId() &&
      (this.action() === 'no_estimate' || this.action() === 'incomplete_estimate'),
  );

  protected readonly nextLink = computed<FitLink | null>(() => {
    const { verdict, model } = this.row();
    const reason = verdict.reason;
    const loaded = this.address.filters().loaded;

    if (this.store.isOffline()) {
      return null;
    }

    if (verdict.state === 'does_not_fit') {
      return loaded && verdict.other_spool_has_enough
        ? { words: 'Change slots', path: filamentLinks.filament }
        : { words: 'Add spool', path: filamentLinks.addSpool };
    }

    switch (reason?.code) {
      case 'no_file':
        return ADD_FILES_IS_BUILT
          ? { words: 'Add file', path: modelLinks.addFiles(model.id) }
          : null;
      case 'never_weighed':
        return reason.spool
          ? { words: `Weigh ${reason.spool.label}`, ...filamentLinks.weigh(reason.spool.spool_id) }
          : null;
      case 'slot_unknown':
        return loaded ? this.slotLink(reason.slot) : null;
      case 'spool_in_use':
        if (reason.print?.end === 'ended') {
          return {
            words: 'Confirm print',
            path: printerLinks.confirmPrint(reason.print.attempt_id),
          };
        }

        return reason.print?.end === 'running'
          ? { words: 'Show print', path: printerLinks.printer }
          : null;
      default:
        return null;
    }
  });

  private slotLink(slot: CannotJudge['slot']): FitLink | null {
    if (slot?.slot_kind === 'external') {
      return { words: 'Set the spool holder', path: filamentLinks.slot('holder') };
    }

    if (slot?.slot_kind === 'feeder' && slot.channel !== null && slot.channel > 0) {
      return { words: `Set slot ${slot.channel}`, path: filamentLinks.slot(slot.channel) };
    }

    return null;
  }

  protected addEstimate(origin: EventTarget | null): void {
    const plate = this.row().verdict.reason?.plate;

    if (
      !(origin instanceof HTMLElement) ||
      this.destroyRef.destroyed ||
      !plate ||
      !this.canAddEstimate() ||
      this.isLoadingEstimate()
    ) {
      return;
    }

    this.isLoadingEstimate.set(true);
    this.api
      .get('/api/v1/imports/plates/{plate_id}/figures', { path: { plate_id: plate.plate_id } })
      .pipe(
        takeUntilDestroyed(this.destroyRef),
        finalize(() => this.isLoadingEstimate.set(false)),
      )
      .subscribe({
        next: (sets) => {
          if (plate.plate_id !== this.plateId() || !this.canAddEstimate()) {
            return;
          }

          const inUse = sets.filter((set) => set.summary.place === 'in_use');
          // A fit reason names the plate, without identifying a filament-specific estimate.
          const figures =
            inUse.length === 1 && inUse[0].summary.for_filaments === null ? inUse[0] : null;
          const typed = figures
            ? [
                {
                  plate: plate.plate_id,
                  channels: figures.channels,
                  duration_s: figures.duration_s,
                  not_used: figures.not_used,
                  grams_include_waste: figures.grams_include_waste,
                },
              ]
            : [];

          openEstimate(
            this.surfaces,
            {
              plate: {
                key: plate.plate_id,
                title: plate.name || `Plate ${plate.number}`,
                colours: figures?.channels ?? [],
              },
              typed,
              saved: () => this.store.refresh(),
            },
            origin,
          );
        },
        error: () =>
          this.toasts.error('The figures didn’t load.', {
            action: { label: 'Try again', run: () => this.addEstimate(origin) },
          }),
      });
  }

  protected name(fact: FilamentFact, event: Event): void {
    const { model, verdict } = this.row();
    const plate = verdict.reason?.plate;
    const hasPlates = verdict.plates_total > 1 && plate;
    const subject = hasPlates ? `${model.name}, plate ${plate.number}` : model.name;

    this.naming.open(this.plateId()!, fact, subject, event.currentTarget as HTMLElement);
  }

  protected readonly status = computed(() => {
    const { verdict } = this.row();

    return verdict.state === 'fits' ? fitStatus(verdict, this.address.filters().loaded) : null;
  });
}
