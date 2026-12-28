import { Component, computed, inject, input, linkedSignal, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { TypedApi } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { LocalDatePipe } from '../../../core/format/pipes';
import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import {
  LoadContent,
  LoadSkeleton,
  LoadState,
  SkeletonText,
  Status,
} from '../../../shared/ui/feedback';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { CERTAINTY_WORDS } from '../../../shared/ui/numbers/certainty';

interface ComparedPrint {
  attempt_id: string;
  name: string;
  ended_at: string | null;
  estimate_g: string;
  used_g: string;
  sources: ('measured' | 'manual')[];
  short_g: string;
}

interface EstimateRealityView {
  prints: ComparedPrint[];
  extra_percent: string;
  fixed_g: string;
  has_accepted_plan: boolean;
  difference_percent: number | null;
  enough_count: number | null;
  offered_percent: number | null;
  offered_enough_count: number | null;
  exceeds_limit: boolean;
}

// Use the generated ApiClient once the new read route is registered and generated.
type ComparisonApi = {
  '/api/v1/planner/estimate-reality': {
    get: {
      parameters: { query?: never; header?: never; path?: never };
      responses: { 200: { content: { 'application/json': EstimateRealityView } } };
    };
  };
};

/** D5 S15: the last eligible prints, compared with the saved spare filament settings. */
@Component({
  selector: 'app-estimate-reality',
  imports: [
    Button,
    LoadContent,
    LoadSkeleton,
    LoadState,
    LocalDatePipe,
    RouterLink,
    SkeletonText,
    Status,
  ],
  host: { class: 'block' },
  template: `
    <section class="panel col g12 p-4 sm:p-5" aria-labelledby="estimate-reality-title">
      <h3 class="t3" id="estimate-reality-title">Slicer and real use</h3>

      <app-load-state
        variant="part"
        [resource]="comparison"
        failedTitle="The comparison didn’t load"
        safeText="You can still use the settings above."
        what="Loading the filament comparison"
      >
        <ng-template appLoadSkeleton>
          <app-skeleton-text />
        </ng-template>

        <ng-template appLoadContent>
          @if (comparison.data(); as view) {
            <div class="col g8 items-start">
              @if (count() < 5) {
                <p class="b">Not enough to compare yet.</p>

                <p>
                  This needs 5 prints with weighed or typed grams, and you have {{ count() }}.
                  Prints saved with the slicer’s grams don’t count.
                </p>
              } @else if (view.exceeds_limit) {
                <p class="b">Some prints used far more than the slicer said.</p>

                <p>
                  No extra up to 50 % would have been enough. Check the grams of these
                  {{ count() }} prints first.
                </p>
              } @else {
                @if (difference(); as words) {
                  <p class="b">Your prints used {{ words }}.</p>
                }

                @if (view.enough_count !== null) {
                  <p>{{ coverage(view) }}</p>
                }

                @if (view.offered_percent !== null) {
                  @if (view.offered_percent < +view.extra_percent) {
                    <p>More filament then stays free for new plans.</p>
                  }

                  <button
                    appButton
                    kind="primary"
                    [unavailable]="locked() || offline() || comparison.refreshFailed()"
                    [reasonId]="offline() ? offlineReason : null"
                    [attr.aria-label]="
                      'Use ' + view.offered_percent + ' % as extra on top of the estimate'
                    "
                    (click)="use(view.offered_percent)"
                  >
                    Use {{ view.offered_percent }} %
                  </button>

                  <p class="s m">
                    Nothing changes until you save.
                    @if (view.has_accepted_plan) {
                      Your accepted plan keeps what it reserved.
                    }
                  </p>
                } @else if (count() < 10 && view.enough_count === count() - 1) {
                  <p>One print was short. That alone is no reason to change this.</p>
                } @else {
                  <p>You don’t need to change anything.</p>
                }
              }

              <p role="status" class="s" [class.sr]="!filledNote()">{{ filledNote() }}</p>

              @if (count() > 0) {
                <button
                  appButton
                  kind="quiet"
                  [attr.aria-expanded]="expanded()"
                  aria-controls="estimate-reality-prints"
                  (click)="expanded.set(!expanded())"
                >
                  {{ expanded() ? 'Hide' : 'Show' }} the
                  {{ count() === 1 ? 'print' : count() + ' prints' }}
                </button>

                <ul id="estimate-reality-prints" [hidden]="!expanded()" class="w-full">
                  @if (expanded()) {
                    @for (print of view.prints; track print.attempt_id) {
                      <li
                        class="grid gap-x-4 gap-y-2 border-t border-line py-3 sm:grid-cols-2 lg:grid-cols-[minmax(0,2fr)_1fr_1fr_1fr]"
                      >
                        <div class="min-w-0">
                          <a
                            class="b break-words underline"
                            [routerLink]="['/printer/prints', print.attempt_id]"
                          >
                            {{ print.name }}
                          </a>

                          <p class="s m">{{ print.ended_at | localDate }}</p>
                        </div>

                        <p>Slicer {{ amount(print.estimate_g, 'estimate') }}</p>

                        <p>
                          Used {{ amount(print.used_g, 'used') }}
                          <span class="s m block">{{ sources(print) }}</span>
                        </p>

                        @if (+print.short_g === 0) {
                          <app-status kind="ok" icon="check" words="Enough" />
                        } @else if (amount(print.short_g, 'short'); as shortage) {
                          <app-status kind="warn" icon="warn" [words]="shortage" />
                        }
                      </li>
                    }
                  }
                </ul>
              }
            </div>
          }
        </ng-template>
      </app-load-state>
    </section>
  `,
})
export class EstimateReality {
  readonly settingsVersion = input.required<number>();

  readonly typedExtra = input.required<number | null>();

  readonly locked = input(false);

  readonly extraChosen = output<number>();

  private readonly api = new TypedApi<ComparisonApi>();

  private readonly connection = inject(Connection);

  protected readonly offline = this.connection.isOffline;

  protected readonly offlineReason = OFFLINE_REASON_ID;

  protected readonly comparison = createResource({
    params: () => [this.settingsVersion(), this.connection.restored()],
    load: () => this.api.get('/api/v1/planner/estimate-reality'),
  });

  protected readonly expanded = signal(false);

  private readonly filled = linkedSignal<number, number | null>({
    source: this.settingsVersion,
    computation: () => null,
  });

  protected readonly filledNote = computed(() => {
    const filled = this.filled();
    return filled !== null && filled === this.typedExtra()
      ? `${filled} % is filled in, not saved yet.`
      : '';
  });

  protected readonly count = computed(() => this.comparison.data()?.prints.length ?? 0);

  protected readonly difference = computed(() => {
    const difference = this.comparison.data()?.difference_percent;

    if (difference === undefined || difference === null) {
      return null;
    }

    if (difference === 0) {
      return 'about what the slicer said';
    }

    const direction = difference > 0 ? 'more' : 'less';
    return `about ${Math.abs(difference)} % ${direction} than the slicer said`;
  });

  protected readonly amount = formatGramsAmount;

  protected coverage(view: EstimateRealityView): string {
    const settings = `${view.extra_percent} % and ${view.fixed_g} g`;
    const coverage = `${view.enough_count} of these ${view.prints.length} prints`;
    const offer =
      view.offered_percent === null
        ? ''
        : `, with ${view.offered_percent} % for ${view.offered_enough_count}`;

    return `With ${settings} you’d have had enough for ${coverage}${offer}.`;
  }

  protected sources(print: ComparedPrint): string {
    return print.sources
      .map((source) => CERTAINTY_WORDS[source === 'manual' ? 'entered' : 'measured'])
      .join(' and ');
  }

  protected use(percent: number | null): void {
    if (percent === null) {
      return;
    }

    this.filled.set(percent);
    this.extraChosen.emit(percent);
  }
}
