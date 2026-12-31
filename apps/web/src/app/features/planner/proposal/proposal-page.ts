/**
 * A proposed plan (boards A18, A19, K10, K11, K18, K19, K34, K35, K38, K62, Q13, Q28). It reserves
 * nothing: only accepting does. That is sent once, with one key; without an answer it is looked up
 * by that key and never sent again.
 */
import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { formatDuration } from '../../../core/format/duration';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { MissingPage } from '../../../core/shell/missing-page';
import {
  LoadContent,
  LoadSkeleton,
  LoadState,
  Note,
  SkeletonRows,
  SkeletonText,
} from '../../../shared/ui/feedback';
import { SubmitFeedback, SubmitFeedbackDirective, SubmitSummary } from '../../../shared/ui/forms';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { PlanCalculation } from '../calculating/calculation';
import { CalculationStatus } from '../calculating/calculation-status';
import { plannerLinks } from '../data/planner-links';
import { ProjectChanges } from '../data/project-changes';
import { keepProjectsFresh } from '../data/read-projects';
import { swapHours, timelineBars, visitLines } from '../data/timeline-data';
import { PlateMenus } from '../menus/plate-menus';
import { plateRow } from '../plates/plate-row';
import { PlateTable } from '../plates/plate-table';
import { DayTimeline } from '../timeline/day-timeline';
import { VisitList } from '../visits/visit-list';
import { MovesTable } from './moves-table';
import { PlanTotals } from './plan-totals';
import { ShortageList } from './shortage-list';
import { SmallestChanges } from './smallest-changes';
import {
  PlateView,
  ProposalView,
  changedText,
  comparesTwoClocks,
  gramsText,
  plateName,
  plateNames,
  whenText,
} from './words';

type Question = ProposalView['printed_before'][number];

// The page of these is about one plate that can't be planned (D5, "Accept change").
const ABOUT_ONE_PLATE: ProposalView['layout'][] = [
  'spool_too_small',
  'no_usable_spool',
  'does_not_fit',
];

const NO_SPOOL_WORDS: Record<NonNullable<ProposalView['no_usable_spool']>, string> = {
  no_spool_of_colour: 'You have no spool of this colour and material.',
  not_weighed: 'The spool for it was never weighed.',
  no_spools: 'You have no spools yet.',
  in_use: 'The spool for it is in use. Weigh it after the print, or confirm the print.',
  only_sample_spools: 'No spool of your own fits. The sample spools aren’t offered.',
};

@Component({
  selector: 'app-planner-proposal-page',
  imports: [
    DemoMark,
    SubmitFeedbackDirective,
    SubmitSummary,
    CalculationStatus,
    DayTimeline,
    LoadContent,
    LoadSkeleton,
    LoadState,
    MissingPage,
    MovesTable,
    Note,
    PlanTotals,
    PlateTable,
    RouterLink,
    ShortageList,
    SkeletonRows,
    SkeletonText,
    SmallestChanges,
    VisitList,
  ],
  providers: [PlanCalculation],
  templateUrl: './proposal-page.html',
  host: { class: 'block' },
})
export class ProposalPage {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly saves = inject(SaveActions);

  private readonly changes = inject(ProjectChanges);

  protected readonly plateMenus = inject(PlateMenus);

  protected readonly connection = inject(Connection);

  protected readonly calculation = inject(PlanCalculation);

  /** From the address. */
  readonly id = input.required<string>();

  protected readonly proposal = createResource<string, ProposalView>({
    params: () => this.id(),
    load: (plan_id) => this.api.get('/api/v1/planner/proposals/{plan_id}', { path: { plan_id } }),
  });

  /** Accept or "Keep my plan" is on its way, also while nobody knows whether it worked. */
  protected readonly deciding = signal<'accept' | 'turn_down' | null>(null);

  /** The answer about the pieces printed before, by revision and project. */
  protected readonly answers = signal<Record<string, boolean>>({});

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      if (this.connection.isOffline()) {
        return [{ message: 'Reconnect to reserve filament.' }];
      }

      const view = this.proposal.data();
      return view?.can_accept ? [] : [{ message: this.acceptReason(view) }];
    },
    submit: () => this.accept(this.proposal.data()!),
    review: () => this.proposal.reload(),
  });

  protected readonly isNotFound = computed(() => {
    const status = this.proposal.problem()?.status;

    // 422: the address isn't an ID at all.
    return status === 404 || status === 422;
  });

  protected readonly links = plannerLinks;

  protected readonly gramsText = gramsText;

  protected readonly whenText = whenText;

  constructor() {
    keepProjectsFresh(this.proposal);

    effect(() => {
      this.id();

      untracked(() => {
        this.calculation.dismiss();
        this.deciding.set(null);
        this.answers.set({});
      });
    });

    // A proposal that a newer one replaced goes to that one.
    effect(() => {
      const view = this.proposal.data();

      if (
        view?.plan_id === this.id() &&
        view.state === 'replaced' &&
        view.newest_plan_id !== null &&
        view.newest_plan_id !== view.plan_id
      ) {
        void this.router.navigateByUrl(plannerLinks.proposal(view.newest_plan_id), {
          replaceUrl: true,
        });
      }
    });
  }

  protected isAboutOnePlate(view: ProposalView): boolean {
    return ABOUT_ONE_PLATE.includes(view.layout);
  }

  protected acceptReason(view: ProposalView | null | undefined): string {
    return view?.has_accepted_plan && this.isAboutOnePlate(view)
      ? 'This plate is still waiting. There’s nothing new to schedule.'
      : 'No plates can be scheduled yet. Check the waiting plates.';
  }

  protected hasTwoClocks(view: ProposalView): boolean {
    return comparesTwoClocks(view.causes);
  }

  protected isOpen(view: ProposalView): boolean {
    return view.state === 'proposal' || view.state === 'turned_down';
  }

  protected rows(view: ProposalView) {
    return view.rows.map(plateRow);
  }

  protected bars(view: ProposalView) {
    return timelineBars(view.rows);
  }

  protected hours(view: ProposalView) {
    return swapHours(view.days);
  }

  protected beforeBars(view: ProposalView) {
    return timelineBars(view.rows_before);
  }

  protected beforeHours(view: ProposalView) {
    return swapHours(view.days_before);
  }

  protected visits(view: ProposalView) {
    return visitLines(view.visits, null);
  }

  protected description(view: ProposalView): string {
    const count = view.visits.length;

    return `${view.headline}. ${count} ${count === 1 ? 'visit' : 'visits'}, listed below.`;
  }

  protected changedWords(view: ProposalView): string {
    return changedText(view.changed);
  }

  protected noSpoolWords(view: ProposalView): string {
    return view.no_usable_spool ? NO_SPOOL_WORDS[view.no_usable_spool] : '';
  }

  protected lateText(view: ProposalView): string {
    return `${formatDuration(view.late_s)} after your deadline.`;
  }

  protected leftOutText(view: ProposalView): string {
    const plates = view.rows
      .filter((row) => row.left_out?.by === 'planner')
      .map((row) => row.plate);

    return plateNames(plates);
  }

  protected wasteText(view: ProposalView): string {
    const plates: PlateView[] = view.rows
      .filter((row) => row.waste_missing)
      .map((row) => row.plate);

    return `${plateNames(plates)}: the grams are without colour-change waste. Keep extra on the spools.`;
  }

  /** "Leave it out" where the server offers no change that does it (board K62). */
  protected canLeaveOut(view: ProposalView): boolean {
    return (
      view.layout === 'no_usable_spool' &&
      view.about !== null &&
      !view.smallest_changes.some((change) => change.kind === 'leave_out')
    );
  }

  protected leaveOutLabel(view: ProposalView): string {
    return view.about ? `Leave ${plateName(view.about)} out` : '';
  }

  protected leaveOut(view: ProposalView, changes: SmallestChanges): void {
    if (view.about) {
      changes.take([{ kind: 'left_out', run_id: view.about.run_id, is_left_out: true }]);
    }
  }

  protected calculateAgain(view: ProposalView): void {
    this.calculation.dismiss();
    this.calculation.start({ cause: 'calculated_again', proposal_id: view.plan_id });
  }

  protected questionKey(question: Question): string {
    return `${question.project_id}-${question.revision_id}`;
  }

  protected questionText(question: Question): string {
    const what = `${question.pieces} ${question.part_name ?? 'pieces'}`;
    const revision = question.is_in_use ? '' : ` of revision ${question.revision_label}`;

    return `You already printed ${what}${revision}. Do they count for this build?`;
  }

  protected answer(question: Question, useThem: boolean): void {
    this.answers.update((answers) => ({ ...answers, [this.questionKey(question)]: useThem }));
  }

  protected accept(view: ProposalView): void {
    if (this.deciding() !== null) {
      return;
    }

    const body = {
      basis: view.basis,
      feasible_only: true,
      override_tokens: [],
      printed_before: view.printed_before
        .filter((question) => this.answers()[this.questionKey(question)] !== undefined)
        .map((question) => ({
          project_id: question.project_id,
          revision_id: question.revision_id,
          use_them: this.answers()[this.questionKey(question)],
          offered: question.pieces,
        })),
    };

    this.deciding.set('accept');

    void this.saves.run({
      doing: 'accepting the plan',
      subject: view.plan_id,
      notDone: 'The plan wasn’t accepted.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/proposals/{plan_id}/accept', {
          path: { plan_id: view.plan_id },
          body,
          idempotencyKey,
        }),
      readStored: (result) =>
        of(result as unknown as { event_id: string | null; reserved_g: string }),
      // The same basis would only be refused again: the page shows what changed instead.
      refusedAction: { label: 'Show what changed', run: () => this.proposal.reload() },
      refused: (problem) => {
        this.deciding.set(null);
        this.feedback.refuse(problem);
        this.feedback.present(false);
        this.proposal.reload();
      },
      done: (accepted) => {
        this.deciding.set(null);
        this.changes.changed();
        this.leaveFor(view.plan_id);

        const eventId = accepted?.event_id;
        const reserved = accepted ? `, ${gramsText(accepted.reserved_g)} reserved` : '';

        return {
          text: view.has_accepted_plan ? `Plan changed${reserved}` : `Plan accepted${reserved}`,
          undo: eventId ? this.undo(eventId) : undefined,
        };
      },
    });
  }

  protected turnDown(view: ProposalView): void {
    // Without an accepted plan "Not now" saves nothing: the proposal stays open.
    if (!view.has_accepted_plan) {
      void this.router.navigateByUrl(plannerLinks.plan);
      return;
    }

    if (this.deciding() !== null) {
      return;
    }

    this.deciding.set('turn_down');

    void this.saves.run({
      doing: 'keeping your plan',
      subject: view.plan_id,
      notDone: 'The proposal isn’t turned down.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/proposals/{plan_id}/turn-down', {
          path: { plan_id: view.plan_id },
          body: { basis: view.basis },
          idempotencyKey,
        }),
      readStored: () => of(null),
      refused: () => {
        this.deciding.set(null);
        this.proposal.reload();
      },
      done: () => {
        this.deciding.set(null);
        this.changes.changed();
        this.leaveFor(view.plan_id);

        return { text: 'Your plan stays as it was' };
      },
    });
  }

  // An answer that was looked up late doesn't pull the owner away from where he went meanwhile.
  private leaveFor(planId: string): void {
    if (this.router.url.startsWith(plannerLinks.proposal(planId))) {
      void this.router.navigateByUrl(plannerLinks.plan);
    }
  }

  private undo(eventId: string) {
    return {
      doing: 'undoing the new plan',
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey: string) =>
        this.api.post('/api/v1/planner/undo/{event_id}', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      done: () => {
        this.changes.changed();

        return { text: 'Undone. Your plan is as it was' };
      },
      refused: () => this.changes.changed(),
    };
  }
}
