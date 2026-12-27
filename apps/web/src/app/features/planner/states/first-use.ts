import { Component, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { plannerLinks } from '../data/planner-links';

const STEPS = [
  { title: 'Choose models', text: 'From your library, with a sliced file if you have one.' },
  { title: 'Set your hours', text: 'When you can take a print off and start the next.' },
  { title: 'Look at the plan', text: 'Order, spools and times. Accept it, or change it.' },
];

/**
 * Nothing on the planning list (board K42).
 */
@Component({
  selector: 'app-planner-first-use',
  imports: [Button, RouterLink],
  host: { class: 'col g24 max-w-[620px] items-start' },
  template: `
    <h2 class="display">Nothing planned yet</h2>

    <p>
      The planner works out which plate goes when, on which spool, and when you need to be home. It
      never starts a print.
    </p>

    <ol class="col g16">
      @for (step of steps; track step.title) {
        <li class="row top g12">
          <span class="b w-5">{{ $index + 1 }}</span>

          <span>
            <b>{{ step.title }}</b>

            <span class="m block">{{ step.text }}</span>
          </span>
        </li>
      }
    </ol>

    <div class="row wrap g8">
      @if (offline()) {
        <button appButton kind="primary" [unavailable]="true" [reasonId]="offlineReason">
          Choose models
        </button>

        <button appButton [unavailable]="true" [reasonId]="offlineReason">Set your hours</button>
      } @else {
        <a class="btn pri" [routerLink]="modelsLink">Choose models</a>

        <a class="btn" [routerLink]="hoursLink">Set your hours</a>
      }
    </div>
  `,
})
export class FirstUse {
  readonly offline = input.required<boolean>();

  protected readonly steps = STEPS;

  protected readonly modelsLink = plannerLinks.addModels;

  protected readonly hoursLink = plannerLinks.hoursSettings;

  protected readonly offlineReason = OFFLINE_REASON_ID;
}
