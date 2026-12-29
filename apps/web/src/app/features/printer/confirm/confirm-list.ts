/** Prints to confirm, in two groups (D6, "Prints to confirm"). */
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import {
  EmptyState,
  LoadContent,
  LoadEmpty,
  LoadSkeleton,
  LoadState,
  Status,
} from '../../../shared/ui/feedback';
import { FilamentDot } from '../../../shared/ui/filament/filament-dot';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { TimeText } from '../../../shared/ui/numbers/time-text';
import { Surfaces, keepFocusNear } from '../../../shared/ui/surface';
import { printerLinks } from '../printer-links';
import { ask } from '../prints/ask-dialog';
import { PrintForms } from '../prints/print-forms';
import { attemptName, reportedWords } from '../prints/print-words';
import {
  Waiting,
  acceptSentence,
  acceptWords,
  asksForGrams,
  grams,
  reasonText,
  wasteWarning,
} from './waiting-words';

type Accepted = components['schemas']['AcceptEstimatesResult'];

const STEP = 24;

const NAMES_ASKED = 5;

interface Row {
  id: string;

  name: string;

  parts: string;

  isDemo: boolean;

  ended: string | null;
  endSeen: boolean;

  said: ReturnType<typeof reportedWords>;

  isByHand: boolean;

  spools: { label: string; code: string | null; colour: string | null }[];

  used: string;

  under: string;

  waste: string | null;

  button: string;
}

function rowOf(print: Waiting): Row {
  const { attempt, reason } = print;
  const hasEstimate = reason === null;
  const isMeasured = print.lines.every((line) => line.origin === 'measured');
  const amounts = print.lines.map((line) => {
    const amount = grams(line.suggested_g);

    return print.lines.length > 1 ? `${amount} ${line.spool?.label ?? 'Unknown'}` : amount;
  });

  return {
    id: attempt.id,
    name: attemptName(attempt),
    parts: attempt.contents
      .map((content) => content.part_name)
      .filter(Boolean)
      .join(', '),
    isDemo: attempt.is_demo,
    ended: attempt.ended_by,
    endSeen: attempt.end_seen,
    said: reportedWords(attempt.state),
    isByHand: attempt.origin !== 'observed',
    spools: print.lines.map((line) => ({
      label: line.spool?.label ?? 'Unknown spool',
      code: line.spool?.code ?? null,
      colour: line.spool?.colour_hex ?? null,
    })),
    // Grams are shown only with where they come from; without that they are unknown.
    used: hasEstimate ? amounts.join(', ') : 'Unknown',
    under: hasEstimate
      ? isMeasured
        ? 'Measured'
        : 'Estimated by the slicer'
      : reasonText(reason, print),
    waste: hasEstimate ? wasteWarning(print) : null,
    button: reason !== null && asksForGrams(reason) ? 'Enter grams' : 'Confirm',
  };
}

@Component({
  selector: 'app-confirm-list',
  imports: [
    DemoMark,
    TimeText,
    EmptyState,
    FilamentDot,
    Icon,
    LoadContent,
    LoadEmpty,
    LoadSkeleton,
    LoadState,
    RouterLink,
    Status,
  ],
  host: { class: 'col g32' },
  template: `
    <div class="row g12 wrap">
      <div class="grow">
        <h1 class="t1" tabindex="-1">{{ heading() }}</h1>
        <p class="m">
          Filament is only taken off a spool when you confirm. Until then it stays reserved.
        </p>
      </div>

      <a class="btn" [routerLink]="links.prints">All prints</a>

      <button
        type="button"
        class="btn"
        [attr.aria-disabled]="offline() || null"
        (click)="log($event)"
      >
        <app-icon name="plus" />
        Log a print
      </button>
    </div>

    <app-load-state
      [resource]="list"
      failedTitle="Your prints didn’t load"
      safeText="Nothing is lost."
      what="Loading the prints to confirm"
    >
      <ng-template appLoadSkeleton>
        <div class="col g12" aria-hidden="true">
          <div class="skel h-16"></div>
          <div class="skel h-16"></div>
        </div>
      </ng-template>

      <ng-template appLoadEmpty>
        <app-empty-state heading="Nothing to confirm" text="Every print is settled." />
      </ng-template>

      <ng-template appLoadContent>
        <div class="col g32">
          @for (group of groups(); track group.title) {
            <section class="col g12">
              <h2 class="t2">{{ group.title }}</h2>

              <ul class="panel">
                @for (row of group.rows.slice(0, group.shown); track row.id) {
                  <li
                    class="border-line flex flex-wrap items-center gap-x-6 gap-y-2 border-b p-4 last:border-b-0"
                    data-row
                  >
                    <span class="min-w-48 flex-1">
                      <a class="link" [routerLink]="links.print(row.id)">{{ row.name }}</a>
                      <app-demo-mark class="ml-2" [demo]="row.isDemo" />

                      @if (row.parts) {
                        <span class="s m block">{{ row.parts }}</span>
                      }
                    </span>

                    <span class="w-32">
                      @if (row.ended && !row.endSeen) {
                        {{ 'Before ' }}
                      }
                      <app-time
                        [value]="row.ended"
                        [demo]="row.isDemo"
                        timeStyle="moment"
                        withTime
                        [capital]="row.endSeen"
                      />
                    </span>

                    <span class="w-32">
                      <app-status
                        [kind]="row.said.kind"
                        [icon]="row.said.icon"
                        [words]="row.said.words"
                      />

                      @if (row.isByHand) {
                        <span class="s m block">Entered by you</span>
                      }
                    </span>

                    <span class="col g4 w-40">
                      @for (spool of row.spools; track $index) {
                        <span class="row g8">
                          <app-filament-dot [colour]="spool.colour" />
                          <span
                            >{{ spool.label }} <span class="m">{{ spool.code }}</span></span
                          >
                        </span>
                      }
                    </span>

                    <span class="r w-48">
                      <b class="block">{{ row.used }}</b>
                      <span class="s m">{{ row.under }}</span>

                      @if (row.waste) {
                        <span class="s m block">{{ row.waste }}</span>
                      }
                    </span>

                    <button
                      type="button"
                      class="btn sm"
                      [attr.aria-label]="row.button + ' ' + row.name"
                      [attr.aria-disabled]="offline() || null"
                      (click)="confirm(row.id, $event)"
                    >
                      {{ row.button }}
                    </button>
                  </li>
                }
              </ul>

              @if (group.rows.length > group.shown) {
                <button type="button" class="btn sm self-center" (click)="showMore(group.title)">
                  Show {{ step }} more
                </button>
              }

              @if (group.isEstimated) {
                <div class="row g16 wrap">
                  <div class="s m grow">
                    <p>{{ sentence() }}</p>
                    <p>
                      You can still change each one later, and say if the parts fit. Accepting
                      counts every part as good and leaves the fit open.
                    </p>
                  </div>

                  <button
                    type="button"
                    class="btn pri"
                    [attr.aria-disabled]="offline() || isAccepting() || null"
                    (click)="accept($event)"
                  >
                    {{ words().button }}
                  </button>
                </div>
              } @else {
                <p class="s m">
                  You can leave these open. Those spools then show that they may hold less, and new
                  plates can’t use them.
                </p>
              }
            </section>
          }
        </div>
      </ng-template>
    </app-load-state>
  `,
})
export class ConfirmList {
  private readonly api = inject(ApiClient);

  private readonly forms = inject(PrintForms);

  private readonly messages = inject(SavedMessages);

  private readonly actions = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly connection = inject(Connection);

  protected readonly links = printerLinks;

  protected readonly step = STEP;

  protected readonly offline = computed(() => this.connection.isOffline());

  protected readonly isAccepting = signal(false);

  private readonly shownOf = signal<Record<string, number>>({});

  protected readonly list = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/printer/attempts/to-confirm'),
    isEmpty: (data) => data.with_estimate.length + data.needs_number.length === 0,
  });

  constructor() {
    keepFresh(this.list);

    effect(() => {
      const changes = this.forms.closed() + this.messages.revision();

      if (changes) {
        untracked(() => this.list.reload());
      }
    });
  }

  protected readonly heading = computed(() => {
    const data = this.list.data();
    const count = data ? data.with_estimate.length + data.needs_number.length : null;

    if (!count) {
      return 'Prints to confirm';
    }

    return count === 1 ? '1 print to confirm' : `${count} prints to confirm`;
  });

  protected readonly groups = computed(() => {
    const data = this.list.data();

    return [
      { title: 'With an estimate', prints: data?.with_estimate ?? [], isEstimated: true },
      { title: 'Needs a number from you', prints: data?.needs_number ?? [], isEstimated: false },
    ]
      .filter((group) => group.prints.length > 0)
      .map((group) => ({
        title: group.title,
        isEstimated: group.isEstimated,
        rows: group.prints.map(rowOf),
        shown: this.shownOf()[group.title] ?? STEP,
      }));
  });

  protected readonly words = computed(() =>
    acceptWords(this.list.data()?.with_estimate.length ?? 0),
  );

  protected readonly sentence = computed(() => {
    const data = this.list.data();

    return data ? acceptSentence(data.takes, data.already_weighed, data.releases) : '';
  });

  protected showMore(title: string): void {
    this.shownOf.update((shown) => ({ ...shown, [title]: (shown[title] ?? STEP) + STEP }));
  }

  protected log(event: Event): void {
    if (!this.offline()) {
      void this.forms.open({ use: 'log' }, event.currentTarget as HTMLElement);
    }
  }

  protected confirm(printId: string, event: Event): void {
    const button = event.currentTarget as HTMLElement;

    if (!this.offline()) {
      keepFocusNear(button);
      void this.forms.open({ use: 'confirm', printId }, button);
    }
  }

  /** Sends exactly the rows that were shown, with their versions, as one request with one key. */
  protected async accept(event: Event): Promise<void> {
    const data = this.list.data();
    const origin = event.currentTarget as HTMLElement;

    if (!data || this.offline() || this.isAccepting()) {
      return;
    }

    const shown = data.with_estimate;
    const prints = shown.map(({ attempt, basis }) => ({
      attempt_id: attempt.id,
      version: attempt.version,
      basis,
    }));
    const rows = shown.map(rowOf);
    const others = data.needs_number.map((print) => attemptName(print.attempt));
    const stays = others.length ? ` ${others.join(', ')} stays in the list.` : '';

    const isSure = await ask(
      this.surfaces,
      {
        title: this.words().title,
        rows: rows.slice(0, NAMES_ASKED).map((row) => ({
          name: row.name,
          value: `${row.used}, ${row.spools.map((spool) => spool.label).join(', ')}`,
          note: row.waste ?? undefined,
        })),
        more: Math.max(0, rows.length - NAMES_ASKED),
        text: `Every part counts as good. If it fits stays open.${stays}`,
        keep: 'Cancel',
        go: this.words().go,
      },
      origin,
    );

    if (!isSure) {
      return;
    }

    await this.send(prints);
  }

  /** Busy until the result is known: without an answer the request is still being looked up. */
  private async send(prints: components['schemas']['AcceptedPrint'][]): Promise<void> {
    if (this.isAccepting()) {
      return;
    }

    const noun = prints.length === 1 ? '1 print' : `${prints.length} prints`;

    this.isAccepting.set(true);

    await this.actions.run<Accepted>({
      doing: noun,
      notDone: 'Nothing is accepted.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/attempts/accept-estimates', {
          body: { prints },
          idempotencyKey,
        }),
      readStored: (result) => of(result as unknown as Accepted),
      refusedAction: { label: 'Try again', run: () => void this.send(prints) },
      done: (result) => {
        this.isAccepting.set(false);
        this.list.reload();
        this.sayAccepted(result);
      },
      refused: () => {
        this.isAccepting.set(false);
        this.list.reload();
      },
    });
  }

  private sayAccepted(result: Accepted | null): void {
    if (!result) {
      this.messages.withUndo('The estimates are accepted', 'the estimates', null);

      return;
    }

    const count = result.accepted.length;
    const skipped = result.skipped.length;
    const done = count === 1 ? '1 print confirmed' : `${count} prints confirmed`;
    const left = skipped === 0 ? '' : `. ${skipped} not saved, see “Needs a number from you”`;

    this.messages.withUndo(`${done}${left}`, 'the accepted estimates', result.undo_id ?? null);
  }
}
