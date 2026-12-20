import test from 'node:test';
import assert from 'node:assert/strict';
import {
  analyzeInput,
  decodeLayers,
  encodeLayers,
  isWellFormedUtf16,
  normalizePercentEncoding,
  runFixtures,
  whitespaceInspector,
} from '../browser-extension/normalizationLab.js';

test('round-trips percent encoding through three layers', () => {
  const encoded = encodeLayers('/booking/seat', 3).at(-1);
  assert.equal(decodeLayers(encoded, 3).values.at(-1), '/booking/seat');
});

test('flags malformed percent encoding and normalizes unreserved bytes', () => {
  assert.equal(normalizePercentEncoding('%62%6f%6f%6b%69%6e%67').value, 'booking');
  assert.equal(normalizePercentEncoding('%2').malformed, true);
});

test('detects Unicode normalization differences and malformed UTF-16', () => {
  const report = analyzeInput('Cafe\u0301');
  assert.notEqual(report.unicode.forms.NFC, report.input);
  assert.equal(isWellFormedUtf16(String.fromCharCode(0xd800)), false);
});

test('distinguishes ASCII and Unicode whitespace handling', () => {
  const report = whitespaceInspector('\t seat\u00a0map \n');
  assert.equal(report.containsUnicodeWhitespace, true);
  assert.notEqual(report.asciiCollapsed, report.unicodeCollapsed);
});

test('differential report is local-only and JSON serializable', () => {
  const report = analyzeInput('%252Fseat', { contentType: 'text/plain; charset=UTF-8' });
  assert.equal(report.differential.productionRequestSent, false);
  assert.doesNotThrow(() => JSON.stringify(report));
  assert.equal(runFixtures().length, 4);
});
