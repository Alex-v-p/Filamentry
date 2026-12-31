/** One clear match, shown large with why it matches: boards A3 and A5. */
import { Component, ElementRef, computed, effect, inject, input, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Clock } from '../../../core/format/clock';
import { DISPLAY_TIME_ZONE, parseInstant } from '../../../core/format/instant';
import { ServerClock } from '../../../core/format/server-clock';
import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Status } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { LibraryFacts } from '../data/library-facts';
import { libraryLinks, printOffer } from '../data/library-links';
import type { ModelSummary } from '../data/library-types';
import { ModelActions } from '../tiles/model-actions';
import { ModelPreview } from '../tiles/model-preview';
import { statusLine } from '../tiles/status-line';
import { MarkedText } from '../tiles/marked-text';
import { avoidText, lastPrintText, whyItMatches } from './match-rows';

const usedGrams = (grams: string | null) => formatGramsAmount(grams, 'used');

@Component({
  selector: 'app-large-match',
  imports: [DemoMark, Icon, MarkedText, ModelPreview, RouterLink, Status],
  templateUrl: './large-match.html',
  host: { class: 'block' },
})
export class LargeMatch {
  readonly model = input.required<ModelSummary>();

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  protected readonly offlineReasonId = OFFLINE_REASON_ID;

  protected readonly offlineReason = 'Needs a connection';

  private readonly actions = inject(ModelActions);

  private readonly libraryFacts = inject(LibraryFacts);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  private readonly modelId = computed(() => this.model().id);

  private readonly facts = this.libraryFacts.of(this.modelId);

  protected readonly link = computed(() => libraryLinks.model(this.model().id));

  protected readonly print = computed(() => printOffer(this.model()));

  /** `"Apartment, own design"` */
  protected readonly belongs = computed(() => {
    const { collections, source_kind } = this.model();
    const names = collections.map((collection) => collection.name);

    return [...names, ...(source_kind === 'own_design' ? ['own design'] : [])].join(', ');
  });

  protected readonly status = computed(() => {
    const model = this.model();
    const [inUse, ...others] = model.standing.in_use;

    if (others.length === 0 && inUse?.fit === 'fit_confirmed' && inUse.revision_label) {
      return {
        kind: 'ok' as const,
        icon: 'check' as const,
        words: `Revision ${inUse.revision_label} fits. Use this one.`,
      };
    }

    const nowMs = this.clock.now() + this.serverClock.offsetMs();

    return statusLine(model, this.facts(), { nowMs });
  });

  protected readonly why = computed(() => whyItMatches(this.model().reasons));

  protected readonly lastPrint = computed(() => lastPrintText(this.model(), formatDay, usedGrams));

  protected readonly avoid = computed(() => avoidText(this.model()));

  constructor() {
    effect((onCleanup) => {
      const modelId = this.modelId();

      onCleanup(untracked(() => this.libraryFacts.watch(modelId, this.element)));
    });
  }

  protected toggleStar(event: Event): void {
    const model = this.model();

    this.actions.setFavourite(model, !model.favourite, 'all', event.currentTarget as HTMLElement);
  }
}

const DAY = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  day: 'numeric',
  month: 'long',
});

function formatDay(instant: string): string {
  return DAY.format(parseInstant(instant)!);
}
