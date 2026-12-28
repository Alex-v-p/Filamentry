/** The most important alert to look at (boards C1 and C39.2). The server chooses it. */
import { Component, computed, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { alertLinks } from '../data/alert-links';
import type { AlertCategory, InboxRow } from '../data/alert-types';
import { keepAlertUnits } from '../text/alert-text';
import { rowTime } from '../text/alert-time';
import { AlertAction } from './alert-action';
import { pictureUrl } from './alert-row';

const KICKERS: Partial<Record<AlertCategory, string>> = {
  visual_failure: 'Possible problem',
  printer_failure: 'Reported by the printer',
  needs_attention: 'Printer needs you',
};

@Component({
  selector: 'app-large-alert',
  imports: [AlertAction, DemoMark, RouterLink],
  host: { class: 'panel flex flex-wrap items-start gap-4 p-4' },
  template: `
    @if (picture(); as url) {
      <a
        class="tile block aspect-video w-[520px] max-w-full overflow-hidden"
        tabindex="-1"
        aria-hidden="true"
        [routerLink]="reviewLink()"
      >
        <img class="h-full w-full object-cover" alt="" [src]="url" />
      </a>
    }

    <div class="col g8 min-w-64 flex-1 items-start">
      <p class="s b">{{ kicker() }}</p>

      <h2 class="t1 [overflow-wrap:anywhere]">{{ keepUnits(row().title) }}</h2>

      <app-demo-mark [demo]="row().is_demo" />

      @if (row().text) {
        <p>{{ keepUnits(row().text) }}</p>
      }

      <p class="s m">{{ aside() }}</p>

      <p class="s m">{{ time() }}</p>

      <div class="row g8 wrap">
        <app-alert-action primary [row]="row()" [label]="label()" />

        @if (!picture()) {
          <button type="button" class="btn" (click)="details.emit($any($event.currentTarget))">
            Details
          </button>
        }
      </div>
    </div>
  `,
})
export class LargeAlert {
  protected readonly keepUnits = keepAlertUnits;

  readonly row = input.required<InboxRow>();

  readonly details = output<HTMLElement>();

  protected readonly picture = computed(() => {
    const picture = this.row().picture;

    return picture && !picture.gone_at ? pictureUrl(picture.id) : null;
  });

  protected readonly reviewLink = computed(() => alertLinks.review(this.row().id));

  protected readonly kicker = computed(() => KICKERS[this.row().category] ?? '');

  protected readonly time = computed(() => rowTime(this.row()));

  protected readonly label = computed(() =>
    this.row().action === 'review' && this.picture() ? 'Look at the pictures' : undefined,
  );

  protected readonly aside = computed(() => {
    const row = this.row();
    const print = row.subjects.find((subject) => subject.kind === 'attempt')?.name;

    switch (row.category) {
      case 'visual_failure':
        return `${print ? `${print}. ` : ''}The camera can be wrong, so have a look yourself.`;
      case 'printer_failure':
        return 'Your spools and plan stay as they are until you note the result.';
      case 'needs_attention':
        return 'Filamentry can’t continue the print.';
      default:
        return '';
    }
  });
}
