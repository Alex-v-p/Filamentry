import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { emptyValues } from './weigh-form';
import type { WeighForm } from './weigh-form';
import type { SpoolFacts } from './weigh-spool';
import { createWeighState } from './weigh-state';

describe('what the weigh panel would send', () => {
  /** A reopened form, with an empty weight that was typed before it was closed. */
  function reopened(savedTareG: () => string | null | undefined) {
    const values = signal({ ...emptyValues('spool-b', null), weight: '240', tare: '250' });
    const state = TestBed.runInInjectionContext(() =>
      createWeighState({ printId: () => null, words: () => null }),
    );

    state.form.set({ values } as unknown as WeighForm);
    state.spoolFacts.set({
      data: () => {
        const saved = savedTareG();

        return saved === undefined ? undefined : { spool: { saved_tare_g: saved }, page: {} };
      },
    } as unknown as SpoolFacts);

    return state;
  }

  it('keeps the typed empty weight while the spool is still being read', () => {
    expect(reopened(() => undefined).entered()!.tare).toBe('250');
  });

  it('keeps it for a spool without a saved one', () => {
    expect(reopened(() => null).entered()!.tare).toBe('250');
  });

  it('drops it once a saved one is known', () => {
    expect(reopened(() => '200').entered()!.tare).toBe('');
  });
});
