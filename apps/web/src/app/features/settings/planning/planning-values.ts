/*
 * The typed values of the settings page "Hours and planning" and "Filament": how they are read from
 * and sent to the server, and how changes are named and counted (docs/design/D9.md, "Behaviour:
 * settings"). The two switches are not part of it: they save at once.
 */
import type { components } from '../../../core/api/generated/api';
import type { FieldDescriptions } from '../../../shared/ui/forms';
import type { HoursRow } from '../../../shared/ui/forms/values/hours';

export type SettingsView = components['schemas']['SettingsView'];

export type SettingsRequest = components['schemas']['SettingsRequest'];

type HourLine = components['schemas']['HourLineBody'];

export interface SleepHours {
  from: string | null;
  to: string | null;
}

export interface PlanningValues {
  /** No rows: never set, or all removed. */
  weekday: readonly HoursRow[];
  weekend: readonly HoursRow[];
  sleep: SleepHours;
  finishLaterMin: number | null;
  swapMin: number | null;
  extraPercent: number | null;
  extraGrams: number | null;
  oldAfterDays: number | null;
}

/** The two switches of this page; they save on their own. */
export interface PlanSwitches {
  overnight: boolean;
  avoidNightEnds: boolean;
}

function rowsOf(lines: readonly HourLine[] | null): HoursRow[] {
  return (lines ?? []).map(({ start, end }) => ({ from: start, to: end }));
}

export function valuesOf(view: SettingsView): PlanningValues {
  return {
    weekday: rowsOf(view.weekday_hours),
    weekend: rowsOf(view.weekend_hours),
    sleep: { from: view.sleep_hours.start, to: view.sleep_hours.end },
    finishLaterMin: view.finish_later_s / 60,
    swapMin: view.swap_time_s / 60,
    extraPercent: Number(view.extra_percent),
    extraGrams: Number(view.extra_g),
    oldAfterDays: view.weigh_old_after_days,
  };
}

export function switchesOf(view: SettingsView): PlanSwitches {
  return {
    overnight: view.prints_may_run_overnight,
    avoidNightEnds: view.avoid_night_ends,
  };
}

/** Hours that were never set stay "not set" (null) while there are no rows. */
function linesOf(rows: readonly HoursRow[], saved: readonly HourLine[] | null): HourLine[] | null {
  if (rows.length === 0 && saved === null) {
    return null;
  }

  return rows.map(({ from, to }) => ({ start: from, end: to }));
}

/**
 * The whole record, as the server takes it. `values` must have passed the rules of the form, which
 * leave no number empty.
 */
export function requestOf(
  values: PlanningValues,
  switches: PlanSwitches,
  current: SettingsView,
  version: number,
): SettingsRequest {
  return {
    weekday_hours: linesOf(values.weekday, current.weekday_hours),
    weekend_hours: linesOf(values.weekend, current.weekend_hours),
    sleep_hours: { start: values.sleep.from!, end: values.sleep.to! },
    prints_may_run_overnight: switches.overnight,
    avoid_night_ends: switches.avoidNightEnds,
    finish_later_s: values.finishLaterMin! * 60,
    swap_time_s: values.swapMin! * 60,
    extra_percent: String(values.extraPercent),
    extra_g: String(values.extraGrams),
    weigh_old_after_days: values.oldAfterDays!,
    version,
  };
}

function hoursText(rows: readonly HoursRow[]): string {
  return rows.length === 0 ? 'Not set' : rows.map((row) => `${row.from} to ${row.to}`).join(', ');
}

function withUnit(unit: string): (value: number | null) => string {
  return (value) => (value === null ? 'Unknown' : `${value} ${unit}`);
}

export const PLANNING_FIELDS: FieldDescriptions<PlanningValues> = {
  weekday: {
    label: 'Monday to Friday',
    noun: 'your weekday hours',
    plural: true,
    show: hoursText,
  },
  weekend: {
    label: 'Saturday and Sunday',
    noun: 'your weekend hours',
    plural: true,
    show: hoursText,
  },
  sleep: {
    label: 'Asleep, every night',
    noun: 'your sleep hours',
    plural: true,
    show: ({ from, to }) => `${from} to ${to}`,
  },
  finishLaterMin: {
    label: 'Finish later to save a visit',
    noun: 'the time to finish later',
    show: withUnit('min'),
  },
  swapMin: { label: 'Time for a swap', noun: 'the swap time', show: withUnit('min') },
  extraPercent: {
    label: 'Extra on top of the estimate',
    noun: 'the extra on top',
    show: withUnit('%'),
  },
  extraGrams: { label: 'Plus a fixed amount', noun: 'the fixed amount', show: withUnit('g') },
  oldAfterDays: {
    label: 'Call a weighing old after',
    noun: 'the age of an old weighing',
    show: withUnit('days'),
  },
};

/** Equal lines don't count, wherever they stand; each other line was added, removed or changed. */
function countLines(before: readonly HoursRow[], after: readonly HoursRow[]): number {
  const added = [...after];

  const removed = before.filter((line) => {
    const index = added.findIndex(({ from, to }) => from === line.from && to === line.to);

    if (index >= 0) {
      added.splice(index, 1);
    }

    return index < 0;
  });

  return Math.max(removed.length, added.length);
}

/** "Save changes" counts fields; one added, removed or changed line of hours counts as 1. */
export function countChanges(saved: PlanningValues, typed: PlanningValues): number {
  const others = [
    saved.sleep.from !== typed.sleep.from || saved.sleep.to !== typed.sleep.to,
    saved.finishLaterMin !== typed.finishLaterMin,
    saved.swapMin !== typed.swapMin,
    saved.extraPercent !== typed.extraPercent,
    saved.extraGrams !== typed.extraGrams,
    saved.oldAfterDays !== typed.oldAfterDays,
  ].filter(Boolean).length;

  return (
    countLines(saved.weekday, typed.weekday) + countLines(saved.weekend, typed.weekend) + others
  );
}
