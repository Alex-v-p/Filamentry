/** The fields of Started and Ended: a day and a time each, both optional. */
import {
  Component,
  computed,
  effect,
  input,
  linkedSignal,
  output,
  signal,
  untracked,
} from '@angular/core';
import { FormField, form } from '@angular/forms/signals';

import { DateField, SubmitFieldDirective, TimeField } from '../../ui/forms';
import type { MomentAnswer } from './answers';
import { MomentProblem, WhichMoment, isSameMoment, momentProblem } from './print-times';

export interface PrintMoments {
  started: MomentAnswer;

  ended: MomentAnswer;
}

export interface ChangedMoment {
  which: WhichMoment;

  moment: MomentAnswer;
}

@Component({
  selector: 'app-times-fields',
  imports: [DateField, FormField, SubmitFieldDirective, TimeField],
  host: { class: 'col g8' },
  template: `
    @for (row of rows(); track row.which) {
      <div class="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3">
        <app-date-field
          [appSubmitField]="row.which + '_at.day'"
          [submitTypedError]="fields[row.which].day().errors()[0]?.message ?? null"
          optional
          short
          [label]="row.label"
          [formField]="fields[row.which].day"
          [mistake]="row.problem?.day ?? null"
          (touch)="left(row.which)"
        />

        <app-time-field
          [appSubmitField]="row.which + '_at.time'"
          [submitTypedError]="fields[row.which].time().errors()[0]?.message ?? null"
          label="At"
          [formField]="fields[row.which].time"
          [mistake]="row.problem?.time ?? null"
          (touch)="left(row.which)"
        />
      </div>
    }
  `,
})
export class TimesFields {
  readonly times = input.required<PrintMoments>();

  /** Not while it still prints. */
  readonly hasEnd = input(true);

  readonly latestStart = input<number | null>(null);

  readonly latestEnd = input<number | null>(null);

  readonly startedProblem = input<MomentProblem | null>(null);

  readonly endedProblem = input<MomentProblem | null>(null);

  readonly changed = output<ChangedMoment>();

  /** A form of their own, because only a form knows about text that is no day or time. */
  private readonly model = linkedSignal(
    () => {
      const { started, ended } = this.times();

      return {
        started: { day: started.day, time: started.time },
        ended: { day: ended.day, time: ended.time },
      };
    },
    {
      equal: (first, second) =>
        isSameMoment(first.started, second.started) && isSameMoment(first.ended, second.ended),
    },
  );

  protected readonly fields = form(this.model);

  private readonly checked = signal({ started: false, ended: false });

  protected readonly rows = computed(() => {
    const started = {
      which: 'started' as const,
      label: 'Started',
      problem: this.startedProblem() ?? this.fieldProblem('started'),
    };
    const ended = {
      which: 'ended' as const,
      label: 'Ended',
      problem: this.endedProblem() ?? this.fieldProblem('ended'),
    };

    return this.hasEnd() ? [started, ended] : [started];
  });

  constructor() {
    this.tellChangesOf('started');
    this.tellChangesOf('ended');
  }

  protected left(which: WhichMoment): void {
    this.checked.update((checked) => ({ ...checked, [which]: true }));
  }

  private fieldProblem(which: WhichMoment): MomentProblem | null {
    const latest = which === 'started' ? this.latestStart() : this.latestEnd();

    return this.checked()[which] ? momentProblem(this.fieldMoment(which), latest) : null;
  }

  private fieldMoment(which: WhichMoment): MomentAnswer {
    return {
      ...this.model()[which],
      isUnreadable: this.fields[which]()
        .errorSummary()
        .some((error) => 'typed' in error),
    };
  }

  private tellChangesOf(which: WhichMoment): void {
    effect(() => {
      const moment = this.fieldMoment(which);

      untracked(() => {
        if (!isSameMoment(moment, this.times()[which])) {
          this.changed.emit({ which, moment });
        }
      });
    });
  }
}
