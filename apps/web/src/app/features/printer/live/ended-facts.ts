/** What is known about an ended print: who said so, what was seen and not, and its model. */
import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { parseInstant } from '../../../core/format/instant';
import { formatDuration } from '../../../core/format/duration';
import { Status } from '../../../shared/ui/feedback/status';
import { printerLinks } from '../printer-links';
import type { PrintData, StretchData } from './page-types';
import type { HeadlineState } from './print-headline';
import { notSeenText } from './not-seen';
import { clockTime } from './words';

interface Fact {
  name: string;

  value: string;
}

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
    <app-status kind="ok" icon="check" words="Reported by the printer" />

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

  readonly stretches = input.required<readonly StretchData[]>();

  /** Exactly as the printer sends it now. */
  readonly errorCode = input<string | null>(null);

  protected readonly links = printerLinks;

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

    const notSeen = notSeenText(print, this.state(), this.stretches());

    if (notSeen) {
      facts.push({ name: 'Not seen', value: notSeen });
    }

    if (this.errorCode() !== null) {
      facts.push({ name: 'Error code', value: this.errorCode()! });
    }

    return facts;
  });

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
