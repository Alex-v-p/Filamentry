import { TestBed } from '@angular/core/testing';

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
});
