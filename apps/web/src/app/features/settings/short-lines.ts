/*
 * The line under each section on the phone's list (docs/design/D9.md, "Short lines on the phone").
 * The worst thing first, else the present value.
 */
import type { components } from '../../core/api/generated/api';
import type { ThemeChoice } from '../../core/preferences/theme';

type Settings = components['schemas']['SettingsView'];

type HourLine = components['schemas']['HourLineBody'];

/** "07–08 and 18–23": whole hours without minutes. */
function spans(lines: readonly HourLine[]): string {
  const short = (time: string) => (time.endsWith(':00') ? time.slice(0, 2) : time);

  return lines.map(({ start, end }) => `${short(start)}–${short(end)}`).join(' and ');
}

export function hoursLine(settings: Settings): string {
  if (settings.weekday_hours?.length) {
    return `Swaps on weekdays ${spans(settings.weekday_hours)}`;
  }

  if (settings.weekend_hours?.length) {
    return `Swaps on weekends ${spans(settings.weekend_hours)}`;
  }

  return 'Swap hours not set';
}

export function filamentLine(settings: Settings): string {
  return `${Number(settings.extra_percent)} % and ${Number(settings.extra_g)} g spare`;
}

export function printerLine(
  source: components['schemas']['PrinterSource'],
  pausedUntil: string | null,
): string {
  if (source === 'off') {
    return 'Off';
  }

  if (pausedUntil) {
    return `Paused until ${pausedUntil}`;
  }

  return source === 'demo' ? 'Recorded demo' : 'Centauri Carbon 2';
}

export const THEME_LINES: Record<ThemeChoice, string> = {
  system: 'Same as device',
  light: 'Light',
  dark: 'Dark',
};

export function passwordLine(
  authEnabled: boolean | undefined,
  others: number | null | undefined,
): string {
  if (authEnabled === false) {
    return 'Sign-in is off';
  }

  if (others === null || others === undefined) {
    return '';
  }

  return others === 0 ? '1 device signed in' : `${others + 1} devices signed in`;
}
