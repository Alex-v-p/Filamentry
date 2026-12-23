import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import { LoadContent, LoadEmpty, LoadNoResults } from './load-slots';
import { LoadState } from './load-state';

@Component({
  imports: [LoadContent, LoadEmpty, LoadNoResults, LoadState],
  template: `
    <app-load-state
      failedTitle="Failed"
      safeText="Safe"
      [resource]="resource"
      [filtered]="filtered"
    >
      <ng-template appLoadContent let-data
        ><p id="content">{{ data }}</p></ng-template
      >
      <ng-template appLoadEmpty><p id="empty"></p></ng-template>
      <ng-template appLoadNoResults><p id="none"></p></ng-template>
    </app-load-state>
  `,
})
class Host {
  readonly answers: Subject<string[]>[] = [];

  filtered = false;

  readonly resource = createResource<number, string[]>({
    params: () => 1,
    load: () => {
      const answer = new Subject<string[]>();

      this.answers.push(answer);
      return answer;
    },
    isEmpty: (items) => items.length === 0,
  });
}

async function setup() {
  const fixture = TestBed.createComponent(Host);
  const host = fixture.componentInstance;

  await fixture.whenStable();

  const find = (selector: string) =>
    fixture.nativeElement.querySelector(selector) as HTMLElement | null;
  const settle = async () => {
    await fixture.whenStable();
  };

  return { fixture, host, find, settle };
}

describe('LoadState', () => {
  it('tells nothing yet from nothing found', async () => {
    const { host, find, settle } = await setup();

    host.answers[0].next([]);
    await settle();
    expect(find('#empty')).not.toBeNull();

    host.filtered = true;
    host.resource.reload();
    host.answers[1].next([]);
    await settle();
    expect(find('#content')).toBeNull();
  });

  it('asks again from the failed state', async () => {
    const { host, find, settle } = await setup();

    host.answers[0].error(
      new ApiProblem({ kind: 'problem', status: 503, code: 'not_ready', detail: 'x' }),
    );
    await settle();

    find('button')!.click();
    await settle();

    expect(host.answers.length).toBe(2);
  });

  it('says "Loaded" only after it said "Loading"', () => {
    vi.useFakeTimers();

    const fixture = TestBed.createComponent(Host);

    fixture.detectChanges();

    const announced = () =>
      (fixture.nativeElement as HTMLElement).querySelector('[role="status"]')!.textContent;

    vi.advanceTimersByTime(300);
    fixture.detectChanges();
    expect(announced()).toBe('Loading');

    fixture.componentInstance.answers[0].next(['a']);
    fixture.detectChanges();
    vi.advanceTimersByTime(400);
    fixture.detectChanges();
    expect(announced()).toBe('Loaded');

    vi.useRealTimers();
  });
});
