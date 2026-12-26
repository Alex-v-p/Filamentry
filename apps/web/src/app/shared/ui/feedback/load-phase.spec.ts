import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { ResourceStatus } from '../../../core/data/resource';
import { createLoadPhase } from './load-phase';

function setup() {
  const status = signal<ResourceStatus>('loading');
  const problem = signal<unknown>(null);
  const phase = TestBed.runInInjectionContext(() => createLoadPhase(() => ({ status, problem })));

  const set = (next: ResourceStatus) => {
    status.set(next);
    TestBed.tick();
  };
  const wait = (milliseconds: number) => vi.advanceTimersByTime(milliseconds);

  TestBed.tick();

  return { phase, set, wait };
}

describe('createLoadPhase', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => vi.useRealTimers());

  it('shows no skeleton for an answer within 300 ms', () => {
    const { phase, set, wait } = setup();

    wait(299);
    expect(phase.view()).toBe('blank');

    set('ready');
    wait(1000);
    expect(phase.view()).toBe('content');
  });

  it('keeps a skeleton at least 400 ms', () => {
    const { phase, set, wait } = setup();

    wait(400);
    set('ready');
    wait(299);
    expect(phase.view()).toBe('skeleton');

    wait(1);
    expect(phase.view()).toBe('content');
  });

  it('says it is slow after 10 s and gives up after 30 s, until a late answer', () => {
    const { phase, set, wait } = setup();

    wait(9_999);
    expect(phase.slow()).toBe(false);

    wait(1);
    expect(phase.slow()).toBe(true);
    expect(phase.view()).toBe('skeleton');

    wait(20_000);
    expect(phase.view()).toBe('failed');

    set('ready');
    expect(phase.view()).toBe('content');
  });

  it('changes nothing for 300 ms after trying again, then counts anew', () => {
    const { phase, set, wait } = setup();

    set('failed');
    phase.restart();
    set('loading');
    wait(299);
    expect(phase.view()).toBe('failed');

    wait(1);
    expect(phase.view()).toBe('skeleton');

    wait(9_700);
    expect(phase.slow()).toBe(true);
  });

  it('keeps the content while it refreshes', () => {
    const { phase, set, wait } = setup();

    set('ready');
    wait(60_000);

    expect(phase.view()).toBe('content');
  });
});
