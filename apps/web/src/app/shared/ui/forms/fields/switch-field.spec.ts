import { TestBed } from '@angular/core/testing';

import { apiProblem } from '../../../../core/saves/save-testing';
import { SwitchField } from './switch-field';

describe('SwitchField', () => {
  it('also switches with a tap on its words, unless it is unavailable', () => {
    const fixture = TestBed.createComponent(SwitchField);
    const field = fixture.componentInstance;

    fixture.componentRef.setInput('label', 'Suggest tags');
    document.body.append(fixture.nativeElement as HTMLElement);
    fixture.detectChanges();

    const words = (fixture.nativeElement as HTMLElement).querySelector('label')!;

    words.click();
    expect(field.checked()).toBe(true);

    fixture.componentRef.setInput('unavailable', 'Turn on AI first');
    fixture.detectChanges();
    words.click();
    expect(field.checked()).toBe(true);
  });

  it('says which state it went back to and why, and that nobody knows yet', () => {
    const fixture = TestBed.createComponent(SwitchField);
    const text = () => (fixture.nativeElement as HTMLElement).textContent;

    fixture.componentRef.setInput('label', 'Suggest tags');
    fixture.componentRef.setInput('saveStatus', 'failed');
    fixture.componentRef.setInput('saveProblem', apiProblem('disk_full', 507));
    fixture.detectChanges();
    expect(text()).toContain('Not saved, so it’s off again. Why: disk_full.');

    fixture.componentRef.setInput('saveStatus', 'checking');
    fixture.detectChanges();
    expect(text()).toContain('No answer. Checking what is saved.');
    expect(text()).not.toContain('Not saved');
  });
});
