/**
 * One print for all its states; it changes in place (J9, J39, J41). `/change` opens the form over
 * it.
 */
import { DOCUMENT } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import type { UndoRef } from '../../../core/api/quick-contracts';
import { QuickPrintActions } from '../../../shared/prints/result-form/quick-print-actions';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { DemoState } from '../../../core/demo/demo-state';
import { formatTime } from '../../../core/format/instant';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { PageChrome } from '../../../core/shell/page-chrome';
import { PrintPhoto } from '../../../shared/prints/print-photo';
import { plannedName, plannedSpools } from '../../../shared/prints/result-form/planned-words';
import { Merged, SamePrintQuestion } from '../../../shared/prints/result-form/same-print-question';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import { LoadContent, LoadSkeleton, LoadState, Status } from '../../../shared/ui/feedback';
import { FilamentDot } from '../../../shared/ui/filament/filament-dot';
import { Icon } from '../../../shared/ui/icon/icon';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { TimeText } from '../../../shared/ui/numbers/time-text';
import { formatWhen } from '../../../shared/ui/numbers/times';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { injectSourceNow } from '../../planner/plates/source-now';
import { ModelLinkCard } from '../link/model-link-card';
import { finishText } from '../live/print-headline';
import { printerLinks } from '../printer-links';
import { ask } from './ask-dialog';
import {
  costText,
  donePreview,
  filamentRows,
  isConfirmed,
  openLinesButton,
  printTime,
  removeText,
  timeNote,
  wasteText,
} from './print-detail-words';
import { planRows } from './plan-then-words';
import { PrintForms } from './print-forms';
import {
  ResultWords,
  attemptName,
  dayText,
  goodParts,
  reportedWords,
  resultWords,
} from './print-words';
import { lanePieces, timelineRows } from './timeline';

const STRETCH_STEP = 24;

const WHILE_RUNNING_MS = 5_000;

const FITS: Record<string, string> = {
  fit_confirmed: 'Fits',
  poor_fit: 'Doesn’t fit',
};

@Component({
  selector: 'app-print-page',
  imports: [
    QuickPrintActions,
    DemoMark,
    FilamentDot,
    Icon,
    LoadContent,
    LoadSkeleton,
    LoadState,
    ModelLinkCard,
    PrintPhoto,
    RouterLink,
    SamePrintQuestion,
    Status,
    TimeText,
  ],
  host: { class: 'col g24' },
  template: `
    <app-load-state
      [resource]="page"
      failedTitle="This print didn’t load"
      safeText="Nothing is lost."
      what="Loading the print"
    >
      <ng-template appLoadSkeleton>
        <div class="col g12" aria-hidden="true">
          <div class="skel h-24"></div>
          <div class="skel h-40"></div>
        </div>
      </ng-template>

      <ng-template appLoadContent>
        @if (page.data(); as data) {
          <div class="col g32">
            <div class="row g16 wrap">
              @if (data.picture === 'photo') {
                <app-print-photo
                  class="h-24 w-36"
                  [attemptId]="data.attempt.id"
                  [version]="data.attempt.version"
                  [showFallback]="!confirmed()"
                />
              } @else if (data.picture === 'camera') {
                <img
                  class="h-24 w-36 rounded-lg object-cover"
                  [src]="'/api/v1/printer/attempts/' + data.attempt.id + '/camera-picture'"
                  alt="Last camera picture"
                />
              }

              <div class="col g4 grow">
                <h1 class="t1" tabindex="-1">{{ name() }}</h1>
                <app-demo-mark [demo]="data.attempt.is_demo" />
                <app-status [kind]="said().kind" [icon]="said().icon" [words]="saidText()" />
                <p class="m">{{ dayLine() }}</p>
              </div>

              @if (!data.attempt.removed_at) {
                <button
                  type="button"
                  class="btn icon"
                  aria-haspopup="menu"
                  [attr.aria-label]="'More for ' + name()"
                  (click)="more($event)"
                >
                  <app-icon name="more" />
                </button>

                @if (undoRef(); as undo) {
                  <button type="button" class="btn min-h-11" (click)="undoPrint(undo)">
                    {{ undo.kind === 'batch' ? 'Undo group' : 'Undo' }}
                  </button>
                }
                @if (isLive()) {
                  <a class="btn pri" [routerLink]="links.printer">Watch it live</a>
                  <button type="button" class="btn min-h-11" (click)="openForm('confirm', $event)">
                    Report a result
                  </button>
                } @else if (isRunning()) {
                  <app-quick-print-actions
                    [input]="{
                      use: 'confirm',
                      printId: data.attempt.id,
                      version: data.attempt.version,
                      basis: previewBasis(),
                    }"
                    [preview]="donePreview(data)"
                    (changed)="reload()"
                  />
                } @else if (mainButton(); as words) {
                  <button type="button" class="btn pri" (click)="openForm('confirm', $event)">
                    {{ words }}
                  </button>
                }
              }
            </div>

            @if (data.attempt.removed_at) {
              <div class="panel col g8 p-4">
                <p class="t2">You removed this print on {{ removedOn() }}</p>
                <p class="m">It counts nowhere. The history of your actions keeps it.</p>

                <button
                  type="button"
                  class="btn self-start"
                  [attr.aria-disabled]="offline() || isBusy() || null"
                  (click)="putBack()"
                >
                  Put it back
                </button>
              </div>
            }

            @if (data.attempt.waiting_because === 'same_print') {
              <p class="note warn">Not counted yet, maybe the same as another print</p>
            }

            @if (!data.attempt.removed_at && facts.data()?.same_print; as question) {
              <app-same-print-question
                [question]="question"
                [attempt]="data.attempt"
                [name]="name()"
                [error]="null"
                [mayMerge]="mayMerge"
                (keptApart)="reload()"
                (merged)="showMerged($event)"
              />
            }

            <div class="grid gap-8 lg:grid-cols-[minmax(0,1fr)_20rem]">
              <div class="col g32 min-w-0">
                @if (data.attempt.origin === 'observed') {
                  <section class="col g12">
                    <h2 class="t2">{{ isLive() ? 'What was seen so far' : 'What was seen' }}</h2>

                    @if (lanes(); as lanes) {
                      <div class="col g8">
                        <p class="s m">
                          {{ lanes.from }} to {{ lanes.to }} · Hatched areas were not observed
                        </p>
                        @for (lane of lanes.tracks; track lane.label) {
                          <div class="row g8">
                            <span class="s b w-16">{{ lane.label }}</span>

                            <span
                              class="flex h-7 min-w-0 grow gap-0.5 overflow-hidden"
                              aria-hidden="true"
                            >
                              @for (piece of lane.pieces; track $index) {
                                <span
                                  class="min-w-1 basis-0 rounded-s"
                                  [class]="
                                    piece.isGap ? 'hatch border border-line-strong' : 'bg-ink'
                                  "
                                  [style.flex-grow]="piece.widthPct"
                                ></span>
                              }
                            </span>
                          </div>
                        }
                      </div>
                    }

                    <table class="t panel">
                      <thead>
                        <tr>
                          <th scope="col">Time</th>
                          <th scope="col">What happened</th>
                          <th scope="col" class="max-md:hidden">Seen by</th>
                        </tr>
                      </thead>

                      <tbody>
                        @for (row of rows(); track $index) {
                          <tr>
                            <td>{{ row.time }}</td>
                            <td [class.m]="row.isGap">{{ row.what }}</td>
                            <td class="max-md:hidden">{{ row.by }}</td>
                          </tr>
                        }
                      </tbody>
                    </table>

                    @if (timeline.problem()) {
                      <p class="st bad" role="alert">The timeline didn’t load</p>
                      <button type="button" class="btn sm self-start" (click)="timeline.reload()">
                        Try again
                      </button>
                    } @else if ((timeline.data()?.total ?? 0) > stretchesShown()) {
                      <button type="button" class="btn sm self-start" (click)="showMoreRows()">
                        Show 24 more
                      </button>
                    }
                  </section>
                }

                @if (!isRunning()) {
                  <section class="col g12">
                    <div class="row sp">
                      <h2 class="t2">Your result</h2>

                      @if (confirmed() && !data.attempt.removed_at) {
                        <button type="button" class="btn sm" (click)="openForm('change', $event)">
                          <app-icon name="edit" />
                          Change
                        </button>
                      }
                    </div>

                    @if (!confirmed() && data.attempt.removed_at) {
                      <p class="m">It wasn’t confirmed.</p>
                    } @else if (!confirmed()) {
                      <p class="note">Not confirmed yet</p>
                    } @else {
                      <dl class="col g4">
                        @for (fact of resultFacts(); track $index) {
                          <div class="row g16">
                            <dt class="m w-36 flex-none">{{ fact.label }}</dt>
                            <dd>{{ fact.value }}</dd>
                          </div>
                        }
                      </dl>

                      @if (data.attempt.has_photo) {
                        <app-print-photo
                          class="w-full max-w-xs"
                          [attemptId]="data.attempt.id"
                          [version]="data.attempt.version"
                        />
                      }
                    }
                  </section>
                }

                <section class="col g12">
                  <h2 class="t2">Filament used</h2>

                  @if (isRunning()) {
                    <p>Unknown. Still printing.</p>
                  } @else if (facts.problem() && !facts.data()) {
                    <p class="st bad" role="alert">The filament didn’t load</p>
                    <button type="button" class="btn sm self-start" (click)="facts.reload()">
                      Try again
                    </button>
                  } @else if (!facts.data()) {
                    <p class="s m" role="status">Loading</p>
                  } @else {
                    <ul class="panel">
                      @for (row of filament(); track $index) {
                        <li
                          class="border-line flex flex-wrap items-center gap-x-6 gap-y-1 border-b p-4 last:border-b-0"
                        >
                          <span class="row g8 min-w-40 flex-1">
                            <app-filament-dot [colour]="row.colour" />
                            <span
                              ><b>{{ row.spool }}</b
                              >&ngsp;<span class="m">{{ row.code }}</span></span
                            >
                          </span>

                          <span class="s m">Slot {{ row.slot }}</span>
                          <span class="s m">Before {{ row.before }}</span>
                          @if (
                            confirmed() &&
                            !data.attempt.removed_at &&
                            data.attempt.origin !== 'imported'
                          ) {
                            <button
                              type="button"
                              class="btn min-h-11"
                              [attr.aria-label]="'Change ' + row.used + ' on ' + row.spool"
                              (click)="openForm('change', $event, $index)"
                            >
                              {{ row.used }}
                            </button>
                          } @else {
                            <b>{{ row.used }}</b>
                          }
                          <span class="s">{{ row.how }}</span>

                          @if (row.cost) {
                            <span class="s m">{{ row.cost }}</span>
                          }
                        </li>
                      } @empty {
                        <li class="m p-4">No filament noted.</li>
                      }
                    </ul>
                  }

                  @if (waste(); as waste) {
                    <div class="note warn">
                      <p>
                        <b class="block">Colour-change waste probably not included</b>
                        {{ waste }}
                      </p>
                    </div>
                  }

                  @if (cost(); as cost) {
                    <p class="s m">{{ cost }}</p>
                  }
                </section>
              </div>

              <div class="col g24">
                <section class="col g4">
                  <h2 class="t2">Print time</h2>
                  <p class="t2">{{ length() }}</p>

                  @if (data.attempt.origin === 'manual' && data.attempt.started_at) {
                    <p class="s m">
                      Started
                      <app-time
                        [value]="data.attempt.started_at"
                        [demo]="data.attempt.is_demo"
                        timeStyle="moment"
                        withTime
                      />
                    </p>
                  }

                  @if (note(); as note) {
                    <p class="s m">{{ note }}</p>
                  }
                </section>

                @if (!data.attempt.removed_at) {
                  <app-model-link-card [print]="data.attempt" (changed)="reload()" />
                }

                @if (data.planned; as planned) {
                  <section class="col g8">
                    <h2 class="t2">In your plan</h2>
                    <p class="b">{{ plannedName(planned) }}</p>

                    @for (line of plannedSpools(planned); track $index) {
                      <p class="s m">{{ line }}</p>
                    }
                  </section>
                }

                @if (planThen(); as then) {
                  <section class="col g8">
                    <h2 class="t2">
                      {{ isRunning() ? 'Your plan now' : 'Your plan at that time' }}
                    </h2>

                    @for (plan of then; track plan.plan_id) {
                      <p>{{ plan.text }}</p>
                      <app-demo-mark [demo]="plan.is_demo" />
                      <a class="link s self-start" [routerLink]="plan.link">{{ plan.linkWords }}</a>
                    }
                  </section>
                }

                @if (data.slots_at_start.length) {
                  <section class="col g8">
                    <h2 class="t2">
                      {{ isRunning() ? 'Your spools now' : 'Your spools at that time' }}
                    </h2>

                    <dl class="col g4">
                      @for (slot of slots(); track slot.channel) {
                        <div class="row g16">
                          <dt class="m w-16 flex-none">Slot {{ slot.channel }}</dt>
                          <dd>{{ slot.text }}</dd>
                        </div>
                      }
                    </dl>
                  </section>
                }
              </div>
            </div>
          </div>
        }
      </ng-template>
    </app-load-state>
  `,
})
export class PrintPage {
  private readonly api = inject(ApiClient);

  private readonly route = inject(ActivatedRoute);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly actions = inject(SaveActions);

  private readonly messages = inject(SavedMessages);

  private readonly forms = inject(PrintForms);

  private readonly connection = inject(Connection);

  private readonly demo = inject(DemoState);

  private readonly planNow = injectSourceNow();

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly links = printerLinks;

  protected readonly donePreview = donePreview;

  protected readonly offline = computed(() => this.connection.isOffline());

  private readonly id = toSignal(this.route.paramMap.pipe(map((params) => params.get('id')!)), {
    requireSync: true,
  });

  protected readonly isBusy = signal(false);

  private isGone = false;

  protected readonly stretchesShown = signal(STRETCH_STEP);

  protected readonly page = createResource({
    params: () => this.id(),
    load: (attempt_id) =>
      this.api.get('/api/v1/printer/prints/{attempt_id}', { path: { attempt_id } }),
  });

  protected readonly previewBasis = computed(() => {
    const page = this.page.data();
    return page && 'basis' in page && typeof page.basis === 'string' ? page.basis : undefined;
  });

  protected readonly isRunning = computed(() => this.page.data()?.attempt.state === 'running');

  /** Running as the printer reports it, not a print the owner logged. */
  protected readonly isLive = computed(
    () => this.isRunning() && this.page.data()?.attempt.origin === 'observed',
  );

  protected readonly facts = createResource({
    params: () => {
      const attempt = this.page.data()?.attempt;

      return attempt && attempt.state !== 'running'
        ? { attempt_id: attempt.id, version: attempt.version }
        : undefined;
    },
    load: ({ attempt_id }) =>
      this.api.get('/api/v1/printer/attempts/{attempt_id}/form', { path: { attempt_id } }),
    keepPrevious: true,
  });

  protected readonly timeline = createResource({
    params: () => {
      const attempt = this.page.data()?.attempt;

      return attempt?.origin === 'observed'
        ? { attempt_id: attempt.id, limit: this.stretchesShown() }
        : undefined;
    },
    load: ({ attempt_id, limit }) =>
      this.api.get('/api/v1/printer/attempts/{attempt_id}/timeline', {
        path: { attempt_id },
        query: { limit },
      }),
    keepPrevious: true,
  });

  constructor() {
    const document = inject(DOCUMENT);
    const chrome = inject(PageChrome);

    inject(DestroyRef).onDestroy(() => (this.isGone = true));
    keepFresh(this.page);
    chrome.describe(() => (this.page.data() ? { title: this.name() } : {}));

    const timer = setInterval(() => {
      if (this.isRunning() && !this.page.busy() && document.visibilityState !== 'hidden') {
        this.page.reload();
        this.timeline.reload();
      }
    }, WHILE_RUNNING_MS);

    inject(DestroyRef).onDestroy(() => clearInterval(timer));

    effect(() => {
      const saved = this.messages.lastSaved();

      if (saved) {
        untracked(() => {
          const page = this.page.data();

          if (page?.attempt.id === saved.id && page.attempt.version < saved.version) {
            // The refresh brings the new slot snapshot when the print stops running.
            if ((page.attempt.state === 'running') === (saved.state === 'running')) {
              this.page.change((current) => ({ ...current, attempt: saved }));
            }
            this.page.reload();
          }
        });
      }
    });

    effect(() => {
      const changes = this.forms.closed() + this.messages.revision();

      if (changes) {
        untracked(() => this.reload());
      }
    });

    // The old address of a merged print goes to the one that stays.
    effect(() => {
      const found = this.page.data()?.attempt.id;

      if (found && !this.page.outdated() && found !== untracked(this.id)) {
        void this.router.navigateByUrl(printerLinks.print(found), { replaceUrl: true });
      }
    });

    if (this.route.snapshot.routeConfig?.path?.endsWith('/change')) {
      this.openChangeWhenLoaded();
    }
  }

  private openChangeWhenLoaded(): void {
    let isOpened = false;
    const opening = effect(() => {
      const data = this.page.data();

      if (!data || isOpened) {
        return;
      }

      isOpened = true;
      untracked(() => void this.openChange(data.attempt.id, data.attempt.state, isConfirmed(data)));
      opening.destroy();
    });
  }

  private async openChange(printId: string, state: string, confirmed: boolean): Promise<void> {
    if (state !== 'running') {
      await new Promise<void>((resolve) =>
        afterNextRender(() => resolve(), { injector: this.injector }),
      );

      const origin = this.element.querySelector<HTMLElement>('h1') ?? this.element;

      await this.forms.open({ use: confirmed ? 'change' : 'confirm', printId }, origin);
    }

    if (this.router.url.startsWith(printerLinks.changePrint(printId))) {
      await this.router.navigateByUrl(printerLinks.print(printId), { replaceUrl: true });
    }
  }

  private readonly injector = inject(Injector);

  protected reload(): void {
    this.page.reload();
    this.facts.reload();
    this.timeline.reload();
  }

  protected readonly name = computed(() => {
    const data = this.page.data();

    return data ? (data.model_name ?? attemptName(data.attempt)) : 'Print';
  });

  protected readonly undoRef = computed(() => {
    const attempt = this.page.data()?.attempt as { undo?: UndoRef | null } | undefined;
    return attempt?.undo ?? null;
  });

  protected undoPrint(ref: UndoRef): void {
    void this.messages.undo(ref.kind === 'batch' ? 'the accepted estimates' : this.name(), ref.id);
  }

  protected readonly confirmed = computed(() => {
    const data = this.page.data();

    return !!data && isConfirmed(data);
  });

  protected readonly said = computed<ResultWords>(() => {
    const { state, end } = this.page.data()!.attempt;

    return end === 'not_known'
      ? { kind: 'none', icon: 'q', words: 'Status unknown' }
      : reportedWords(state);
  });

  protected readonly saidText = computed(() => {
    const data = this.page.data()!;
    const { attempt, progress_pct: progress } = data;

    if (attempt.origin !== 'observed') {
      return attempt.state === 'running' ? 'Printing, entered by you' : 'Entered by you';
    }

    const percent = progress === null ? null : `${Math.round(progress)} %`;

    if (attempt.state === 'running') {
      // Contact was lost: nobody knows whether it still prints.
      if (attempt.end === 'not_known') {
        return percent ? `Status unknown, last known ${percent}` : 'Status unknown';
      }

      const done = data.finish_at ? `. Done about ${finishText(data.finish_at, Date.now())}` : '';

      return `${percent ? `Printing, ${percent}` : 'Printing'}${done}`;
    }

    const at = percent && attempt.state !== 'succeeded' ? ` at ${percent}` : '';

    return `${this.said().words}${at}, reported by the printer`;
  });

  protected readonly dayLine = computed(() => {
    const { end, attempt } = this.page.data()!;

    return dayText(end.ended_by ?? attempt.started_at);
  });

  protected readonly removedOn = computed(() =>
    dayText(this.page.data()?.attempt.removed_at ?? null),
  );

  protected readonly filament = computed(() => filamentRows(this.page.data()!, this.facts.data()));

  protected readonly waste = computed(() => wasteText(this.page.data()!, this.facts.data()));

  protected readonly cost = computed(() => costText(this.page.data()!));

  protected readonly length = computed(() => printTime(this.page.data()!));

  protected readonly note = computed(() => timeNote(this.page.data()!));

  protected readonly rows = computed(() => {
    const list = this.timeline.data();
    const hasAll = !!list && list.items.length >= list.total;

    return timelineRows(this.page.data()!, list?.items ?? [], hasAll);
  });

  /** Only with every stretch loaded: a gap that isn't loaded would look observed. */
  protected readonly lanes = computed(() => {
    const data = this.page.data()!;
    const list = this.timeline.data();

    if (!list || list.items.length < list.total) {
      return null;
    }

    const tracks = [
      { label: 'Status', pieces: lanePieces(data, list.items, 'status') },
      { label: 'Camera', pieces: lanePieces(data, list.items, 'camera') },
    ];

    return tracks[0].pieces.length
      ? {
          from: formatTime(data.attempt.started_at),
          to: formatTime(data.attempt.ended_by ?? data.last_seen_at),
          tracks,
        }
      : null;
  });

  protected readonly plannedName = plannedName;

  protected readonly plannedSpools = plannedSpools;

  /** The plan at the start, and one accepted during the print. Null: the server names none. */
  protected readonly planThen = computed(() => {
    const { plans } = this.page.data()!;
    const found = planRows(plans, this.isRunning(), this.planNow(), this.demo.usesFullDates());

    return found.length ? found : null;
  });

  protected readonly slots = computed(() =>
    this.page.data()!.slots_at_start.map((slot) => {
      const amount = formatGramsAmount(slot.net_g);
      const text = slot.spool
        ? `${slot.spool.label} ${slot.spool.code ?? ''}${amount ? `, ${amount}` : ''}`
        : slot.content === 'empty'
          ? 'Empty'
          : 'Unknown';

      return { channel: slot.channel, text };
    }),
  );

  protected readonly resultFacts = computed(() => {
    const data = this.page.data()!;
    const { attempt } = data;
    const result = resultWords({
      result: attempt.owner_result,
      ...goodParts(attempt.contents),
      doesNotFit: false,
    });
    const facts = [{ label: 'Result', value: result?.words ?? 'Unknown' }];

    if (attempt.origin === 'observed') {
      facts.push({ label: 'Printer said', value: this.said().words });
    }

    for (const one of attempt.contents) {
      const count = one.good === null ? 'Unknown' : `${one.good} of ${one.copies} good`;
      const fit = one.fit ? `, ${FITS[one.fit] ?? 'fit not sure yet'}` : '';

      facts.push({ label: one.part_name ?? one.model_name ?? 'Part', value: `${count}${fit}` });
    }

    const isBad = ['failed', 'cancelled', 'partly_good'].includes(attempt.owner_result ?? '');
    const at = attempt.confirmed_at;

    facts.push(
      { label: isBad ? 'What went wrong' : 'Note', value: attempt.notes ?? 'Not entered' },
      { label: 'Photo', value: attempt.has_photo ? 'Added' : 'None' },
      { label: 'Confirmed', value: formatWhen(at, Date.now())?.full ?? 'Unknown' },
    );

    return facts;
  });

  protected readonly mainButton = computed(() => {
    const data = this.page.data()!;

    if (!isConfirmed(data)) {
      return 'Confirm print';
    }

    return data.attempt.settlement_complete ? null : openLinesButton(data, this.filament());
  });

  protected openForm(use: 'confirm' | 'change', event: Event, line?: number): void {
    const printId = this.page.data()!.attempt.id;
    const focus = line == null ? {} : { focus: 'grams' as const, focusLine: line };
    void this.forms.open({ use, printId, ...focus }, event.currentTarget as HTMLElement);
  }

  /** The page has nothing typed that a merge would lose. */
  protected readonly mayMerge = () => Promise.resolve(true);

  protected async showMerged({ printId, runs }: Merged): Promise<void> {
    if (printId !== this.id()) {
      await this.router.navigateByUrl(printerLinks.print(printId), { replaceUrl: true });
    }

    this.reload();

    if (runs === 'no') {
      const origin = this.element.querySelector<HTMLElement>('h1') ?? this.element;

      await this.forms.open({ use: 'confirm', printId }, origin);
    }
  }

  protected showMoreRows(): void {
    this.stretchesShown.update((shown) => shown + STRETCH_STEP);
  }

  protected more(event: Event): void {
    const data = this.page.data()!;
    const origin = event.currentTarget as HTMLElement;
    const printId = data.attempt.id;
    const open = (use: 'confirm' | 'change') => () =>
      void this.forms.open({ use, printId }, origin);
    const entries: MenuEntry[] = [];

    if (!this.isLive()) {
      entries.push(
        isConfirmed(data) || this.isRunning()
          ? { text: 'Change this print', icon: 'edit', run: open('change') }
          : { text: 'Confirm print', icon: 'check', run: open('confirm') },
      );
    }

    const origins: Record<string, string> = {
      observed: 'Not possible, the printer reported it',
      imported: 'Only prints you logged by hand',
    };

    entries.push({
      text: 'Remove from history',
      icon: 'x',
      unavailable:
        origins[data.attempt.origin] ??
        (this.offline() || this.isBusy() ? 'Not possible right now' : undefined),
      run: () => void this.remove(origin),
    });

    openMenu(this.surfaces, { title: `More for ${this.name()}`, origin, entries });
  }

  private async remove(origin: HTMLElement): Promise<void> {
    const data = this.page.data()!;
    const { id, version } = data.attempt;
    const name = this.name();
    const isSure = await ask(
      this.surfaces,
      {
        title: `Remove ${name}?`,
        text: removeText(data),
        keep: 'Keep print',
        go: 'Remove print',
      },
      origin,
    );

    if (!isSure) {
      return;
    }

    await this.sendRemoval(id, version, name);
  }

  private async sendRemoval(id: string, version: number, name: string): Promise<void> {
    if (this.isBusy()) {
      return;
    }

    this.isBusy.set(true);

    await this.actions.run<{ undo_id?: string | null }>({
      doing: `removing ${name}`,
      notDone: `${name} isn’t removed.`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/attempts/{attempt_id}/remove', {
          path: { attempt_id: id },
          body: { version },
          idempotencyKey,
        }),
      readStored: (result) =>
        of({ undo_id: (result as unknown as { undo_id?: string } | null)?.undo_id ?? null }),
      refusedAction: { label: 'Try again', run: () => void this.sendRemoval(id, version, name) },
      done: (view) => {
        this.isBusy.set(false);
        this.messages.withUndo(`${name} removed`, name, view?.undo_id ?? null);

        // A late answer moves nobody who has left this print.
        if (!this.isGone && this.id() === id) {
          void this.router.navigateByUrl(printerLinks.prints);
        }
      },
      refused: () => {
        this.isBusy.set(false);
        this.reload();
      },
    });
  }

  protected async putBack(): Promise<void> {
    const data = this.page.data()!;
    const { id, version } = data.attempt;
    const name = this.name();

    if (this.offline() || this.isBusy()) {
      return;
    }

    this.isBusy.set(true);

    await this.actions.run({
      doing: `putting ${name} back`,
      notDone: `${name} isn’t put back.`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/attempts/{attempt_id}/put-back', {
          path: { attempt_id: id },
          body: { version },
          idempotencyKey,
        }),
      refusedAction: { label: 'Try again', run: () => void this.putBack() },
      done: () => {
        this.isBusy.set(false);
        this.reload();

        return { text: 'Put back' };
      },
      refused: () => {
        this.isBusy.set(false);
        this.reload();
      },
    });
  }
}
