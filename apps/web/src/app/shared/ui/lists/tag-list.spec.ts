import { TestBed } from '@angular/core/testing';

import { TagList } from './tag-list';

describe('TagList', () => {
  it('opens the rest in place after eight', async () => {
    const fixture = TestBed.createComponent(TagList);
    const tags = Array.from({ length: 12 }, (_, index) => `tag ${index + 1}`);

    fixture.componentRef.setInput('tags', tags);
    await fixture.whenStable();

    const element = fixture.nativeElement as HTMLElement;
    const more = element.querySelector('button')!;

    expect(element.querySelectorAll('.tag:not(button)').length).toBe(8);
    expect(more.textContent?.trim()).toBe('4 more');

    more.click();
    await fixture.whenStable();

    expect(element.querySelectorAll('.tag:not(button)').length).toBe(12);
    expect(element.querySelector('button')).toBeNull();
  });
});
