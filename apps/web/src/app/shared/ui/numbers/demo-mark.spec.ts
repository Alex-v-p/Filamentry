import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { DemoState } from '../../../core/demo/demo-state';
import { DemoMark } from './demo-mark';

@Component({
  imports: [DemoMark],
  template: `
    <app-demo-mark id="sample" [demo]="true" />
    <app-demo-mark id="own" [demo]="false" />
  `,
})
class Host {}

describe('DemoMark', () => {
  it('marks a demo item only while the marks show', async () => {
    const showsMarks = signal(false);

    TestBed.configureTestingModule({
      providers: [{ provide: DemoState, useValue: { showsMarks } }],
    });

    const fixture = TestBed.createComponent(Host);
    const textOf = (id: string) =>
      (fixture.nativeElement as HTMLElement).querySelector(`#${id}`)!.textContent!.trim();

    await fixture.whenStable();
    expect(textOf('sample')).toBe('');

    showsMarks.set(true);
    await fixture.whenStable();
    expect(textOf('sample')).not.toBe('');
    expect(textOf('own')).toBe('');
  });
});
