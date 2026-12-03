import test from 'node:test';
import assert from 'node:assert/strict';
import { isBackdropPointer } from './dialogDismiss.js';

const dialog = { getBoundingClientRect: () => ({ left: 100, right: 400, top: 100, bottom: 300 }) };
const pointer = (clientX, clientY, overrides = {}) => ({ target: dialog, currentTarget: dialog, button: 0, clientX, clientY, ...overrides });

test('primary pointer outside any dialog edge is a backdrop press', () => {
  for (const [x, y] of [[99, 200], [401, 200], [200, 99], [200, 301]]) {
    assert.equal(isBackdropPointer(pointer(x, y)), true);
  }
});

test('content, padding and border do not dismiss the dialog', () => {
  for (const [x, y] of [[200, 200], [100, 100], [400, 300]]) {
    assert.equal(isBackdropPointer(pointer(x, y)), false);
  }
  assert.equal(isBackdropPointer(pointer(0, 0, { target: {} })), false);
});

test('secondary mouse buttons never dismiss a dialog', () => {
  assert.equal(isBackdropPointer(pointer(0, 0, { button: 2 })), false);
  assert.equal(isBackdropPointer(pointer(0, 0, { button: 1 })), false);
});
