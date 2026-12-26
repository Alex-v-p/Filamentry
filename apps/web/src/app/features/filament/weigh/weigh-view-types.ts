/** What the panel knows, and what it draws of that. */
import type { PrintInQuestion, WeighPreview, WeighedWhen } from './weigh-types';

export interface WeighState {
  /** The answer for what is in the fields; null while typing, offline or without a weight. */
  preview: WeighPreview | null;

  /**
   * The answer that a question was asked with, for the same weight. It keeps the radios on screen
   * while the server works out what the chosen answer does.
   */
  asked: WeighPreview | null;

  /** The print that the question "When did you weigh it?" is about, once it was asked. */
  running: PrintInQuestion | null;

  /** The print that the question "Save the grams with it?" is about, once it was asked. */
  measured: PrintInQuestion | null;

  when: WeighedWhen | null;

  useForPrint: boolean;

  /** Opened from the result form of this print. */
  printId: string | null;

  words: { save: string; cancel: string } | null;

  /** The numbered slot the spool is in. */
  slot: number | null;
}

export interface Fact {
  label: string;

  value: string;
}

export interface Choice {
  value: string;

  text: string;

  detail: string | null;
}

export interface Message {
  title: string;

  text: string | null;
}

export interface Choices {
  kind: 'when' | 'use';

  /** Above the radios, such as "This looks like 44 g used by Front hood and grille". */
  intro: Message | null;

  legend: string;

  options: Choice[];

  /** Below the radios. */
  notes: Message[];
}

export interface Result {
  left: string;

  detail: string | null;

  facts: Fact[];

  note: { text: string; isGood: boolean } | null;

  measures: string[];
}

export type ButtonAction =
  'save' | 'save_right' | 'weigh_again' | 'pick_spool' | 'change_tare' | 'next' | 'cancel';

export interface PanelButton {
  action: ButtonAction;

  label: string;

  /** Where the phone says it shorter. */
  phoneLabel?: string;

  primary?: boolean;

  /** Why it can't be pressed now. */
  unavailable?: string;

  computerOnly?: boolean;
}

export interface WeighView {
  /** A line under the spool field, such as "In slot 1, printing since 18:01". */
  context: string | null;

  /** The weight is below the empty spool; shown once the field was left or saving was tried. */
  fieldProblem: Message | null;

  choices: Choices | null;

  message: Message | null;

  result: Result | null;

  /**
   * Drawn unseen where the result will come, while the question it depends on has none yet: the
   * answers then stay where they are when it arrives.
   */
  room: Result | null;

  /** The one line a phone shows above Save. */
  summary: string | null;

  buttons: PanelButton[];
}
