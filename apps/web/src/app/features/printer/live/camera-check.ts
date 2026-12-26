/**
 * The one line under a picture that says what the camera check did (D6, "Camera check", J11.23).
 * The words come from D7. Percentages, counts and gaps wait for the checked stretches of D7: until
 * the API gives them, the page passes no coverage.
 */
import { formatTime } from '../../../core/format/instant';

export interface Gap {
  from: string;

  to: string;
}

export interface Coverage {
  /** Of the time that counts: pauses are left out. */
  percent: number;

  gaps: readonly Gap[];

  /** The minutes of all gaps together, for when there are too many to name. */
  gapMinutes: number;

  /** A pause that ended, or one that goes on (`to` is null). */
  pause: { from: string; to: string | null } | null;

  /** Checking stopped and didn't start again: the reason, in words. */
  stoppedSince: { at: string; reason: string } | null;
}

export interface CameraCheck {
  /** Null while nothing says whether it is on. */
  unavailable: 'detection_off' | 'ai_off' | 'ai_silent' | null;

  /** "Possible lifted corner": the newest open alert. */
  possible: { what: string; at: string } | null;

  coverage: Coverage | null;

  /** False when the status is older than 30 s: the print may have ended. */
  isStatusFresh: boolean;
}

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

function gapsText(coverage: Coverage): string | null {
  const { gaps } = coverage;

  if (gaps.length === 0) {
    return null;
  }

  if (gaps.length > NAMED_GAPS) {
    return `Not checked ${gaps.length} times, ${coverage.gapMinutes} min together.`;
  }

  const spans = gaps.map((gap) => `from ${time(gap.from)} to ${time(gap.to)}`).join(' and ');

  return `Not checked ${spans}, there was no picture.`;
}

function percentText(check: CameraCheck, coverage: Coverage): string {
  if (!check.isStatusFresh) {
    return `Checked ${coverage.percent} % so far.`;
  }

  const isUneventful = coverage.gaps.length === 0 && check.possible === null;
  const nothing = isUneventful ? ', nothing seen' : '';

  if (coverage.pause !== null) {
    const { from, to } = coverage.pause;
    const pause =
      to === null
        ? `Paused, not checked since ${time(from)}.`
        : `Paused, not checked from ${time(from)} to ${time(to)}.`;
    const whilePrinted = to === null ? 'while it printed' : `while it printed${nothing}`;

    return `Checked ${coverage.percent} % ${whilePrinted}. ${pause}`;
  }

  return `Checked ${coverage.percent} % of this print${nothing}.`;
}

export function cameraCheckText(check: CameraCheck): string | null {
  const { coverage } = check;

  if (check.unavailable !== null) {
    return possibleText(check.possible) ?? UNAVAILABLE_TEXT[check.unavailable];
  }

  if (coverage === null) {
    return possibleText(check.possible);
  }

  if (coverage.stoppedSince !== null) {
    return `Not checked since ${time(coverage.stoppedSince.at)}. ${coverage.stoppedSince.reason}`;
  }

  const sentences = [
    percentText(check, coverage),
    gapsText(coverage),
    check.isStatusFresh ? null : 'The print may have ended.',
    possibleText(check.possible),
  ];

  return sentences.filter((sentence) => sentence !== null).join(' ');
}
