/**
 * One model in the grid: picture, name, colours, one line of facts and one of status. The whole
 * tile is one link; tick box, star and "…" lie above it.
 */
import {
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  untracked,
  viewChild,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Status } from '../../../shared/ui/feedback';
import { FilamentDot } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { LibraryAddress } from '../data/library-address';
import { LibraryFacts } from '../data/library-facts';
import { libraryLinks } from '../data/library-links';
import { LibraryStore } from '../data/library-store';
import type { ModelSummary, TextRange } from '../data/library-types';
import { LibrarySelection } from '../select/library-selection';
import { TileContext, factsLine, modelColours, platesSentence } from './facts-line';
import { LongPress } from './long-press';
import { MarkedText } from './marked-text';
import { ModelActions } from './model-actions';
import { ModelPreview } from './model-preview';
import { planWarnings } from './plan-warning';
import { statusLine } from './status-line';
import { TileMenu } from './tile-menu';

const MOST_DOTS = 4;

@Component({
  selector: 'app-model-tile',
  imports: [DemoMark, FilamentDot, Icon, LongPress, MarkedText, ModelPreview, RouterLink, Status],
  templateUrl: './model-tile.html',
  // `data-row`: when this tile goes, the focus moves to the next one.
  host: { class: 'block min-w-0', 'data-row': '' },
})
export class ModelTile {
  readonly model = input.required<ModelSummary>();

  /** The first tile of "All models", two columns and rows wide. */
  readonly large = input(false);

  readonly context = input<TileContext>('normal');

  readonly listedIds = input<readonly string[]>();

  /** In place of the facts line, such as "23 g with spare, Orange 1 has 612 g free". */
  readonly line = input<string | null>(null);

  /** The words of `line` that matched a search. */
  readonly marks = input<readonly TextRange[]>([]);

  protected readonly shownMarks = computed<readonly TextRange[]>(() => {
    const isReason = this.context() === 'search' && this.line() === null;

    return isReason ? (this.model().reasons[0]?.ranges ?? []) : this.marks();
  });

  private readonly address = inject(LibraryAddress, { optional: true });

  private readonly store = inject(LibraryStore);

  private readonly libraryFacts = inject(LibraryFacts);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly menu = inject(TileMenu);

  private readonly actions = inject(ModelActions);

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  protected readonly selection = inject(LibrarySelection, { optional: true });

  protected readonly connection = inject(Connection);

  protected readonly offlineReason = 'Needs a connection';

  protected readonly offlineReasonId = OFFLINE_REASON_ID;

  private readonly menuButton = viewChild<ElementRef<HTMLElement>>('more');

  protected readonly link = computed(() => libraryLinks.model(this.model().id));

  private readonly modelId = computed(() => this.model().id);

  protected readonly facts = this.libraryFacts.of(this.modelId);

  private readonly now = computed(() => this.clock.now() + this.serverClock.offsetMs());

  protected readonly isSelecting = computed(() => this.selection?.selecting() ?? false);

  protected readonly isSelected = computed(
    () => this.selection?.isSelected(this.modelId()) ?? false,
  );

  private readonly colours = computed(() => modelColours(this.model()));

  protected readonly dots = computed(() => this.colours().slice(0, MOST_DOTS));

  protected readonly moreColours = computed(() => this.colours().length - this.dots().length);

  protected readonly factsText = computed(() => {
    const given = this.line();

    if (given !== null) {
      return given;
    }

    const model = this.model();
    const hasNameTwin = this.store
      .models()
      .some((other) => other.id !== model.id && sameName(other.name, model.name));
    const text = factsLine(model, this.facts(), {
      nowMs: this.now(),
      context: this.context(),
      hasNameTwin,
    });
    const plates = this.large() ? platesSentence(this.facts()) : null;

    return plates ? `${text}. ${plates}` : text;
  });

  protected readonly status = computed(() =>
    statusLine(this.model(), this.facts(), {
      nowMs: this.now(),
      large: this.large(),
      showsGrams: this.context() === 'grams',
    }),
  );

  /** Only the large tile carries the warning here; the tiles that fit always do. */
  protected readonly warnings = computed(() => (this.large() ? planWarnings(this.facts()) : []));

  constructor() {
    effect((onCleanup) => {
      const modelId = this.modelId();

      onCleanup(untracked(() => this.libraryFacts.watch(modelId, this.element)));
    });
  }

  protected tick(range: boolean): void {
    const listed = this.listedIds() ?? this.store.models().map((model) => model.id);

    this.selection?.toggle(this.modelId(), listed, range);
  }

  protected pressStar(event: Event): void {
    // Not available: a press does nothing, the banner and the title say why (D0).
    if (this.connection.isOffline()) {
      return;
    }

    const model = this.model();
    const place = this.address?.place().kind ?? 'all';

    // The button, not the icon in it that may have been clicked.
    this.actions.setFavourite(model, !model.favourite, place, event.currentTarget as HTMLElement);
  }

  protected openMenu(origin?: HTMLElement): void {
    const anchor = origin ?? this.menuButton()?.nativeElement;

    if (anchor) {
      this.menu.open(this.model(), anchor, {
        place: this.address?.place().kind ?? 'all',
        selection: this.selection,
      });
    }
  }
}

function sameName(first: string, second: string): boolean {
  return first.toLocaleLowerCase('nl') === second.toLocaleLowerCase('nl');
}
