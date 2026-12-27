import type { components } from '../../core/api/generated/api';

export type QuestionCode = components['schemas']['QuestionCode'];

/** One title per question page of D3. */
const TITLES: Record<QuestionCode, string> = {
  same_file: 'You already have this file',
  same_project: 'This project is in your library',
  same_shape: 'This belongs to a model you have',
  close_shape: 'This looks like a model you have',
  shape_for_model: 'A shape for a model you have',
  which_plate: 'Which plate is this?',
  saved_link: 'This matches a saved link',
  which_model: 'Which model is this for?',
  plate_per_file: 'Which plate is each .gcode?',
  which_part: 'Which part is which?',
  new_plate_contents: 'What is on the new plate?',
  which_project: 'Which one is your project now?',
  shape_sliced: 'Is this the shape you sliced?',
  keep_or_new_figures: 'Which figures should count?',
  tick_sliced_as_now: 'Did you slice the plate as it is now?',
};

export function questionTitle(code: QuestionCode): string {
  return TITLES[code];
}
