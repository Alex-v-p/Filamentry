import { Component, inject } from '@angular/core';

import { LoadContent, LoadSkeleton, LoadState, SkeletonRows } from '../../../shared/ui/feedback';
import { SettingsFrame } from '../settings-frame';
import { PlanningForm } from './planning-form';
import { PlanningRecord } from './planning-record';

/** Hours, planning and filament (boards F15 to F18 and F29). */
@Component({
  selector: 'app-planning-page',
  imports: [LoadContent, LoadSkeleton, LoadState, PlanningForm, SettingsFrame, SkeletonRows],
  providers: [PlanningRecord],
  template: `
    <app-settings-frame phoneTitle="Hours and planning" first="hours">
      <app-load-state
        [resource]="record.resource"
        failedTitle="Your settings didn’t load"
        safeText="They are safe. The app can’t reach its database."
        what="Loading your settings"
      >
        <ng-template appLoadSkeleton>
          <div class="col g48" role="status" aria-label="Loading settings">
            <app-skeleton-rows [count]="4" />
            <app-skeleton-rows [count]="3" />
          </div>
        </ng-template>

        <ng-template appLoadContent>
          <app-planning-form />
        </ng-template>
      </app-load-state>
    </app-settings-frame>
  `,
})
export class PlanningPage {
  protected readonly record = inject(PlanningRecord);
}
