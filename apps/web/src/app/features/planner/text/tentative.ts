/**
 * Times that may still move (docs/design/D5.md, "What then moves" and "Tentative times"). Every
 * place that shows a time of the plan asks here.
 */

/**
 * - `sentence`: running text, such as a headline or "When you're needed".
 * - `end`: an end time in a table or a list.
 * - `calendar`: a step in the calendar file.
 * - `fit`: the table of the fit check, which says it once above.
 */
export type TimePlace = 'sentence' | 'end' | 'calendar' | 'fit';

const WORDS: Record<TimePlace, (time: string) => string> = {
  sentence: (time) => `about ${time}`,
  end: (time) => `about ${time}, tentative`,
  calendar: (time) => `About ${time} (tentative)`,
  fit: (time) => time,
};

/** `time` as it is shown when firm; null when nobody knows it. */
export function timeText(time: string | null, isTentative: boolean, place: TimePlace): string {
  if (time === null) {
    return 'Unknown';
  }

  return isTentative ? WORDS[place](time) : time;
}

/**
 * Which times of an order are tentative. The end of the first plate that is unsure and everything
 * after it are; its own start stays firm when nothing before it is unsure.
 */
export function tentativeTimes(isUnsure: readonly boolean[]): { start: boolean; end: boolean }[] {
  const first = isUnsure.indexOf(true);

  return isUnsure.map((_, index) => ({
    start: first >= 0 && index > first,
    end: first >= 0 && index >= first,
  }));
}
