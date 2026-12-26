/** What is known about an ended print: who said so, what was seen and not, and its model. */
import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { parseInstant } from '../../../core/format/instant';
import { formatDuration } from '../../../core/format/duration';
import { Status, StatusKind } from '../../../shared/ui/feedback/status';
import type { IconName } from '../../../shared/ui/icon/icons';
import { printerLinks } from '../printer-links';
import type { PrintData, StretchData } from './page-types';
import type { HeadlineState } from './print-headline';
import { notSeenText } from './not-seen';
import { clockTime } from './words';

interface Fact {
  name: string;

  value: string;
}

/** Without a seen end there is none: the printer didn't report how that print ended. */
const BADGES: Partial<Record<HeadlineState, { kind: StatusKind; icon: IconName }>> = {
  finished: { kind: 'ok', icon: 'check' },
  failed: { kind: 'bad', icon: 'x' },
  cancelled: { kind: 'none', icon: 'x' },
};

/** Between two moments, or null when one of them isn't known. */
function lasted(from: string | null, to: string | null): string | null {
  const start = parseInstant(from);
  const end = parseInstant(to);

  return start === null || end === null ? null : formatDuration((end - start) / 1000);
}

@Component({
  selector: 'app-ended-facts',
  imports: [RouterLink, Status],
  host: { class: 'col g12' },
  template: `
    @if (badge(); as badge) {
      <app-status [kind]="badge.kind" [icon]="badge.icon" words="Reported by the printer" />
    }

    <dl class="kv">
      @for (fact of facts(); track fact.name) {
        <dt>{{ fact.name }}</dt>
        <dd>{{ fact.value }}</dd>
      }

      <dt>Model</dt>
      <dd>
        @if (modelNames(); as names) {
          {{ names }}
        } @else {
          Not linked.
          <a class="link" [routerLink]="links.printModel(print().id)">Choose a model</a>
        }
      </dd>
    </dl>
  `,
})
export class EndedFacts {
  readonly print = input.required<PrintData>();

  readonly state = input.required<HeadlineState>();

  /** What happened during the print; null when that couldn't be loaded, undefined while loading. */
  readonly stretches = input.required<readonly StretchData[] | null | undefined>();

  /**
   * The code that the printer sends while it still reports this failure. One that came together
   * with the failure isn't in the print's own stretches. Null for any code sent later.
   */
  readonly codeOfFailure = input<string | null>(null);

  protected readonly links = printerLinks;

  protected readonly badge = computed(() => BADGES[this.state()]);

  /** Exactly as the printer sent it during this print, the last one when there were more. */
  private readonly errorCode = computed(() => {
    const codes = (this.stretches() ?? [])
      .filter((stretch) => stretch.kind === 'error_code')
      .map((stretch) => stretch.values['code']);

    return codes.at(-1) ?? this.codeOfFailure();
  });

  protected readonly modelNames = computed(() => {
    const names = this.print()
      .contents.map((content) => content.model_name)
      .filter((name) => name !== null);

    return [...new Set(names)].join(', ') || null;
  });

  protected readonly facts = computed<Fact[]>(() => {
    const print = this.print();
    const facts: Fact[] = [];
    const reportedAt = print.ended_by;

    if (reportedAt !== null && this.state() !== 'ended_unknown') {
      facts.push({ name: 'Reported', value: `${clockTime(reportedAt)}, by the printer itself` });
    }

    const timeFact = this.timeFact();

    if (timeFact) {
      facts.push(timeFact);
    }

    const notSeen = this.notSeen();

    if (notSeen) {
      facts.push({ name: 'Not seen', value: notSeen });
    }

    const errorCode = this.errorCode();

    if (errorCode !== null) {
      facts.push({ name: 'Error code', value: errorCode });
    }

    return facts;
  });

  /** Without the stretches nobody knows whether there were gaps, so it never looks complete. */
  private notSeen(): string | null {
    const stretches = this.stretches();
    const text = notSeenText(this.print(), this.state(), stretches ?? []);

    if (stretches !== null) {
      return text;
    }

    return text === null ? 'Unknown' : `${text} Whether there were other gaps is unknown.`;
  }

  /** "Print time" when start and end were seen, else "At least" what was seen printing. */
  private timeFact(): Fact | null {
    const print = this.print();
    const isExact = print.end_seen && !print.joined_late;
    const until = print.end_seen ? print.ended_by : print.ended_after;
    const duration = lasted(print.started_at, until);

    if (duration === null) {
      return null;
    }

    const span = `${clockTime(print.started_at)} to ${clockTime(until)}`;

    return isExact
      ? { name: 'Print time', value: `${duration}, ${span}` }
      : { name: 'Seen printing', value: `At least ${duration}, ${span}` };
  }
}
