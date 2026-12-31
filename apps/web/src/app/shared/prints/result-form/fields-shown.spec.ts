import { ShownFieldsInput, shownFields } from './fields-shown';

const confirm: ShownFieldsInput = {
  use: 'confirm',
  result: 'good',
  hasSeveralPieces: false,
  isByHand: false,
  isRunning: false,
  hasSavedFit: false,
  asksFit: true,
  canWeigh: true,
};

it('asks what came out only for several parts or pieces', () => {
  expect(shownFields(confirm).parts).toBe(false);
  expect(shownFields({ ...confirm, hasSeveralPieces: true }).parts).toBe(true);
});

it('asks about the fit of one part after Good only', () => {
  expect(shownFields(confirm).fit).toBe(true);
  expect(shownFields({ ...confirm, result: 'failed' }).fit).toBe(false);
});

it('asks about the fit again on a change when one was saved', () => {
  const change = { ...confirm, use: 'change' as const, result: 'failed' as const };

  expect(shownFields({ ...change, hasSavedFit: true }).fit).toBe(true);
});

it('has the times in the log, and on a change only for a print logged by hand', () => {
  expect(shownFields({ ...confirm, use: 'log' }).times).toBe(true);
  expect(shownFields({ ...confirm, use: 'change' }).times).toBe(false);
  expect(shownFields({ ...confirm, use: 'change', isByHand: true }).times).toBe(true);
});

it('asks Ended when a print that was still printing gets its result', () => {
  expect(shownFields({ ...confirm, isByHand: true, isRunning: true }).times).toBe(true);
});

it('shows only the spool, without a photo, for Still printing', () => {
  const shown = shownFields({ ...confirm, use: 'log', result: 'running' });

  expect(shown.spoolOnly).toBe(true);
  expect(shown.photo).toBe(false);
  expect(shown.parts).toBe(false);
});

it('offers the camera picture only for a print the printer reported', () => {
  expect(shownFields(confirm).cameraPicture).toBe(true);
  expect(shownFields({ ...confirm, isByHand: true }).cameraPicture).toBe(false);
  expect(shownFields({ ...confirm, use: 'log' }).cameraPicture).toBe(false);
});

it('offers weighing only while confirming a print that isn’t counted', () => {
  expect(shownFields(confirm).weigh).toBe(true);
  expect(shownFields({ ...confirm, use: 'log' }).weigh).toBe(false);
  expect(shownFields({ ...confirm, use: 'change' }).weigh).toBe(false);
  expect(shownFields({ ...confirm, canWeigh: false }).weigh).toBe(false);
});
