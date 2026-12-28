import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Sensitivity, TRIAL, Trial, pictures, reason, trialWords } from './trial-words';

@Component({
  selector: 'app-trial-counts',
  imports: [RouterLink],
  templateUrl: './trial-counts.html',
})
export class TrialCounts {
  readonly trial = input.required<Trial>();

  readonly sensitivity = input.required<Sensitivity>();

  protected readonly words = computed(() => trialWords(this.trial()));

  protected readonly labelLink = TRIAL + '/label';

  protected readonly pictures = pictures;

  protected readonly reason = reason;
}
