import { Component, inject } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { LoadContent, LoadSkeleton, LoadState, SkeletonRows } from '../../../shared/ui/feedback';
import { PlanningRecord } from '../../settings/planning/planning-record';
import { CalculationRun } from './calculation-run';
import { PlateExceptions } from './plate-exceptions';
import { RulesForm } from './rules-form';

/** Hours and rules (boards K4 and K5): the record of Settings, with the effect before saving. */
@Component({
  selector: 'app-planner-rules-page',
  imports: [LoadContent, LoadSkeleton, LoadState, RulesForm, SkeletonRows],
  providers: [PlanningRecord, CalculationRun, PlateExceptions],
  host: { class: 'block' },
  template: `
    <div class="col g4 mb-7">
      <h1 class="t1" [class.sr]="viewport.isPhone()" data-page-title>Your hours and rules</h1>

      <p class="m">
        Used for every plan. Your accepted plan stays as it is until you accept a new one.
      </p>
    </div>

    <app-load-state
      [resource]="record.resource"
      failedTitle="Your settings didn’t load"
      safeText="They are safe. The app can’t reach its database."
      what="Loading your rules"
    >
      <ng-template appLoadSkeleton>
        <app-skeleton-rows [count]="5" />
      </ng-template>

      <ng-template appLoadContent>
        @if (exceptions.resource.data() || exceptions.resource.problem()) {
          <app-planner-rules-form />
        } @else {
          <app-skeleton-rows [count]="5" />
        }
      </ng-template>
    </app-load-state>
  `,
})
export class RulesPage {
  protected readonly record = inject(PlanningRecord);

  protected readonly exceptions = inject(PlateExceptions);

  protected readonly viewport = inject(Viewport);
}
