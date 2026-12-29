/**
 * "Mark as started" (boards K27.3, K27.25 and K27.26). It only writes down a print that the owner
 * started in OrcaSlicer: nothing here talks to the printer.
 */
import { Component, computed, inject, linkedSignal } from '@angular/core';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Clock } from '../../../core/format/clock';
import { formatDateTime } from '../../../core/format/instant';
import { SaveActions } from '../../../core/saves/save-actions';
import { RecordApi } from '../../../shared/prints/result-form/record-api';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import type { AttemptView } from '../../../shared/prints/result-form/api-types';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { momentInstant } from '../../../shared/prints/result-form/print-times';
import { Button } from '../../../shared/ui/button/button';
import {
  DateField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
  RadioField,
  TimeField,
  localMoment,
  type LocalMoment,
} from '../../../shared/ui/forms';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { ProjectChanges } from '../data/project-changes';
import { plateName, spoolName } from '../plates/plate-row';
import { createDialogSave } from './dialog-save';

type StartFacts = components['schemas']['StartFactsView'];

export interface MarkStartedData {
  runId: string;
}

const CANNOT_START: Record<string, string> = {
  already_started: 'This plate has a print already.',
};

export function cannotStartText(facts: StartFacts): string | null {
  if (facts.can_start || facts.why_not === 'no_estimate' || facts.why_not === 'waits_for_slice') {
    return null;
  }

  if (facts.busy_with) {
    const name = facts.busy_with.plate
      ? plateName(facts.busy_with.plate)
      : (facts.busy_with.name ?? 'Another print');

    return `${name} is printing. Mark it as printed first.`;
  }

  return CANNOT_START[facts.why_not ?? ''] ?? 'This plate can’t be marked as started now.';
}

@Component({
  selector: 'app-planner-mark-started-dialog',
  imports: [
    Button,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    DateField,
    RadioField,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TimeField,
  ],
  template: `
    <app-surface-frame
      [appSubmitFeedback]="feedback"
      [problem]="save.problem()"
      [unsaved]="isChanged() ? 'You haven’t saved this start time.' : null"
    >
      @if (facts.data(); as view) {
        <p>{{ name() }}</p>

        @if (blocked(); as why) {
          <p role="alert">{{ why }}</p>
        } @else {
          <p class="s m">Filamentry never starts a print. Say when you started it.</p>

          <div class="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3">
            <app-date-field
              appSubmitField="day"
              label="Day"
              short
              [(value)]="day"
              [latest]="now().day"
            />

            <app-time-field appSubmitField="time" label="Time" [(value)]="time" />
          </div>

          @for (colour of colours(); track colour.channel) {
            <app-radio-field
              [label]="colours().length > 1 ? 'Spool for colour ' + colour.channel : 'Spool'"
              [choices]="colour.choices"
              [value]="picked()[colour.channel] ?? colour.first"
              (valueChange)="pick(colour.channel, $event)"
            />
          }

          @if (view.open_fit_check; as check) {
            <p class="note warn">The fit check of {{ checkName() }} isn’t answered yet.</p>
          }
        }
      } @else if (facts.status() === 'failed') {
        <p role="alert">This didn’t load.</p>
      } @else {
        <p class="m" role="status">Loading</p>
      }

      @if (facts.data()) {
        <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>
      }

      @if (facts.data()) {
        <span surfaceMain class="contents">
          @if (save.unanswered()) {
            <button appButton kind="primary" (click)="save.checkAgain()">Check again</button>
          } @else if (facts.data()?.busy_with) {
            <button appButton kind="primary" (click)="markBusy()">Mark it as printed</button>
          } @else if (!blocked()) {
            <button
              appButton
              kind="primary"
              [saving]="surface.saving()"
              (click)="feedback.submit()"
            >
              Mark as started
            </button>
          }
        </span>
      }

      @if (facts.status() === 'failed') {
        <button appButton surfaceOther (click)="facts.reload()">Try again</button>
      }
      <app-submit-summary surfaceNote [feedback]="feedback" />
    </app-surface-frame>
  `,
})
export class MarkStartedDialog {
  protected readonly surface = injectSurface<MarkStartedData>();

  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  private readonly saves = inject(SaveActions);

  private readonly changes = inject(ProjectChanges);

  private readonly forms = inject(PrintResultForms);
  private readonly records = inject(RecordApi);
  private readonly messages = inject(SavedMessages);

  protected readonly save = createDialogSave();

  private readonly clock = inject(Clock);

  protected readonly facts = createResource({
    params: () => this.surface.data.runId,
    load: (runId) =>
      this.api.get('/api/v1/planner/runs/{run_id}/started', { path: { run_id: runId } }),
  });

  /**
   * "Now" as the server says it: by the recording's clock while the recorded demo is on (D5,
   * "One clock per source"). Empty until the facts are there.
   */
  protected readonly now = computed<LocalMoment>(() => {
    const view = this.facts.data();

    if (!view) {
      return { day: '', time: '' };
    }

    const passed = Math.max(0, this.clock.now() - (this.facts.updatedAt() ?? 0));

    return localMoment(Date.parse(view.now) + passed);
  });

  // The time of the facts; it doesn't move under the owner's hands.
  private readonly openedAt = linkedSignal<StartFacts | undefined, LocalMoment | null>({
    source: () => this.facts.data(),
    computation: (view, previous) =>
      previous?.value ?? (view ? localMoment(Date.parse(view.now)) : null),
  });

  protected readonly day = linkedSignal<string | null>(() => this.openedAt()?.day ?? null);

  protected readonly time = linkedSignal<string | null>(() => this.openedAt()?.time ?? null);

  protected readonly picked = linkedSignal<unknown, Record<number, string>>({
    source: () => this.facts.data()?.plate.run_id,
    computation: () => ({}),
  });

  protected readonly name = computed(() => {
    const view = this.facts.data();

    return view ? plateName(view.plate) : '';
  });

  protected readonly checkName = computed(() => {
    const check = this.facts.data()?.open_fit_check;

    return check ? plateName(check) : '';
  });

  protected readonly blocked = computed(() => {
    const view = this.facts.data();

    return view ? cannotStartText(view) : null;
  });

  /** Per colour the planned spool first, as the server gives them. */
  protected readonly colours = computed(() => {
    const spools = this.facts.data()?.spools ?? [];
    const channels = [...new Set(spools.map((spool) => spool.channel))];

    return channels.map((channel) => {
      const own = spools.filter((spool) => spool.channel === channel);

      return {
        channel,
        first: own[0].spool.spool_id,
        choices: own.map((one) => ({
          value: one.spool.spool_id,
          text: [
            spoolName(one.spool),
            one.slot === null ? null : `slot ${one.slot}`,
            one.is_planned ? 'planned' : null,
          ]
            .filter(Boolean)
            .join(' · '),
        })),
      };
    });
  });

  protected readonly isChanged = computed(
    () =>
      this.day() !== (this.openedAt()?.day ?? null) ||
      this.time() !== (this.openedAt()?.time ?? null) ||
      Object.keys(this.picked()).length > 0,
  );

  protected readonly mistake = computed(() => {
    const at = momentInstant({ day: this.day(), time: this.time() });
    const view = this.facts.data();

    if (at === null || !view) {
      return 'Enter the day and time you started it.';
    }

    if (`${this.day()} ${this.time()}` > `${this.now().day} ${this.now().time}`) {
      return 'The start can’t be in the future.';
    }

    if (view.earliest_at && Date.parse(at) < Date.parse(view.earliest_at)) {
      return `The print before it ended ${formatDateTime(view.earliest_at)}.`;
    }

    return null;
  });

  protected pick(channel: number, spoolId: string | null): void {
    if (spoolId) {
      this.picked.update((picked) => ({ ...picked, [channel]: spoolId }));
    }
  }

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      const message = this.mistake();
      return message ? [{ field: this.day() ? 'time' : 'day', message }] : [];
    },
    noAnswer: this.save.unanswered,
    checkAgain: this.save.checkAgain,
    submit: () => this.submit(),
  });

  private async submit(): Promise<void> {
    const startedAt = momentInstant({ day: this.day(), time: this.time() });

    if (!startedAt || this.mistake() !== null || this.blocked()) {
      return;
    }

    const runId = this.surface.data.runId;
    const name = this.name();
    const spools = this.colours().map((colour) => ({
      channel: colour.channel,
      spool_id: this.picked()[colour.channel] ?? colour.first,
    }));

    if (!this.facts.data()?.can_start || !spools.length) {
      await this.save.run<AttemptView>({
        refused: 'Nothing was saved',
        refusedLater: `${name} isn’t marked as started.`,
        send: (idempotencyKey) =>
          this.records.post('/api/v1/planner/runs/{run_id}/record', {
            path: { run_id: runId },
            body: {
              action: 'started',
              started_at: startedAt,
              ...(spools.length && { lines: spools }),
            },
            idempotencyKey,
          }),
        done: (saved) => {
          this.changes.changed();
          this.messages.withUndo(`${name} marked as started`, name, saved?.undo_id ?? null);
        },
      });
      return;
    }

    await this.save.run<components['schemas']['MarkedView']>({
      refused: 'Nothing was saved',
      refusedLater: `${name} isn’t marked as started.`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/runs/{run_id}/started', {
          path: { run_id: runId },
          body: { started_at: startedAt, spools },
          idempotencyKey,
        }),
      readSaved: (result) => of(result as components['schemas']['MarkedView']),
      done: (marked) => {
        this.changes.changed();
        this.toasts.success(`${name} marked as started`, {
          action: marked ? { label: 'Undo', run: () => this.undo(marked.event_id) } : undefined,
        });
      },
    });
  }

  protected markBusy(): void {
    const busy = this.facts.data()?.busy_with;

    if (busy) {
      void this.forms
        .open({ use: 'confirm', printId: busy.attempt_id }, document.body)
        .then(() => this.changes.changed());
      this.surface.close();
    }
  }

  /** Without an answer nobody knows whether it was undone: then it is looked up. */
  private undo(eventId: string): void {
    void this.saves.run({
      doing: 'undoing “Mark as started”',
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/undo/{event_id}', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      done: () => this.changes.changed(),
      refused: () => this.changes.changed(),
    });
  }
}
