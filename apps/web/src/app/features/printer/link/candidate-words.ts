/**
 * The four facts of a candidate, always in the same order: name, colours, time, file. A fifth,
 * "Next in your plan", only when it is true.
 */
import type { components } from '../../../core/api/generated/api';

export type Candidate = components['schemas']['ModelCandidate'];

const FACTS = [
  { key: 'name', words: 'the name' },
  { key: 'colours', words: 'the colours' },
  { key: 'time', words: 'the time' },
  { key: 'file', words: 'the file' },
] as const;

const ANSWERS = { matches: 'match', differs: 'differs', unknown: 'unknown' } as const;

export function factRows(candidate: Candidate): { label: string; answer: string }[] {
  const rows: { label: string; answer: string }[] = FACTS.map(({ key }) => ({
    label: key[0].toUpperCase() + key.slice(1),
    answer: ANSWERS[candidate[key]],
  }));

  if (candidate.is_next_in_plan) {
    rows.push({ label: 'Next in your plan', answer: 'yes' });
  }

  return rows;
}

/** `"Not certain: the name and the colours match. The time differs. The file is unknown."` */
export function candidateSentence(candidate: Candidate): string {
  const matching = FACTS.filter(({ key }) => candidate[key] === 'matches').map(
    (fact) => fact.words,
  );
  const list =
    matching.length < 2
      ? matching.join('')
      : `${matching.slice(0, -1).join(', ')} and ${matching.at(-1)}`;
  const verb = matching.length === 1 && matching[0] !== 'the colours' ? 'matches' : 'match';
  const others = FACTS.filter(({ key }) => candidate[key] !== 'matches').map(({ key, words }) => {
    const isPlural = key === 'colours';
    const subject = words[0].toUpperCase() + words.slice(1);

    if (candidate[key] === 'unknown') {
      return `${subject} ${isPlural ? 'are' : 'is'} unknown.`;
    }

    return `${subject} ${isPlural ? 'differ' : 'differs'}.`;
  });
  const start = list ? `Not certain: ${list} ${verb}.` : 'Not certain.';

  const next = candidate.is_next_in_plan ? ['It’s next in your plan.'] : [];

  return [start, ...others, ...next].join(' ');
}
