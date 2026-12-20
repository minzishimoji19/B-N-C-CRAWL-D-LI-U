const HEX = /^[0-9a-fA-F]{2}$/;
const toText = (value) => typeof value === 'string' ? value : String(value ?? '');

function safeDecode(value) {
  try {
    return { value: decodeURIComponent(value), error: null };
  } catch (error) {
    return { value: null, error: String(error.message || error) };
  }
}

export function encodeLayers(input, layers = 3) {
  const values = [toText(input)];
  for (let i = 0; i < layers; i += 1) values.push(encodeURIComponent(values.at(-1)));
  return values;
}

export function decodeLayers(input, layers = 3) {
  const values = [toText(input)];
  const errors = [];
  for (let i = 0; i < layers; i += 1) {
    const result = safeDecode(values.at(-1));
    if (result.error) {
      errors.push({ layer: i + 1, error: result.error });
      break;
    }
    values.push(result.value);
    if (result.value === values.at(-2)) break;
  }
  return { values, errors };
}

export function normalizePercentEncoding(input) {
  const source = toText(input);
  let malformed = false;
  const normalized = source.replace(/%([0-9a-fA-F]{2})/g, (_, hex) => {
    const byte = Number.parseInt(hex, 16);
    const character = String.fromCharCode(byte);
    // RFC 3986 unreserved characters have an equivalent literal form.
    if (/[A-Za-z0-9._~-]/.test(character)) return character;
    return `%${hex.toUpperCase()}`;
  });
  for (let index = 0; index < source.length; index += 1) {
    if (source[index] === '%' && !HEX.test(source.slice(index + 1, index + 3))) malformed = true;
  }
  return { value: normalized, malformed };
}

export function isWellFormedUtf16(input) {
  const value = toText(input);
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = value.charCodeAt(i + 1);
      if (Number.isNaN(next) || next < 0xdc00 || next > 0xdfff) return false;
      i += 1;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      return false;
    }
  }
  return true;
}

export function unicodeInspector(input) {
  const value = toText(input);
  const forms = {};
  for (const form of ['NFC', 'NFD', 'NFKC', 'NFKD']) forms[form] = value.normalize(form);
  const codePoints = Array.from(value).map((character) => ({
    character,
    codePoint: `U+${character.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}`,
  }));
  return {
    wellFormedUtf16: isWellFormedUtf16(value),
    codePointCount: codePoints.length,
    codePoints,
    forms,
    normalizationDifferences: Object.fromEntries(
      Object.entries(forms).filter(([, normalized]) => normalized !== value)
    ),
  };
}

export function whitespaceInspector(input) {
  const value = toText(input);
  return {
    original: value,
    trimmed: value.trim(),
    asciiCollapsed: value.replace(/[\t\n\f\r ]+/g, ' ').trim(),
    unicodeCollapsed: value.replace(/\s+/gu, ' ').trim(),
    leadingWhitespace: /^\s/u.test(value),
    trailingWhitespace: /\s$/u.test(value),
    containsUnicodeWhitespace: /[\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/u.test(value),
  };
}

export function caseInspector(input) {
  const value = toText(input);
  return {
    original: value,
    lower: value.toLowerCase(),
    upper: value.toUpperCase(),
    localeLowerEn: value.toLocaleLowerCase('en-US'),
    localeUpperEn: value.toLocaleUpperCase('en-US'),
    differsFromLower: value !== value.toLowerCase(),
    differsFromUpper: value !== value.toUpperCase(),
  };
}

export function charsetInspector(contentType = 'text/plain; charset=UTF-8') {
  const value = String(contentType ?? '');
  const match = value.match(/charset\s*=\s*["']?([^;"'\s]+)/i);
  return {
    contentType: value,
    declaredCharset: match ? match[1].toLowerCase() : null,
    supportedByBrowserLab: !match || ['utf-8', 'utf8', 'us-ascii', 'iso-8859-1', 'latin1'].includes(match[1].toLowerCase()),
    note: match ? 'Declaration is analyzed locally; no HTTP request is sent.' : 'No charset declaration found; UTF-8 is assumed for this lab.',
  };
}

function compare(name, left, right) {
  return { name, equal: left === right, left, right };
}

export function analyzeInput(input, options = {}) {
  const value = toText(input);
  const encoded = encodeLayers(value, 3);
  const decoded = decodeLayers(encoded.at(-1), 3);
  const percent = normalizePercentEncoding(value);
  const unicode = unicodeInspector(value);
  const whitespace = whitespaceInspector(value);
  const casing = caseInspector(value);
  const charset = charsetInspector(options.contentType);
  const comparisons = [
    compare('NFC vs original', unicode.forms.NFC, value),
    compare('NFD vs original', unicode.forms.NFD, value),
    compare('ASCII vs Unicode whitespace collapse', whitespace.asciiCollapsed, whitespace.unicodeCollapsed),
    compare('lowercase vs locale lowercase', casing.lower, casing.localeLowerEn),
    compare('decode(encode(input)) vs input', safeDecode(encodeURIComponent(value)).value, value),
  ];
  const mismatches = comparisons.filter((item) => !item.equal);
  const malformed = percent.malformed || decoded.errors.length > 0 || !unicode.wellFormedUtf16;
  return {
    input: value,
    generatedAt: new Date().toISOString(),
    encoding: { encodedLayers: encoded, decodedLayers: decoded.values, decodeErrors: decoded.errors, percentNormalization: percent },
    unicode,
    charset,
    case: casing,
    whitespace,
    differential: {
      comparisons,
      mismatchCount: mismatches.length,
      mismatches,
      severity: malformed ? 'high' : mismatches.length >= 2 ? 'medium' : mismatches.length ? 'low' : 'none',
      productionRequestSent: false,
    },
  };
}

export const DEFAULT_FIXTURES = [
  { name: 'Percent encoding', input: '%252Fbooking%2Fseat' },
  { name: 'Unicode composed/decomposed', input: 'Cafe\u0301 Hà Nội' },
  { name: 'Whitespace variants', input: '\t  seat\u00a0map  \n' },
  { name: 'Case normalization', input: 'Cinema/Booking/SeatMap' },
];

export function runFixtures() {
  return DEFAULT_FIXTURES.map((fixture) => ({ ...fixture, report: analyzeInput(fixture.input) }));
}

