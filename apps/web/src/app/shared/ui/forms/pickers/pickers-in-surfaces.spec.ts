import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { SurfaceFrame, SurfaceMain, Surfaces } from '../../surface';
import {
  cleanUpPage,
  openPanes,
  press,
  setUpSurfaces,
  settle,
} from '../../surface/surface-testing';
import { DateField } from '../fields/date-field';
import { SelectField } from '../fields/select-field';
import { TimeField } from '../fields/time-field';
import { FORM_SURFACES } from './form-surfaces';

const MATERIALS = ['PETG', 'PLA'].map((text) => ({ value: text, text }));

/** The fields in a drawer, with the real surfaces around their lists and calendars. */
@Component({
  imports: [DateField, SelectField, SurfaceFrame, SurfaceMain, TimeField],
  template: `
    <app-surface-frame>
      <app-select-field
        label="Material"
        failedText="The materials didn’t load"
        [options]="materials"
        [(value)]="material"
      />
      <app-date-field label="Ready by" [(value)]="day" />
      <app-time-field label="From" [(value)]="time" />

      <button surfaceMain type="button">Save</button>
    </app-surface-frame>
  `,
})
class Drawer {
  static readonly material = signal<string | null>('PETG');

  static readonly day = signal<string | null>('2026-01-19');

  static readonly time = signal<string | null>('18:15');

  protected readonly materials = MATERIALS;

  protected readonly material = Drawer.material;

  protected readonly day = Drawer.day;

  protected readonly time = Drawer.time;
}

async function openDrawer(phone = false) {
  await setUpSurfaces({
    phone,
    providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }],
  });

  Drawer.material.set('PETG');
  Drawer.day.set('2026-01-19');
  Drawer.time.set('18:15');
  TestBed.inject(Surfaces).open(Drawer, { kind: 'drawer', title: 'Add spool' });
  await settle();

  const [day, time] = document.querySelectorAll<HTMLInputElement>('app-surface-frame input');

  return { day, time };
}

const focusedText = () => document.activeElement?.textContent?.trim();

describe('the pickers of fields in a drawer', () => {
  afterEach(cleanUpPage);

  it.each([false, true])(
    'open on top of it and give the choice back (phone: %s)',
    async (phone) => {
      const { day } = await openDrawer(phone);

      document.querySelector<HTMLElement>('app-select-field button')!.click();
      await settle();
      expect(openPanes()).toHaveLength(2);
      expect(focusedText()).toBe('PETG');

      press('ArrowDown');
      await settle();
      press('Enter');
      await settle();
      expect(openPanes()).toHaveLength(1);
      expect(Drawer.material()).toBe('PLA');

      day.click();
      await settle();
      expect(openPanes()).toHaveLength(2);
      expect(document.activeElement?.getAttribute('aria-label')).toBe('19 January');

      press('ArrowRight');
      await settle();
      (document.activeElement as HTMLElement).click();
      await settle();
      expect(openPanes()).toHaveLength(1);
      expect(Drawer.day()).toBe('2026-01-20');
      expect(document.activeElement).toBe(day);
    },
  );

  it('close with Escape before the drawer, and keep the old value', async () => {
    const { time } = await openDrawer();

    time.click();
    await settle();
    expect(focusedText()).toBe('18:15');

    press('Escape');
    await settle();
    expect(openPanes()).toHaveLength(1);
    expect(document.activeElement).toBe(time);
    expect(Drawer.time()).toBe('18:15');
  });

  it('lose no character when somebody types on while the list is open', async () => {
    const { time } = await openDrawer();

    time.click();
    await settle();
    press('0');

    // At once: the next character goes into the field itself.
    expect(document.activeElement).toBe(time);
    TestBed.tick();
    expect(time.value).toBe('0');
    expect(openPanes()).toHaveLength(1);
  });

  it('count as leaving the field when Tab closes the list', async () => {
    const { time } = await openDrawer();

    time.focus();
    time.value = '0730';
    time.dispatchEvent(new Event('input'));
    press('ArrowDown');
    await settle();

    // The browser moves the focus on by itself, right after the list has closed.
    press('Tab');
    expect(document.activeElement).toBe(time);
    time.blur();
    TestBed.tick();

    expect(time.value).toBe('07:30');
  });
});
