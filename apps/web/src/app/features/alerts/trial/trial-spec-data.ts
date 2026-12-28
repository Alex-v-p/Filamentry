import type { Figures, Picture, Trial, TrialPageData } from './trial-words';

export const medium: Figures = {
  by_kind: [{ kind: 'loose_strands', failures: 4, found: 3 }],
  failures: 12,
  failures_found: 9,
  failures_not_checked: 1,
  false_alarms: 2,
  false_alarms_per_hour: 0.4,
  fine_s: 16_200,
  not_recognised: 4,
  problem_pictures: 44,
  sensitivity: 'normal',
  turn_on_blocked_by: 'example_only',
  usual_delay_s: 60,
};

export const example: Trial = {
  id: 'example',
  kind: 'sample',
  is_example: true,
  state: 'result',
  counts: {
    added_since_result: 0,
    failures: 12,
    labelled: 640,
    left_out: 0,
    not_labelled: 0,
    pictures: 640,
    single_problem_pictures: 0,
    skipped: 0,
    without_time: 0,
  },
  current_run: null,
  expected_run_s: null,
  run_blocked_by: null,
  change_blocked_by: null,
  usual_gap_s: null,
  result: {
    checked: 612,
    not_checked: 28,
    not_checked_reasons: [{ count: 28, reason: 'model_timeout' }],
    persistence_s: 30,
    model_changed_since: false,
    run: {
      id: 'sample-run',
      state: 'finished',
      done: 640,
      total: 640,
      finished_at: null,
      started_at: null,
      left_s: null,
      model_version: null,
      sample: true,
      stop_reason: null,
    },
    figures: [
      {
        ...medium,
        sensitivity: 'low',
        failures_found: 6,
        false_alarms: 0,
        false_alarms_per_hour: 0,
      },
      medium,
      {
        ...medium,
        sensitivity: 'high',
        failures_found: 11,
        false_alarms: 9,
        false_alarms_per_hour: 2,
      },
    ],
  },
};

export const examplePage: TrialPageData = {
  with_result: example,
  new: null,
  has_saved_pictures: false,
  sample_pictures: 640,
};

export const draft: Trial = {
  ...example,
  id: 'own-draft',
  kind: 'own',
  result: null,
  is_example: false,
  state: 'preparing',
  counts: { ...example.counts, failures: 0, labelled: 0, not_labelled: 2, pictures: 2 },
  run_blocked_by: 'ai_off',
};

export const ownPage: TrialPageData = { ...examplePage, with_result: null, new: draft };

export function picture(id: string, position: number): Picture {
  return {
    id,
    position,
    origin: 'owner_file',
    taken_at: null,
    label: null,
    file_name: id + '.jpg',
    skipped: false,
    left_out: false,
  };
}
