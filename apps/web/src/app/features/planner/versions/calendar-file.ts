import { DOCUMENT } from '@angular/common';
import { HttpClient, HttpResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { Button } from '../../../shared/ui/button/button';
import { Toasts } from '../../../shared/ui/toast';

const REMINDER_KEY = 'filamentry.planner.calendar-reminder';

const REMINDERS = [
  { minutes: 0, words: 'No reminder' },
  { minutes: 10, words: '10 min before' },
  { minutes: 30, words: '30 min before' },
  { minutes: 60, words: '1 hour before' },
];

const DEFAULT_REMINDER = 10;

/**
 * The server's file has no reminder, because which one you want is a choice of this device. It is
 * added to each entry here.
 */
export function withReminder(file: string, minutes: number): string {
  if (minutes === 0) {
    return file;
  }

  const alarm = [
    'BEGIN:VALARM',
    'ACTION:DISPLAY',
    'DESCRIPTION:Swap plates',
    `TRIGGER:-PT${minutes}M`,
    'END:VALARM',
  ].join('\r\n');

  return file.replace(/^END:VEVENT/gm, `${alarm}\r\nEND:VEVENT`);
}

export function fileName(disposition: string | null): string {
  return disposition?.match(/filename="([^"]+)"/)?.[1] ?? 'plan-visits.ics';
}

/** "Put the visits in your calendar" (board K20). Always about the accepted plan. */
@Component({
  selector: 'app-planner-calendar-file',
  imports: [Button],
  host: { class: 'panel col g16 p-6' },
  template: `
    <div>
      <h2 class="t2" id="calendar">Put the visits in your calendar</h2>

      <p class="m">
        A file for any calendar app. It doesn’t update itself, so download it again after you accept
        a change.
      </p>
    </div>

    <label class="col g4 max-w-[220px]">
      <span class="b">Remind me</span>

      <select class="input" (change)="choose($event)">
        @for (reminder of reminders; track reminder.minutes) {
          <option [value]="reminder.minutes" [selected]="reminder.minutes === minutes()">
            {{ reminder.words }}
          </option>
        }
      </select>
    </label>

    @if (failed()) {
      <p class="st bad" role="alert">The calendar file wasn’t made. Your plan is fine.</p>
    }

    <div>
      <button appButton kind="primary" [saving]="busy()" (click)="download()">
        {{ failed() ? 'Try again' : 'Download calendar file' }}
      </button>
    </div>
  `,
})
export class CalendarFile {
  private readonly http = inject(HttpClient);

  private readonly document = inject(DOCUMENT);

  private readonly toasts = inject(Toasts);

  protected readonly reminders = REMINDERS;

  protected readonly minutes = signal(storedReminder());

  protected readonly busy = signal(false);

  protected readonly failed = signal(false);

  protected choose(event: Event): void {
    const minutes = Number((event.target as HTMLSelectElement).value);

    this.minutes.set(minutes);

    try {
      localStorage.setItem(REMINDER_KEY, String(minutes));
    } catch {
      // Without storage the choice lasts as long as the page.
    }
  }

  protected async download(): Promise<void> {
    if (this.busy()) {
      return;
    }

    this.busy.set(true);
    this.failed.set(false);

    try {
      const response: HttpResponse<string> = await firstValueFrom(
        this.http.get('/api/v1/planner/calendar.ics', {
          observe: 'response',
          responseType: 'text',
        }),
      );
      const name = fileName(response.headers.get('Content-Disposition'));

      this.save(name, withReminder(response.body ?? '', this.minutes()));
      this.toasts.success(`${name} downloaded`);
    } catch {
      this.failed.set(true);
    } finally {
      this.busy.set(false);
    }
  }

  private save(name: string, text: string): void {
    const address = URL.createObjectURL(new Blob([text], { type: 'text/calendar' }));
    const link = this.document.createElement('a');

    link.href = address;
    link.download = name;
    link.click();
    URL.revokeObjectURL(address);
  }
}

function storedReminder(): number {
  try {
    const stored = localStorage.getItem(REMINDER_KEY);

    return stored === null ? DEFAULT_REMINDER : Number(stored);
  } catch {
    return DEFAULT_REMINDER;
  }
}
