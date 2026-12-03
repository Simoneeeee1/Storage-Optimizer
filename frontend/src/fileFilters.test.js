import test from 'node:test';
import assert from 'node:assert/strict';
import { initialFilters, filterRows, filterDuplicateGroups, computeStatistics, filterError, formatSize } from './fileFilters.js';

const now = new Date(2026, 9, 22, 12);
const filters = values => ({ ...initialFilters, ...values });
const record = (id, mb, date, name = 'file.pdf') => ({ id, name, item_name: name, size_gb: mb / 1024, last_used: date, timestamp: date });

test('month, year and inclusive custom end dates', () => {
  const rows = [record(1, 1, '2026-10-01T00:00:00'), record(2, 2, '2026-09-30T23:59:59'), record(3, 3, '2025-10-20T12:00:00'), record(4, 4, '2026-10-31T23:59:59')];
  assert.deepEqual(filterRows(rows, filters({ period: 'month' }), 'notification', now).map(row => row.id), [4, 1]);
  assert.equal(filterRows(rows, filters({ period: 'year' }), 'notification', now).length, 3);
  assert.deepEqual(filterRows(rows, filters({ period: 'custom', start: '2026-10-31', end: '2026-10-31' }), 'notification', now).map(row => row.id), [4]);
});

test('types, MB bounds, exact byte sizes and ordering', () => {
  const rows = [record(1, 1, '', 'photo.JPG'), record(2, 5, '', 'report.pdf'), record(3, 10, '', 'video.mp4'), { ...record(4, 0, '', 'archive.zip'), file_size_bytes: 1024 ** 2 }];
  assert.deepEqual(filterRows(rows, filters({ min: '1', max: '5' }), 'notification').map(row => row.id), [2, 4, 1]);
  assert.equal(filterRows(rows, filters({ type: 'images' }), 'notification')[0].id, 1);
  assert.equal(filterRows(rows, filters({ type: 'archives' }), 'notification')[0].id, 4);
  assert.ok(filterError(filters({ min: '5', max: '1' })));
  assert.equal(filterRows(rows, filters({ min: '5', max: '1' }), 'notification').length, 0);
  assert.equal(formatSize(1 / 1024), '1 MB');
});

test('filtering duplicate groups preserves the reference copy', () => {
  const reference = { ...record(1, 2, ''), mtime: new Date(2025, 1, 1).getTime() / 1000 };
  const copy = { ...record(2, 2, ''), mtime: now.getTime() / 1000 };
  const result = filterDuplicateGroups({ same: [reference, copy] }, filters({ period: 'month' }), now);
  assert.equal(result.same[0].id, 1);
  assert.equal(result.same.length, 2);
});

test('statistics exclude simulations and distinguish moves from other real operations', () => {
  const timestamp = new Date(2026, 9, 10, 12).toISOString();
  const audit = [
    { ...record(1, 3, timestamp), dry_run: 0, action: 'DELETE', moved_to_trash: 1 },
    { ...record(2, 10, timestamp), dry_run: 1, action: 'DELETE_DUPLICATE', moved_to_trash: 0 },
    { ...record(3, 5, timestamp), dry_run: 0, action: 'KEEP', moved_to_trash: 0 },
    { ...record(4, 7, timestamp), dry_run: 0, action: 'DELETE', moved_to_trash: 0 },
  ];
  const groups = { same: [{ ...record(1, 2, ''), mtime: now.getTime() / 1000 }, { ...record(2, 2, ''), mtime: now.getTime() / 1000 }] };
  const stats = computeStatistics(audit, groups, filters({ period: 'month' }), now);
  assert.equal(stats.movedCount, 1);
  assert.equal(stats.movedGb, 3 / 1024);
  assert.equal(stats.recoverableGb, 2 / 1024);
  assert.equal(stats.months.length, 1);
  assert.equal(stats.months[0].count, 3);
  assert.equal(stats.months[0].movedCount, 1);
});

test('audit mode filtering does not mix real and simulated actions', () => {
  const rows = [{ ...record(1, 1, ''), dry_run: 1 }, { ...record(2, 2, ''), dry_run: 0 }];
  assert.deepEqual(filterRows(rows, filters({ mode: 'real' }), 'audit').map(row => row.id), [2]);
});
