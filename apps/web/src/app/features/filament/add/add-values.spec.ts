import { Injector, runInInjectionContext, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { form } from '@angular/forms/signals';

import { AddValues, addBody, addRules, emptyValues } from './add-values';

function values(changes: Partial<AddValues> = {}): AddValues {
  return {
    ...emptyValues('Black E'),
    howMuch: 'weigh',
    material: 'PETG',
    colour: 'Black',
    gross: '1214.00',
    tare: '214.00',
    ...changes,
  };
}

/** The names of the fields with a mistake. */
function mistakes(changes: Partial<AddValues>): string[] {
  const injector = TestBed.inject(Injector);

  return runInInjectionContext(injector, () => {
    const fields = form(signal(values(changes)), addRules);

    return fields()
      .errorSummary()
      .map((error) => String(error.fieldTree().name()).split('.').at(-1)!);
  });
}

describe('a new spool', () => {
  it('is accepted with both weights', () => {
    expect(mistakes({})).toEqual([]);
  });

  it('requires only the chosen shortcut’s defining value (quick rule 2)', () => {
    expect(mistakes({ gross: null, tare: null })).toEqual(['gross']);
    expect(mistakes({ howMuch: 'rough' })).toEqual(['rough']);
    expect(mistakes({ howMuch: 'full' })).toEqual(['full']);
    expect(addBody(values({ howMuch: 'full', full: '750' })).reading).toEqual({
      rough_net_g: '750',
    });
  });

  it('accepts an unknown empty weight and an unknown amount', () => {
    expect(mistakes({ tareAnswer: 'unknown', tare: null })).toEqual([]);
    expect(mistakes({ howMuch: 'unknown', gross: null, tare: null })).toEqual([]);
  });

  it('keeps a below-tare reading as evidence (quick rule 5)', () => {
    expect(mistakes({ gross: '180.00' })).toEqual([]);
    expect(addBody(values({ gross: '180.00' })).reading).toEqual({
      gross_g: '180.00',
      tare_g: '214.00',
    });
  });

  it('allows missing descriptions but still checks supplied numbers (quick rule 2)', () => {
    expect(mistakes({ material: null, colour: null, full: '0.00' })).toEqual(['full']);
    expect(mistakes({ full: '10001', tare: '2001', gross: '10000' }).sort()).toEqual([
      'full',
      'gross',
      'tare',
    ]);
  });

  it('leaves an unknown amount out instead of sending 0', () => {
    const body = addBody(values({ howMuch: 'unknown' }));

    expect(body.reading).toBeNull();
    expect(body.price).toBeNull();
  });

  it('keeps the weight on the scale without an empty weight', () => {
    const body = addBody(values({ tareAnswer: 'unknown' }));

    expect(body.reading).toEqual({ gross_g: '1214.00', tare_g: null });
  });

  it('marks a copied empty weight, and only when it is sent', () => {
    expect(addBody(values({ tareCopiedFrom: 'Black D' })).tare_copied_from).toBe('Black D');
    expect(
      addBody(values({ tareCopiedFrom: 'Black D', howMuch: 'rough', rough: '500.00' })),
    ).toMatchObject({ tare_copied_from: null, reading: { rough_net_g: '500.00' } });
  });

  it('takes a typed material as the one that exists', () => {
    expect(addBody(values({ material: 'Other', materialOther: ' petg ' })).material).toBe('PETG');
    expect(addBody(values({ price: '21,99' })).price).toBe('21.99');
  });
});
