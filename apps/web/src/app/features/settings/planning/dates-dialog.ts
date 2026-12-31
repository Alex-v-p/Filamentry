import { Component, computed, inject } from '@angular/core';
import { FormField, SchemaPathTree, required, validate } from '@angular/forms/signals';
import { Router } from '@angular/router';
import { map, of, switchMap, throwError } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import {
  DateField,
  EditFormDirective,
  FieldDescriptions,
  FieldRefusals,
  SubmitFieldDirective,
  SubmitSummary,
  SegmentedField,
  TimeField,
  createEditForm,
} from '../../../shared/ui/forms';
import { daysBetween } from '../../../shared/ui/forms/values/local-time';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { openOnPage } from '../open-again';
import { DatesView, shortRange } from './date-words';
import { DatesChanges } from './dates-changes';
import { asleepAtEnd, asleepAtStart } from './sleep-rules';

type DatesSaved = components['schemas']['DatesSaved'];

export interface DatesDialogData {
  /** The dates to change; null adds new ones. */
  dates: DatesView | null;

  /** The first day new dates can start, on the planner's clock. */
  today: string;
}

const ADDRESS = '/settings/planning';

interface DatesModel {
  kind: 'away' | 'home';
  firstDay: string | null;
  fromTime: string | null;
  lastDay: string | null;
  untilTime: string | null;
}

const FIELDS: FieldDescriptions<DatesModel> = {
  kind: { label: 'Kind', noun: 'the kind' },
  firstDay: { label: 'From', noun: 'the first day' },
  fromTime: { label: 'Time', noun: 'the start time' },
  lastDay: { label: 'Until', noun: 'the last day' },
  untilTime: { label: 'Time', noun: 'the end time' },
};

const SERVER_FIELDS: Readonly<Record<string, keyof DatesModel>> = {
  first_day: 'firstDay',
  from_time: 'fromTime',
  last_day: 'lastDay',
  until_time: 'untilTime',
};

const EMPTY: DatesModel = {
  kind: 'away',
  firstDay: null,
  fromTime: null,
  lastDay: null,
  untilTime: null,
};

function modelOf(dates: DatesView): DatesModel {
  return {
    kind: dates.kind,
    firstDay: dates.first_day,
    fromTime: dates.from_time,
    lastDay: dates.last_day,
    untilTime: dates.until_time,
  };
}

function bodyOf(values: DatesModel) {
  return {
    kind: values.kind,
    first_day: values.firstDay!,
    from_time: values.fromTime!,
    last_day: values.lastDay!,
    until_time: values.untilTime!,
  };
}

function rules(path: SchemaPathTree<DatesModel>): void {
  required(path.firstDay, { message: 'Choose a day.' });
  required(path.fromTime, { message: 'Enter a time.' });
  required(path.lastDay, { message: 'Choose a day.' });
  required(path.untilTime, { message: 'Enter a time.' });

  validate(path.lastDay, ({ value, valueOf }) => {
    const first = valueOf(path.firstDay);
    const last = value();

    if (first === null || last === null) {
      return null;
    }

    const isAway = valueOf(path.kind) === 'away';
    const from = valueOf(path.fromTime);
    const until = valueOf(path.untilTime);
    const endsSameDay = isAway && first === last && !!from && !!until && until <= from;

    return last < first || endsSameDay
      ? { kind: 'order', message: 'This ends before it starts. Choose a later day.' }
      : null;
  });
}

/** "Add dates" and "Change dates" (F17.8 to F17.10, F17.19 and F17.22). */
@Component({
  selector: 'app-dates-dialog',
  imports: [
    Button,
    DateField,
    EditFormDirective,
    FormField,
    SubmitFieldDirective,
    SubmitSummary,
    SegmentedField,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TimeField,
  ],
  templateUrl: './dates-dialog.html',
})
export class DatesDialog {
  private readonly api = inject(ApiClient);

  private readonly changes = inject(DatesChanges);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  protected readonly connection = inject(Connection);

  protected readonly surface = injectSurface<DatesDialogData>();

  private readonly data = this.surface.data;

  private readonly existing = this.data.dates;

  protected readonly today = this.data.today;

  protected readonly kinds = [
    { value: 'away' as const, text: 'I’m away' },
    { value: 'home' as const, text: 'Home at other times' },
  ];

  protected readonly submitText = this.existing ? 'Save dates' : 'Add dates';

  /** Dates that already started keep their start. */
  protected readonly startIsFixed = !!this.existing && this.existing.first_day < this.today;

  protected readonly editForm = createEditForm<DatesModel, DatesSaved>({
    id: this.existing ? `planner-dates-${this.existing.id}` : 'planner-dates-new',
    fields: FIELDS,
    record: {
      values: this.existing ? modelOf(this.existing) : EMPTY,
      version: this.existing?.version ?? null,
    },
    rules,
    send: ({ values, version, idempotencyKey }) =>
      this.existing
        ? this.api.put('/api/v1/planner/dates/{date_id}', {
            path: { date_id: this.existing.id },
            body: { ...bodyOf(values), version: version! },
            idempotencyKey,
          })
        : this.api.post('/api/v1/planner/dates', { body: bodyOf(values), idempotencyKey }),
    readStored: (result) => of(result as unknown as DatesSaved),
    readCurrent: () => this.readCurrent(),
    explain: (problem) => this.explain(problem),
    onSaved: () => this.done(),
    whenClosed: {
      name: () => 'These dates',
      about: 'Planning dates',
      address: ADDRESS,
      reopen: () =>
        void openOnPage(this.router, ADDRESS, () => openDatesDialog(this.surfaces, this.data)),
      saved: () => this.changes.changed(),
    },
  });

  /** "You filled in dates from 24 to 25 January. They aren’t saved yet." */
  protected readonly unsaved = computed(() => {
    // Without an answer nobody knows whether they are saved, so nothing is asked.
    if (!this.editForm.changed() || this.editForm.noAnswer()) {
      return null;
    }

    const { firstDay, lastDay } = this.editForm.values();
    const range =
      firstDay && lastDay && firstDay <= lastDay ? ` from ${shortRange(firstDay, lastDay)}` : '';

    return `You filled in dates${range}. They aren’t saved yet.`;
  });

  /** What the chosen kind means, under the fields. */
  protected readonly meaning = computed(() => {
    const { kind, firstDay, lastDay, fromTime, untilTime } = this.editForm.values();

    if (kind === 'away') {
      return 'No swaps in this time. Prints that are already running go on.';
    }

    if (!firstDay || !lastDay || !fromTime || !untilTime || lastDay < firstDay) {
      return 'These hours replace your weekly hours on each of these days.';
    }

    const count = daysBetween(firstDay, lastDay) + 1;
    const days = count === 1 ? 'that day' : `each of these ${count} days`;

    return `${fromTime} to ${untilTime} on ${days}, in place of your weekly hours.`;
  });

  private done(): void {
    this.changes.changed();
    this.surface.close();
  }

  private readCurrent() {
    return this.api.get('/api/v1/planner/dates', { query: { limit: 100 } }).pipe(
      switchMap((page) => {
        const found = page.items.find((item) => item.id === this.existing?.id);

        return found
          ? of(found)
          : throwError(
              () =>
                new ApiProblem({
                  kind: 'problem',
                  status: 404,
                  code: 'not_found',
                  detail: 'These dates no longer exist.',
                }),
            );
      }),
      map((dates) => ({ values: modelOf(dates), version: dates.version, changedAt: null })),
    );
  }

  private explain(problem: ApiProblem): FieldRefusals<DatesModel> | null {
    const mistakes = problem.fieldErrors.flatMap(({ field }) => {
      const key = problem.code === 'asleep_at_end' ? 'untilTime' : SERVER_FIELDS[field];

      return key ? [[key, { message: messageOf(problem) }] as const] : [];
    });

    return mistakes.length > 0 ? Object.fromEntries(mistakes) : null;
  }
}

function messageOf(problem: ApiProblem): string {
  const { first_day: first, last_day: last } = problem.context;
  const { sleep_from: sleepFrom, sleep_until: sleepUntil } = problem.context;

  if (problem.code === 'dates_overlap' && typeof first === 'string' && typeof last === 'string') {
    return `These dates overlap with ${shortRange(first, last)}.`;
  }

  if (problem.code === 'asleep_at_start' && typeof sleepUntil === 'string') {
    return asleepAtStart(sleepUntil);
  }

  if (problem.code === 'asleep_at_end' && typeof sleepFrom === 'string') {
    return asleepAtEnd(sleepFrom);
  }

  return problem.detail;
}

export function openDatesDialog(
  surfaces: Surfaces,
  data: DatesDialogData,
  origin?: HTMLElement,
): void {
  surfaces.open<DatesDialog, DatesDialogData>(DatesDialog, {
    kind: 'dialog',
    title: data.dates ? 'Change dates' : 'Add dates',
    origin,
    data,
  });
}
