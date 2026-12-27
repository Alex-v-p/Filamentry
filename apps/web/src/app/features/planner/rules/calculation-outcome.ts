import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Button } from '../../../shared/ui/button/button';
import { CalculationPanel } from '../calculating/calculation-panel';
import { plannerLinks } from '../data/planner-links';
import { CalculationRun, CalculationView } from './calculation-run';
import { durationText, plateName } from './plan-words';

interface Outcome {
  title: string;
  text: string;
  canLookLonger?: boolean;
  link?: { to: string; words: string };
}

type BrokenRule = NonNullable<CalculationView['no_plan']>['broken'][number];

/** Why there is no plan, with the plate. */
export function noPlanWords(broken: readonly BrokenRule[]): Outcome {
  const [first] = broken;

  if (!first) {
    return { title: 'No plan is possible', text: 'A rule can’t be kept.' };
  }

  const name = plateName(first.plate);
  const needs = `It prints ${durationText(first.needed_s)}`;
  const reasons = {
    swap_hours: `${name} can’t be swapped within your hours.`,
    no_overnight: `${needs} and prints may not run overnight.`,
    deadline: `${name} can’t be finished before the deadline.`,
    pin: `The pin of ${name} can’t be kept.`,
  };

  return { title: `No plan is possible: ${first.plate.name ?? name}`, text: reasons[first.rule] };
}

/** What a finished calculation says when it opens no proposal (K24.2 to K24.7). */
function outcomeOf(view: CalculationView): Outcome | null {
  if (view.state === 'failed') {
    return { title: 'The calculation failed', text: 'Your plan is as it was.' };
  }

  if (view.no_plan) {
    return {
      ...noPlanWords(view.no_plan.broken),
      link: { to: plannerLinks.rules, words: 'Change rules' },
    };
  }

  switch (view.outcome) {
    case 'same_as_accepted':
      return {
        title: 'Nothing changes',
        text: 'The new plan has the same times and spools as the one you accepted.',
        link: { to: plannerLinks.plan, words: 'Back to the plan' },
      };
    case 'time_was_up':
      return {
        title: 'No plan found in time',
        text: 'This doesn’t prove it’s impossible. Look longer, or loosen a rule.',
        canLookLonger: true,
        link: { to: plannerLinks.rules, words: 'Change rules' },
      };
    case 'no_hours':
      return {
        title: 'When can you swap plates?',
        text:
          'Without hours nothing can be planned, because every print needs you to take off the ' +
          'one before.',
        link: { to: plannerLinks.rules, words: 'Set your hours' },
      };
    case 'end_unknown':
      return {
        title: 'No clock times until this print ends',
        text: 'Enter when the running print ends first.',
        link: { to: plannerLinks.plan, words: 'Back to the plan' },
      };
    case 'nothing_to_plan':
      return {
        title: 'Nothing to plan',
        text: 'There are no plates to plan.',
        link: { to: plannerLinks.plan, words: 'Back to the plan' },
      };
    case 'input_changed':
      return { title: 'Something changed meanwhile', text: 'Try again.' };
    default:
      return null;
  }
}

/** The progress of a calculation, then what came of it. Uses the run of the page. */
@Component({
  selector: 'app-calculation-outcome',
  imports: [Button, CalculationPanel, RouterLink],
  host: { class: 'block empty:hidden' },
  template: `
    @if (run.busy()) {
      @if (run.view(); as view) {
        <app-calculation-panel
          [secondsUsed]="view.used_s"
          [secondsLimit]="view.limit_s"
          (cancelAsked)="run.cancel()"
        />
      } @else {
        <p class="m" role="status">Looking for the best plan</p>
      }
    } @else if (outcome(); as found) {
      <div class="panel col g12 p-5" role="status">
        <h2 class="t3">{{ found.title }}</h2>

        <p>{{ found.text }}</p>

        <div class="row g8 wrap">
          @if (found.canLookLonger) {
            <button appButton (click)="run.lookLonger()">Look longer</button>
          }

          @if (found.link; as link) {
            <a class="btn" [routerLink]="link.to">{{ link.words }}</a>
          }
        </div>
      </div>
    }
  `,
})
export class CalculationOutcome {
  protected readonly run = inject(CalculationRun);

  protected readonly outcome = computed(() => {
    const view = this.run.view();

    // The three night plans are shown by their page.
    return view === null || view.nights !== null ? null : outcomeOf(view);
  });
}
