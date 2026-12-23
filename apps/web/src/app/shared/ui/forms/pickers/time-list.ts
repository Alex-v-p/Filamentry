import { Component, WritableSignal, signal } from '@angular/core';

import {
  PickList,
  PickListState,
  PickResult,
  SurfaceFrame,
  SurfaceOpener,
  SurfaceRef,
  injectSurface,
} from '../../surface';
import { LocalTime, minutesOf, timeOfMinutes } from '../values/local-time';
import { SheetField } from './sheet-field';

const LIST_STEP_MINUTES = 15;
const DAY_MINUTES = 24 * 60;

export interface TimeListOptions {
  label: string;

  /** The field: the list opens below it. */
  origin: HTMLElement;

  selected: LocalTime | null;

  /** Where the list opens when no time is chosen. */
  now: LocalTime;

  /** An end may be 24:00. */
  isEnd: boolean;

  /** The text of the field, to type in on top of the sheet on a phone. */
  fieldText?: WritableSignal<string>;

  /** The field takes over what is typed while its list is open. */
  typeInstead: (typed: string) => void;
}

interface TimeListData {
  state: PickListState<LocalTime>;
  selected: LocalTime | null;
  startAt: LocalTime;
  fieldText?: WritableSignal<string>;
  typeInstead: (typed: string) => void;
}

@Component({
  selector: 'app-time-list',
  imports: [PickList, SheetField, SurfaceFrame],
  template: `
    <app-surface-frame>
      @if (surface.form() === 'sheet' && surface.data.fieldText; as fieldText) {
        <app-sheet-field [label]="surface.title" [fieldText]="fieldText" (done)="surface.close()" />
      }

      <app-pick-list
        [class.-mx-3]="surface.form() === 'sheet'"
        [title]="surface.title"
        [state]="surface.data.state"
        [chosen]="chosen"
        [searchable]="false"
        [startAt]="surface.data.startAt"
        [typeInstead]="surface.data.typeInstead"
        (picked)="surface.close({ picked: $event })"
      />
    </app-surface-frame>
  `,
})
class TimeList {
  protected readonly surface = injectSurface<TimeListData, PickResult<LocalTime>>();

  protected readonly chosen =
    this.surface.data.selected === null ? [] : [this.surface.data.selected];
}

/** The times per 15 minutes. It opens at the current value, else at the last quarter before now. */
export function openTimeList(
  surfaces: SurfaceOpener,
  { label, origin, selected, now, isEnd, fieldText, typeInstead }: TimeListOptions,
): SurfaceRef<PickResult<LocalTime>> {
  const last = isEnd ? DAY_MINUTES : DAY_MINUTES - LIST_STEP_MINUTES;
  const times = Array.from({ length: last / LIST_STEP_MINUTES + 1 }, (_, index) => {
    const time = timeOfMinutes(index * LIST_STEP_MINUTES);

    return { value: time, text: time };
  });
  const start = minutesOf(selected ?? now);

  return surfaces.open<TimeList, TimeListData, PickResult<LocalTime>>(TimeList, {
    kind: 'list',
    title: label,
    origin,
    data: {
      state: { status: 'ready', options: times },
      selected,
      startAt: timeOfMinutes(start - (start % LIST_STEP_MINUTES)),
      fieldText,
      typeInstead,
    },
  });
}
