/** Grey shapes in the page's own layout: boards G62 and G66. */
import { Component } from '@angular/core';

import { SkeletonTile } from '../../../shared/ui/feedback';

@Component({
  selector: 'app-library-skeleton',
  imports: [SkeletonTile],
  host: { class: 'block', 'aria-hidden': 'true' },
  template: `
    <div
      class="grid grid-cols-2 gap-x-3.5 gap-y-6 sm:grid-cols-3 min-[900px]:grid-cols-2 min-[900px]:gap-x-6 min-[1100px]:grid-cols-3"
    >
      @for (tile of tiles; track tile) {
        <app-skeleton-tile />
      }
    </div>
  `,
})
export class LibrarySkeleton {
  protected readonly tiles = [0, 1, 2, 3, 4, 5];
}
