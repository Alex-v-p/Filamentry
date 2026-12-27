/* Set-up shared by the tests of the settings pages. */
import { ApplicationRef } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import type { components } from '../../core/api/generated/api';
import { Connection } from '../../core/shell/connection';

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
    never_fit: [],
    hours_owner: 'owner',
    updated_at: '2026-01-15T17:00:00Z',
    updated_by: 'owner',
    timezone: 'Europe/Brussels',
    today: '2026-01-15',
    ...changes,
  };
}

/** The button with this text or name, on the page or in a surface over it. */
export function button(name: string): HTMLButtonElement | undefined {
  return [...document.querySelectorAll<HTMLButtonElement>('button')].find(
    (found) => (found.getAttribute('aria-label') ?? found.textContent!.trim()) === name,
  );
}

export async function press(control: HTMLElement | undefined): Promise<void> {
  control!.click();
  await TestBed.inject(ApplicationRef).whenStable();
}

export async function pressEscape(): Promise<void> {
  const target = document.activeElement ?? document.body;

  target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', keyCode: 27, bubbles: true }));
  await TestBed.inject(ApplicationRef).whenStable();
}

/** The server doesn't answer any more. */
export async function loseConnection(): Promise<void> {
  const connection = TestBed.inject(Connection);

  connection.missed();
  connection.missed();
  await TestBed.inject(ApplicationRef).whenStable();
}
