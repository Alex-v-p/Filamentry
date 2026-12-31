import { TestBed } from '@angular/core/testing';

import { SpoolLine } from './spool-line';

describe('SpoolLine', () => {
  it('never draws an unweighed spool in a list like a weighed one', async () => {
    const fixture = TestBed.createComponent(SpoolLine);
    const element = fixture.nativeElement as HTMLElement;
    const isSolid = () => element.querySelector('circle[fill="#E0682A"]') !== null;

    fixture.componentRef.setInput('picture', 'dot');
    fixture.componentRef.setInput('colour', '#E0682A');
    fixture.componentRef.setInput('onSpoolGrams', '612');
    await fixture.whenStable();
    expect(isSolid()).toBe(true);

    fixture.componentRef.setInput('onSpoolGrams', null);
    await fixture.whenStable();
    expect(isSolid()).toBe(false);
  });
});
