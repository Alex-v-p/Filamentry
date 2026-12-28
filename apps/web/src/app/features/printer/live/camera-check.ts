/**
 * The one line under a picture that says what the camera check did (D6, "Camera check", J11.23).
 * Percentages and pauses come from the shared coverage words of D7; the server counts. The page
 * shows "Demo numbers" beside the line when the coverage is the demo's.
 */
import { formatTime } from '../../../core/format/instant';
import {
  PrintCoverage,
  coverageWords,
  durationWords,
} from '../../../shared/coverage/coverage-text';

export interface CameraCheck {
  /** Null while nothing says whether it is on. */
  unavailable: 'detection_off' | 'ai_off' | 'ai_silent' | null;

  /** "Possible lifted corner": the newest open alert. */
  possible: { what: string; at: string } | null;

  coverage: PrintCoverage | null;

  /** False when the status is older than 30 s: the print may have ended. */
  isStatusFresh: boolean;
}

type Stretch = PrintCoverage['stretches'][number];

const UNAVAILABLE_TEXT = {
  detection_off: 'Not checked, detection is off.',
  ai_off: 'Not checked, AI is off.',
  ai_silent: 'Not checked now. The AI computer doesn’t answer.',
};

/** More gaps than this are counted, not named. */
const NAMED_GAPS = 2;

function time(value: string): string {
  return formatTime(value) ?? 'Unknown';
}

function possibleText(possible: CameraCheck['possible']): string | null {
  return possible === null ? null : `${possible.what} at ${time(possible.at)}.`;
}

function gapsText(stretches: readonly Stretch[]): string | null {
  const gaps = stretches.filter((stretch) => stretch.kind === 'not_checked');

  if (gaps.length === 0) {
    return null;
  }

  if (gaps.length > NAMED_GAPS) {
    const seconds = gaps.reduce(
      (total, gap) => total + (Date.parse(gap.ended_at) - Date.parse(gap.began_at)) / 1000,
      0,
    );

    return `Not checked ${gaps.length} times, ${durationWords(seconds)} together.`;
  }

  const spans = gaps
    .map((gap) => `from ${time(gap.began_at)} to ${time(gap.ended_at)}`)
    .join(' and ');
  const isNoPicture = gaps.every((gap) => gap.reason === 'no_frame');

  return `Not checked ${spans}${isNoPicture ? ', there was no picture' : ''}.`;
}

/** The headline of the shared words, with "nothing seen" and the pause. */
function percentText(check: CameraCheck, coverage: PrintCoverage): string {
  const words = coverageWords(coverage);
  const pause = words.lines.find((line) => line.startsWith('Paused'));
  const isPausedNow = pause?.includes('since') === true;
  const hasGap = coverage.stretches.some((stretch) => stretch.kind === 'not_checked');
  const isUneventful = coverage.nothing_seen && !hasGap && check.possible === null;
  const nothing = isUneventful && !isPausedNow ? ', nothing seen' : '';
  const headline = `${words.headline}${nothing}.`;

  return pause ? `${headline} ${pause}.` : headline;
}

export function cameraCheckText(check: CameraCheck): string | null {
  const { coverage } = check;

  if (check.unavailable !== null) {
    return possibleText(check.possible) ?? UNAVAILABLE_TEXT[check.unavailable];
  }

  if (coverage === null || coverage.expected === 0) {
    return possibleText(check.possible);
  }

  const last = coverage.stretches.at(-1);

  if (last?.reason === 'detection_off') {
    return `Not checked since ${time(last.began_at)}. Detection was turned off.`;
  }

  const sentences = [
    percentText(check, coverage),
    gapsText(coverage.stretches),
    check.isStatusFresh || coverage.claim !== 'so_far' ? null : 'The print may have ended.',
    possibleText(check.possible),
  ];

  return sentences.filter((sentence) => sentence !== null).join(' ');
}
