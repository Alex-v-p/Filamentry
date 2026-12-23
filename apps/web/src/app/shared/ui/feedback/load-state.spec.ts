import { Component, signal } from '@angular/core';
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
      (stepFailed)="failures.push($event.code)"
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

  readonly failures: string[] = [];

  filtered = false;

  readonly page = signal(1);

  readonly resource = createResource<number, string[]>({
    params: () => this.page(),
    load: () => {
      const answer = new Subject<string[]>();

      this.answers.push(answer);
      return answer;
    },
    isEmpty: (items) => items.length === 0,
    keepPrevious: true,
  });
}

const broken = () => new ApiProblem({ kind: 'problem', status: 500, code: 'broken', detail: 'x' });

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

  it('keeps the focus when "Try again" goes away', async () => {
    const { fixture, host, find, settle } = await setup();

    document.body.append(fixture.nativeElement);
    host.answers[0].error(
      new ApiProblem({ kind: 'problem', status: 503, code: 'not_ready', detail: 'x' }),
    );
    await settle();

    find('button')!.focus();
    find('button')!.click();
    await settle();

    expect(document.activeElement).toBe(find('app-load-state'));

    fixture.nativeElement.remove();
  });

  it('keeps the content of a failed refresh and offers to try again', async () => {
    const { host, find, settle } = await setup();

    host.answers[0].next(['a']);
    await settle();
    host.resource.reload();
    host.answers[1].error(broken());
    await settle();

    expect(host.failures).toEqual([]);
    expect(find('#content')).not.toBeNull();

    find('button')!.click();
    expect(host.answers.length).toBe(3);
  });

  it('reports a failed change of parameters and keeps the old rows', async () => {
    const { host, find, settle } = await setup();

    host.answers[0].next(['a']);
    await settle();
    host.page.set(2);
    await settle();
    host.answers[1].error(broken());
    await settle();

    expect(host.failures).toEqual(['broken']);
    expect(find('#content')).not.toBeNull();
    expect(find('button')).toBeNull();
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
