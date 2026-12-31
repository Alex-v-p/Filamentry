/** Boards P12.14 to P12.29: upper limits, the word "Demo" on sample items and the totals. */
import { Component, signal } from '@angular/core';

import { DemoState } from '../../core/demo/demo-state';
import { formatGramsAmount } from '../../shared/ui/numbers/amounts';
import { atMostAmount } from '../../shared/ui/numbers/certainty';
import { DemoMark } from '../../shared/ui/numbers/demo-mark';
import {
  countWithDemo,
  demoShare,
  noneOfYourOwn,
  totalWithoutSamples,
} from '../../shared/ui/numbers/demo-text';
import { TimeText } from '../../shared/ui/numbers/time-text';
import { WeightAgeText } from '../../shared/ui/numbers/weight-age';
import { PatternCell } from './lists-patterns-cell';

const SPOOLS = { one: 'spool', many: 'spools' };

/** As with an own printer: marks on, and the recording's dates written in full. */
const OWN_PRINTER: Pick<DemoState, 'strip' | 'showsMarks' | 'usesFullDates'> = {
  strip: signal('own-printer'),
  showsMarks: signal(true),
  usesFullDates: signal(true),
};

@Component({
  selector: 'app-lists-patterns-demo',
  imports: [DemoMark, PatternCell, TimeText, WeightAgeText],
  providers: [{ provide: DemoState, useValue: OWN_PRINTER }],
  template: `
    <app-pattern-cell
      heading="14 and 15. At most, probably empty"
      explains="An upper limit, and a sum that ends below zero."
    >
      <p>{{ atMost }}</p>
      <p>{{ empty }}</p>
      <p>{{ used }} used</p>
      <p><app-time capital [value]="today" timeStyle="moment" /></p>
    </app-pattern-cell>

    <app-pattern-cell
      heading="16 to 27. The word Demo"
      explains="Right after the name. With another source the dates are full."
    >
      <p class="row g8 wrap">
        <span class="b">Cable comb, 7 slots</span>
        <app-demo-mark [demo]="true" />
      </p>
      <p class="s m"><app-time demo value="2026-01-15T18:16:00Z" /></p>
      <p class="s m"><app-weight-age demo measuredAt="2026-01-15T12:00:00Z" /></p>
    </app-pattern-cell>

    <app-pattern-cell heading="28 and 29. Totals" explains="Say what is left out.">
      <p>{{ total }}</p>
      <p>{{ count }}</p>
      <p>Printed 3 times, {{ share }}</p>
      <p>{{ none }}</p>
    </app-pattern-cell>
  `,
  host: { class: 'grid items-start gap-x-8 gap-y-10 md:grid-cols-3' },
})
export class ListsPatternsDemo {
  protected readonly atMost = atMostAmount('192');

  protected readonly empty = formatGramsAmount('-4');

  protected readonly used = formatGramsAmount('12.70', 'used');

  protected readonly today = new Date().toISOString();

  protected readonly total = totalWithoutSamples('640 g', 7, SPOOLS);

  protected readonly count = countWithDemo(8, 7, SPOOLS);

  protected readonly share = demoShare(2);

  protected readonly none = noneOfYourOwn(SPOOLS);
}
