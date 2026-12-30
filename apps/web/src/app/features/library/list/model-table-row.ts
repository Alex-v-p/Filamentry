/** One model in the list view. */
import { Component, ElementRef, computed, effect, inject, input, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import { Connection } from '../../../core/shell/connection';
import { Status } from '../../../shared/ui/feedback';
import { FilamentDot } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { LibraryAddress } from '../data/library-address';
import { LibraryFacts } from '../data/library-facts';
import { libraryLinks } from '../data/library-links';
import type { ModelSummary } from '../data/library-types';
import { LibrarySelection } from '../select/library-selection';
import { missingFromTotal, modelColours, neededAmount, sizeWords } from '../tiles/facts-line';
import { ModelPreview } from '../tiles/model-preview';
import { shortDate } from '../tiles/tile-dates';
import { TileMenu } from '../tiles/tile-menu';
import { gramsSource, lastResultWords, revisionThatFits } from './table-words';

@Component({
  // An attribute, so that the row stays a real table row.
  selector: 'tr[appModelTableRow]',
  imports: [DemoMark, FilamentDot, Icon, ModelPreview, RouterLink, Status],
  templateUrl: './model-table-row.html',
  host: { class: 'group' },
})
export class ModelTableRow {
  readonly model = input.required<ModelSummary>();

  readonly models = input.required<readonly ModelSummary[]>();

  private readonly address = inject(LibraryAddress);

  private readonly libraryFacts = inject(LibraryFacts);

  private readonly menu = inject(TileMenu);

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  protected readonly selection = inject(LibrarySelection, { optional: true });

  protected readonly connection = inject(Connection);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly modelId = computed(() => this.model().id);

  private readonly facts = this.libraryFacts.of(this.modelId);

  protected readonly link = computed(() => libraryLinks.model(this.modelId()));

  protected readonly isSelecting = computed(() => this.selection?.selecting() ?? false);

  protected readonly isSelected = computed(
    () => this.selection?.isSelected(this.modelId()) ?? false,
  );

  /** The first collection A to Z, and how many more. */
  protected readonly collection = computed(() => {
    const [first, ...others] = this.model().collections;

    if (!first) {
      return 'Not in a collection';
    }

    return others.length ? `${first.name} and ${others.length} more` : first.name;
  });

  protected readonly colours = computed(() => modelColours(this.model()));

  protected readonly materials = computed(() => {
    const known = this.model().filaments.flatMap((filament) => filament.material ?? []);

    return [...new Set(known)].join(', ') || 'Unknown';
  });

  protected readonly size = computed(() => sizeWords(this.model()) ?? 'Unknown');

  protected readonly revision = computed(() => revisionThatFits(this.model()));

  /** "4 Jan, failed": a print without its result would look like a good one. */
  protected readonly lastPrint = computed(() => {
    const { last_print: print, standing } = this.model();

    if (!print) {
      return 'Not printed yet';
    }

    const nowMs = this.clock.now() + this.serverClock.offsetMs();
    const day = print.finished_at ? shortDate(print.finished_at, nowMs) : null;
    const result = lastResultWords(standing.last_result, print.outcome);

    return `${day ?? 'Date unknown'}, ${result}`;
  });

  private readonly needed = computed(() => {
    const state = this.facts();

    return state.state === 'ready' ? (state.facts.filament.value?.grams ?? null) : null;
  });

  protected readonly grams = computed(() => {
    const grams = this.needed();

    if (!grams?.known_g) {
      return 'Unknown';
    }

    const amount = neededAmount(grams)!;

    if (grams.is_complete) {
      return amount;
    }

    return [`At least ${amount}`, ...missingFromTotal(grams)].join(', ');
  });

  /** Where the grams come from stands under them (D1: "The page always says which."). */
  protected readonly source = computed(() => {
    const grams = this.needed();

    return grams ? gramsSource(grams) : null;
  });

  constructor() {
    effect((onCleanup) => {
      const modelId = this.modelId();

      onCleanup(untracked(() => this.libraryFacts.watch(modelId, this.element)));
    });
  }

  protected tick(range: boolean): void {
    const listed = this.models().map((model) => model.id);

    this.selection?.toggle(this.modelId(), listed, range);
  }

  protected openMenu(event: Event): void {
    this.menu.open(this.model(), event.currentTarget as HTMLElement, {
      place: this.address.place().kind,
      selection: this.selection,
    });
  }
}
