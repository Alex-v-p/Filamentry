import { Component, computed, inject, input, signal } from '@angular/core';

import { ApiProblem } from '../../../core/api/problem';
import { DISPLAY_TIME_ZONE } from '../../../core/format/instant';
import { Clipboard } from './clipboard';

export interface TechnicalFacts {
  when: string;
  what: string;
  answer: string;
  reference: string | null;
}

const WHEN_FORMAT = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  weekday: 'short',
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
});

/**
 * Only the status, the error code and the reference: never the message of the error, which
 * could name an address or a path.
 */
export function technicalFacts(
  problem: ApiProblem | null,
  what: string,
  atMs: number,
): TechnicalFacts {
  const status = problem?.status ? `${problem.status}, ` : '';
  const code = problem?.code.replaceAll('_', ' ') ?? 'no answer';
  const parts = Object.fromEntries(
    WHEN_FORMAT.formatToParts(atMs).map((part) => [part.type, part.value]),
  );
  const time = `${parts['hour']}:${parts['minute']}:${parts['second']}`;

  return {
    when: `${parts['weekday']} ${parts['day']} ${parts['month']}, ${time}`,
    what,
    answer: status + code,
    reference: problem?.correlationId ?? null,
  };
}

@Component({
  selector: 'app-technical-details',
  host: { class: 'col g12' },
  template: `
    <p class="b">Technical details</p>

    <dl class="kv s">
      <dt>When</dt>
      <dd>{{ facts().when }}</dd>

      <dt>What</dt>
      <dd>{{ facts().what }}</dd>

      <dt>Answer</dt>
      <dd>{{ facts().answer }}</dd>

      <dt>Reference</dt>
      <dd>{{ facts().reference ?? 'Unknown' }}</dd>
    </dl>

    <div class="row g12">
      <button type="button" class="btn sm" (click)="copy()">Copy details</button>

      <span class="s m" role="status">{{ copied() ? 'Details copied' : '' }}</span>
    </div>

    @if (copyFailed()) {
      <p class="err-t" role="alert">Couldn’t copy. Select the text and copy it yourself.</p>
    }
  `,
})
export class TechnicalDetails {
  readonly facts = input.required<TechnicalFacts>();

  private readonly clipboard = inject(Clipboard);

  protected readonly copyFailed = signal(false);

  protected readonly copied = signal(false);

  private readonly text = computed(() => {
    const { when, what, answer, reference } = this.facts();

    return [
      `When: ${when}`,
      `What: ${what}`,
      `Answer: ${answer}`,
      `Reference: ${reference ?? 'Unknown'}`,
    ].join('\n');
  });

  protected async copy(): Promise<void> {
    this.copied.set(false);

    const isCopied = await this.clipboard.write(this.text());

    this.copied.set(isCopied);
    this.copyFailed.set(!isCopied);
  }
}
