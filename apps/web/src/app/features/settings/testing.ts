/* Set-up shared by the tests of the settings pages. */
import type { components } from '../../core/api/generated/api';

export function settingsView(
  changes: Partial<components['schemas']['SettingsView']> = {},
): components['schemas']['SettingsView'] {
  return {
    weekday_hours: [{ start: '18:00', end: '22:00' }],
    weekend_hours: null,
    sleep_hours: { start: '23:00', end: '07:00' },
    prints_may_run_overnight: true,
    avoid_night_ends: false,
    fewer_loads: true,
    avoid_leftovers: true,
    finish_later_s: 1800,
    swap_time_s: 900,
    extra_percent: '8.0',
    extra_g: '3.00',
    weigh_old_after_days: 30,
    version: 4,
    hours_owner: 'owner',
    updated_at: '2026-01-15T17:00:00Z',
    updated_by: 'owner',
    timezone: 'Europe/Brussels',
    today: '2026-01-15',
    ...changes,
  };
}
