/** One model of "Fits filament on hand" as a row: the reason, and its button when there is one. */
import { Component, computed, effect, inject, input, output, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback';
import type { FilamentFact } from '../filament-names/filament-name-words';
import { FilamentNaming } from '../filament-names/filament-naming';
import { libraryLinks } from '../data/library-links';
import { LibraryAddress } from '../data/library-address';
import { LibraryFacts } from '../data/library-facts';
import { ModelRow } from '../list/model-row';
import { LibraryStore } from '../data/library-store';
import type { OfflineFitRow } from '../data/offline-view';
import { planWarnings } from '../tiles/plan-warning';
import { fitLine, fitStatus, reasonSentence, shortfallSentence } from './fit-words';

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

      <!--
        The forms behind "Add file", "Add estimate", "Weigh", "Set slot" and "Add spool" aren't
        built yet, so their buttons are left out.
      -->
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

  private readonly modelId = computed(() => this.row().model.id);

  private readonly facts = this.libraryFacts.of(this.modelId);

  protected readonly warnings = computed(() =>
    this.row().verdict.state === 'fits' ? planWarnings(this.facts()) : [],
  );

  constructor() {
    effect((onCleanup) => {
      const modelId = this.modelId();

      onCleanup(untracked(() => this.libraryFacts.watch(modelId)));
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

  protected name(fact: FilamentFact, event: Event): void {
    const { model, verdict } = this.row();
    const plate = verdict.reason?.plate;
    const hasPlates = verdict.plates_total > 1 && plate;
    const subject = hasPlates ? `${model.name}, plate ${plate.number}` : model.name;

    this.naming.open(this.plateId()!, fact, subject, event.currentTarget as HTMLElement);
  }

  protected readonly status = computed(() => {
    const { verdict } = this.row();

    return verdict.state === 'fits' ? fitStatus(verdict) : null;
  });
}
