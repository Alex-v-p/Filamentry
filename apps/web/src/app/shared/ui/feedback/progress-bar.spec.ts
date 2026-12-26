import { TestBed } from '@angular/core/testing';

import { ProgressBar } from './progress-bar';

describe('ProgressBar', () => {
  it('has no value while the amount done is unknown', async () => {
    const fixture = TestBed.createComponent(ProgressBar);

    fixture.componentRef.setInput('label', 'nas-enclosure.3mf');
    fixture.componentRef.setInput('percent', null);
    await fixture.whenStable();

    const bar = fixture.nativeElement.querySelector('[role="progressbar"]') as HTMLElement;

    expect(bar.getAttribute('aria-valuenow')).toBeNull();
    expect(bar.getAttribute('aria-valuetext')).toBe('Unknown');
  });
});
