/*
 * The values of the planner's rules page: the whole record of Settings, the switches that save at
 * once there, and the exceptions for plates that can never fit between two nights.
 */
import type { FieldDescriptions } from '../../../shared/ui/forms';
import {
  PLANNING_FIELDS,
  PlanningValues,
  SettingsRequest,
  SettingsView,
  requestOf,
  valuesOf,
} from '../../settings/planning/planning-values';

export interface RulesValues extends PlanningValues {
  overnight: boolean;
  avoidNightEnds: boolean;
  fewerLoads: boolean;
  avoidLeftovers: boolean;
  /** Plates that may print at night although prints may not. */
  alwaysOvernight: readonly string[];
}

export function rulesValuesOf(
  view: SettingsView,
  alwaysOvernight: readonly string[] = [],
): RulesValues {
  return {
    ...valuesOf(view),
    overnight: view.prints_may_run_overnight,
    avoidNightEnds: view.avoid_night_ends,
    fewerLoads: view.fewer_loads,
    avoidLeftovers: view.avoid_leftovers,
    alwaysOvernight,
  };
}

export function rulesRequestOf(
  values: RulesValues,
  current: SettingsView,
  version: number,
): SettingsRequest {
  const switches = { overnight: values.overnight, avoidNightEnds: values.avoidNightEnds };

  return {
    ...requestOf(values, switches, current, version),
    fewer_loads: values.fewerLoads,
    avoid_leftovers: values.avoidLeftovers,
  };
}

const onOff = (value: boolean) => (value ? 'On' : 'Off');

export const RULES_FIELDS: FieldDescriptions<RulesValues> = {
  ...(PLANNING_FIELDS as FieldDescriptions<PlanningValues>),
  overnight: { label: 'Prints may run overnight', noun: 'printing overnight', show: onOff },
  avoidNightEnds: {
    label: 'Avoid prints that end at night',
    noun: 'the wish about night ends',
    show: onOff,
  },
  fewerLoads: {
    label: 'Change spools less often',
    noun: 'the wish about spool changes',
    show: onOff,
  },
  avoidLeftovers: {
    label: 'Avoid small leftovers',
    noun: 'the wish about leftovers',
    show: onOff,
  },
  alwaysOvernight: {
    label: 'May print at night',
    noun: 'the exceptions for plates',
    plural: true,
    show: (ids) => `${ids.length} plates`,
  },
};
