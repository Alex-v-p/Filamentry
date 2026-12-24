import { TestBed } from '@angular/core/testing';

import { TagInput } from './tag-input';

describe('the tag field', () => {
  function setup() {
    const fixture = TestBed.createComponent(TagInput);
    const picked: string[] = [];

    fixture.componentRef.setInput('label', 'Add tags');
    fixture.componentInstance.picked.subscribe((words) => picked.push(...words));
    fixture.detectChanges();

    const input = (fixture.nativeElement as HTMLElement).querySelector('input')!;
    const type = (text: string) => {
      input.value = text;
      input.dispatchEvent(new Event('input'));
      fixture.detectChanges();
    };

    return { input, type, picked };
  }

  it('leaves a refused long word in the field while it is shortened', () => {
    const { input, type, picked } = setup();

    type(`${'a'.repeat(45)}, b`);
    type(`${'a'.repeat(40)}, b`);

    expect(picked).toEqual([]);
    expect(input.value).toBe(`${'a'.repeat(40)}, b`);

    type(`${'a'.repeat(40)}, b,`);

    expect(picked).toEqual(['a'.repeat(40), 'b']);
  });

  it('takes the comma off a long word that stays', () => {
    const { input, type } = setup();

    type('a'.repeat(41));
    type(`${'a'.repeat(41)},`);

    expect(input.value).toBe('a'.repeat(41));
  });
});
