import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatDateTime } from '../../../core/format/instant';
import { Connection } from '../../../core/shell/connection';
import { plannerLinks } from '../data/planner-links';
import { SmallestChanges } from '../proposal/smallest-changes';
import { PlateView, plateName, whenText } from '../proposal/words';
import { CalculationView, PlanCalculation } from './calculation';
import { CalculationPanel } from './calculation-panel';

type BrokenRule = components['schemas']['BrokenRuleView'];

/**
 * What a page shows of its `PlanCalculation`: the panel while it runs, and why there is no new
 * plan when it ends without one (boards K24.2 to K24.5).
 */
@Component({
  selector: 'app-calculation-status',
  imports: [CalculationPanel, RouterLink, SmallestChanges],
  host: { class: 'block empty:hidden' },
  template: `
    @if (calculation.running(); as view) {
      <app-calculation-panel
        [secondsUsed]="view.used_s"
        [secondsLimit]="view.limit_s"
        (cancelAsked)="calculation.cancel()"
      />
    }

    @if (calculation.ended(); as view) {
      <section class="panel col g12 p-6" role="status">
        @switch (view.state === 'failed' ? 'failed' : view.outcome) {
          @case ('same_as_accepted') {
            <h2 class="t2">Nothing changes: this is your plan</h2>

            @if (view.draft_was_saved) {
              <p>Your changes are saved.</p>
            }

            <a class="btn pri self-start" [routerLink]="links.plan">Back to the plan</a>
          }

          @case ('no_plan') {
            <!-- Draws nothing: it only stores a change in the draft. -->
            <app-smallest-changes #draft [changes]="[]" (taken)="again()" />

            @for (broken of view.no_plan?.broken ?? []; track $index) {
              <h2 class="t2">No plan is possible: {{ about(broken) }}</h2>

              <p>{{ reason(broken) }}</p>

              <div class="row g8 wrap">
                @if (canMoveDeadline(broken)) {
                  <button
                    type="button"
                    class="btn"
                    [class.pri]="broken === firstMovable(view)"
                    [disabled]="draft.saving() || connection.isOffline()"
                    (click)="moveDeadline(broken, draft)"
                  >
                    Move deadline to {{ whenText(broken.earliest_at) }}
                  </button>
                }

                @if (toLeaveOut(broken); as plate) {
                  <button
                    type="button"
                    class="btn"
                    [disabled]="draft.saving() || connection.isOffline()"
                    (click)="leaveOut(plate, draft)"
                  >
                    {{ leaveOutLabel(broken, plate) }}
                  </button>
                }
              </div>
            }

            <div class="row g8 wrap">
              <a class="btn" [class.pri]="!firstMovable(view)" [routerLink]="links.rules">
                Change rules
              </a>

              <a class="btn" [routerLink]="links.whatToPrint">What to print</a>
            </div>
          }

          @case ('time_was_up') {
            <h2 class="t2">No plan found in the time</h2>

            <p>This doesn’t mean that none is possible.</p>

            <div class="row g8 wrap">
              <button type="button" class="btn pri" (click)="calculation.lookLonger()">
                Look longer
              </button>

              <a class="btn" [routerLink]="links.rules">Change rules</a>
            </div>
          }

          @case ('input_changed') {
            <h2 class="t2">Something changed while calculating</h2>

            <button type="button" class="btn pri self-start" (click)="again()">
              Calculate again
            </button>
          }

          @case ('no_hours') {
            <h2 class="t2">Nothing was calculated: you have no swap hours</h2>

            <a class="btn pri self-start" [routerLink]="links.rules">Set your hours</a>
          }

          @case ('end_unknown') {
            <h2 class="t2">Nothing was calculated: when the running print ends is unknown</h2>

            <a class="btn pri self-start" [routerLink]="links.plan">Say when it ends</a>
          }

          @case ('nothing_to_plan') {
            <h2 class="t2">There is nothing to plan</h2>

            <a class="btn pri self-start" [routerLink]="links.plan">Back to the plan</a>
          }

          @case ('failed') {
            <h2 class="t2">The calculation stopped by itself</h2>

            <p>Your plan and reserved filament are unchanged.</p>

            <button type="button" class="btn pri self-start" (click)="again()">
              Calculate again
            </button>
          }
        }
      </section>
    }
  `,
})
export class CalculationStatus {
  protected readonly calculation = inject(PlanCalculation);

  protected readonly connection = inject(Connection);

  /** The proposal that "Calculate again" starts from. */
  readonly proposalId = input<string | null>(null);

  protected readonly links = plannerLinks;

  protected readonly whenText = whenText;

  protected again(): void {
    this.calculation.dismiss();
    this.calculation.start({ cause: 'calculated_again', proposal_id: this.proposalId() });
  }

  protected canMoveDeadline(broken: BrokenRule): boolean {
    return (
      broken.rule === 'deadline' && broken.earliest_at !== null && broken.plate.project_id !== null
    );
  }

  protected firstMovable(view: CalculationView): BrokenRule | undefined {
    return view.no_plan?.broken.find((broken) => this.canMoveDeadline(broken));
  }

  protected moveDeadline(broken: BrokenRule, draft: SmallestChanges): void {
    const { project_id } = broken.plate;

    if (project_id !== null) {
      // Only a deadline that must be met ends without a plan, so it stays one that must.
      draft.take([
        {
          kind: 'deadline',
          project_id,
          deadline_at: broken.earliest_at,
          when_late: 'do_not_plan',
        },
      ]);
    }
  }

  /** A deadline is about the whole project; the other rules are about one plate. */
  protected about(broken: BrokenRule): string {
    const { project_name, name } = broken.plate;

    return (broken.rule === 'deadline' ? (project_name ?? name) : name) ?? 'a plate';
  }

  /** For a deadline only the plate that the planner tried: null when no single one helps. */
  protected toLeaveOut(broken: BrokenRule): PlateView | null {
    return broken.rule === 'deadline' ? (broken.leave_out ?? null) : broken.plate;
  }

  protected leaveOutLabel(broken: BrokenRule, plate: PlateView): string {
    return broken.rule === 'deadline' ? `Leave ${plateName(plate)} for later` : 'Leave it out';
  }

  protected leaveOut(plate: PlateView, draft: SmallestChanges): void {
    draft.take([{ kind: 'left_out', run_id: plate.run_id, is_left_out: true }]);
  }

  protected reason(broken: BrokenRule): string {
    const needed = formatDuration(broken.needed_s);
    const available = formatDuration(broken.available_s);
    const takes = needed ? `It prints ${needed}` : 'It';

    switch (broken.rule) {
      case 'no_overnight':
        return `${takes} and prints may not run overnight${available ? `; there is room for ${available}` : ''}.`;
      case 'swap_hours':
        return `${takes} and doesn’t fit your swap hours.`;
      case 'deadline':
        return broken.earliest_at
          ? `It can’t end before ${formatDateTime(broken.deadline_at)}. The earliest end is ${formatDateTime(broken.earliest_at)}.`
          : `It can’t end before ${formatDateTime(broken.deadline_at)}.`;
      case 'pin':
        return broken.possible_place === null
          ? `It can’t be in place ${broken.place ?? 'you chose'}.`
          : `It can’t be in place ${broken.place}. Place ${broken.possible_place} is possible.`;
    }
  }
}
