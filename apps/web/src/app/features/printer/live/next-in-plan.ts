/**
 * "Next in your plan" (D6), while nothing prints. It is advice: Filamentry never starts a print.
 */
import { Component, computed, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { QuickPrintActions } from '../../../shared/prints/result-form/quick-print-actions';
import { plannedName, plannedSpools } from '../../../shared/prints/result-form/planned-words';
import type { PlannedPrint } from '../../../shared/prints/result-form/planned-words';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { plannerLinks } from '../../planner/data/planner-links';
import { timeText } from '../../planner/text/tentative';
import { whenText } from '../../planner/text/when-text';

@Component({
  selector: 'app-next-in-plan',
  imports: [DemoMark, QuickPrintActions, RouterLink],
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t3">Next in your plan</h2>

    <p class="b">{{ name() }} · Copy {{ print().copy_number }}</p>
    <app-demo-mark [demo]="print().is_demo" />

    @if (print().project_name; as project) {
      <p class="s m">{{ project }}</p>
    }

    @for (line of spools(); track $index) {
      <p class="s m">{{ line }}</p>
    }

    <p class="s">Planned start: {{ startsAt() }}</p>
    <p class="s">{{ advice() }}</p>

    @if (!print().has_started) {
      <p class="s">Done counts all pieces as good. Failed leaves estimated use open.</p>
      <app-quick-print-actions [input]="subject()" (changed)="changed.emit()" />
    }
    <a class="link s self-start" [routerLink]="planLink">Open plan</a>
  `,
})
export class NextInPlan {
  readonly print = input.required<PlannedPrint>();
  readonly changed = output<void>();

  protected readonly subject = computed(() => ({
    use: 'log' as const,
    about: {
      plateId: this.print().plate_id,
      plannedRunId: this.print().planned_run_id,
      name: this.name(),
    },
  }));

  /** An ended print is still on the bed. */
  readonly isBedInUse = input(false);

  readonly nowMs = input.required<number>();

  protected readonly planLink = plannerLinks.plan;

  protected readonly name = computed(() => plannedName(this.print()));

  protected readonly spools = computed(() => plannedSpools(this.print()));

  protected readonly startsAt = computed(() => this.clock(this.print().starts_at));

  protected readonly advice = computed(() => {
    const latest = this.print().latest_start_at;

    return latest === null || this.isBedInUse()
      ? 'You can start it from OrcaSlicer when the bed is clear.'
      : `Start it from OrcaSlicer by ${this.clock(latest)} and nothing else moves.`;
  });

  private clock(at: string | null): string {
    if (at === null) {
      return 'Unknown';
    }

    const words = whenText(at, new Date(this.nowMs()).toISOString());

    return timeText(words, this.print().is_tentative, 'sentence');
  }
}
