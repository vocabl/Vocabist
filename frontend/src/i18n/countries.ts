/**
 * Countries and territories: ISO 3166-1 alpha-2 codes (all 249) plus XK (Kosovo).
 * English names are the fallback; when the engine supports Intl.DisplayNames the name is
 * shown in the interface language. Flags are generated from the code (regional-indicator
 * emoji), never stored. No country implies a language or an English variant.
 */

export type Country = { code: string; name: string };

// [code, English short name]
const DATA: [string, string][] = [
  ['AF', 'Afghanistan'], ['AX', 'Åland Islands'], ['AL', 'Albania'], ['DZ', 'Algeria'], ['AS', 'American Samoa'],
  ['AD', 'Andorra'], ['AO', 'Angola'], ['AI', 'Anguilla'], ['AQ', 'Antarctica'], ['AG', 'Antigua and Barbuda'],
  ['AR', 'Argentina'], ['AM', 'Armenia'], ['AW', 'Aruba'], ['AU', 'Australia'], ['AT', 'Austria'],
  ['AZ', 'Azerbaijan'], ['BS', 'Bahamas'], ['BH', 'Bahrain'], ['BD', 'Bangladesh'], ['BB', 'Barbados'],
  ['BY', 'Belarus'], ['BE', 'Belgium'], ['BZ', 'Belize'], ['BJ', 'Benin'], ['BM', 'Bermuda'],
  ['BT', 'Bhutan'], ['BO', 'Bolivia'], ['BQ', 'Caribbean Netherlands'], ['BA', 'Bosnia and Herzegovina'], ['BW', 'Botswana'],
  ['BV', 'Bouvet Island'], ['BR', 'Brazil'], ['IO', 'British Indian Ocean Territory'], ['BN', 'Brunei'], ['BG', 'Bulgaria'],
  ['BF', 'Burkina Faso'], ['BI', 'Burundi'], ['CV', 'Cape Verde'], ['KH', 'Cambodia'], ['CM', 'Cameroon'],
  ['CA', 'Canada'], ['KY', 'Cayman Islands'], ['CF', 'Central African Republic'], ['TD', 'Chad'], ['CL', 'Chile'],
  ['CN', 'China'], ['CX', 'Christmas Island'], ['CC', 'Cocos (Keeling) Islands'], ['CO', 'Colombia'], ['KM', 'Comoros'],
  ['CG', 'Congo - Brazzaville'], ['CD', 'Congo - Kinshasa'], ['CK', 'Cook Islands'], ['CR', 'Costa Rica'], ['CI', 'Côte d’Ivoire'],
  ['HR', 'Croatia'], ['CU', 'Cuba'], ['CW', 'Curaçao'], ['CY', 'Cyprus'], ['CZ', 'Czechia'],
  ['DK', 'Denmark'], ['DJ', 'Djibouti'], ['DM', 'Dominica'], ['DO', 'Dominican Republic'], ['EC', 'Ecuador'],
  ['EG', 'Egypt'], ['SV', 'El Salvador'], ['GQ', 'Equatorial Guinea'], ['ER', 'Eritrea'], ['EE', 'Estonia'],
  ['SZ', 'Eswatini'], ['ET', 'Ethiopia'], ['FK', 'Falkland Islands'], ['FO', 'Faroe Islands'], ['FJ', 'Fiji'],
  ['FI', 'Finland'], ['FR', 'France'], ['GF', 'French Guiana'], ['PF', 'French Polynesia'], ['TF', 'French Southern Territories'],
  ['GA', 'Gabon'], ['GM', 'Gambia'], ['GE', 'Georgia'], ['DE', 'Germany'], ['GH', 'Ghana'],
  ['GI', 'Gibraltar'], ['GR', 'Greece'], ['GL', 'Greenland'], ['GD', 'Grenada'], ['GP', 'Guadeloupe'],
  ['GU', 'Guam'], ['GT', 'Guatemala'], ['GG', 'Guernsey'], ['GN', 'Guinea'], ['GW', 'Guinea-Bissau'],
  ['GY', 'Guyana'], ['HT', 'Haiti'], ['HM', 'Heard and McDonald Islands'], ['VA', 'Vatican City'], ['HN', 'Honduras'],
  ['HK', 'Hong Kong'], ['HU', 'Hungary'], ['IS', 'Iceland'], ['IN', 'India'], ['ID', 'Indonesia'],
  ['IR', 'Iran'], ['IQ', 'Iraq'], ['IE', 'Ireland'], ['IM', 'Isle of Man'], ['IL', 'Israel'],
  ['IT', 'Italy'], ['JM', 'Jamaica'], ['JP', 'Japan'], ['JE', 'Jersey'], ['JO', 'Jordan'],
  ['KZ', 'Kazakhstan'], ['KE', 'Kenya'], ['KI', 'Kiribati'], ['KP', 'North Korea'], ['KR', 'South Korea'],
  ['XK', 'Kosovo'], ['KW', 'Kuwait'], ['KG', 'Kyrgyzstan'], ['LA', 'Laos'], ['LV', 'Latvia'],
  ['LB', 'Lebanon'], ['LS', 'Lesotho'], ['LR', 'Liberia'], ['LY', 'Libya'], ['LI', 'Liechtenstein'],
  ['LT', 'Lithuania'], ['LU', 'Luxembourg'], ['MO', 'Macao'], ['MG', 'Madagascar'], ['MW', 'Malawi'],
  ['MY', 'Malaysia'], ['MV', 'Maldives'], ['ML', 'Mali'], ['MT', 'Malta'], ['MH', 'Marshall Islands'],
  ['MQ', 'Martinique'], ['MR', 'Mauritania'], ['MU', 'Mauritius'], ['YT', 'Mayotte'], ['MX', 'Mexico'],
  ['FM', 'Micronesia'], ['MD', 'Moldova'], ['MC', 'Monaco'], ['MN', 'Mongolia'], ['ME', 'Montenegro'],
  ['MS', 'Montserrat'], ['MA', 'Morocco'], ['MZ', 'Mozambique'], ['MM', 'Myanmar (Burma)'], ['NA', 'Namibia'],
  ['NR', 'Nauru'], ['NP', 'Nepal'], ['NL', 'Netherlands'], ['NC', 'New Caledonia'], ['NZ', 'New Zealand'],
  ['NI', 'Nicaragua'], ['NE', 'Niger'], ['NG', 'Nigeria'], ['NU', 'Niue'], ['NF', 'Norfolk Island'],
  ['MK', 'North Macedonia'], ['MP', 'Northern Mariana Islands'], ['NO', 'Norway'], ['OM', 'Oman'], ['PK', 'Pakistan'],
  ['PW', 'Palau'], ['PS', 'Palestinian Territories'], ['PA', 'Panama'], ['PG', 'Papua New Guinea'], ['PY', 'Paraguay'],
  ['PE', 'Peru'], ['PH', 'Philippines'], ['PN', 'Pitcairn Islands'], ['PL', 'Poland'], ['PT', 'Portugal'],
  ['PR', 'Puerto Rico'], ['QA', 'Qatar'], ['RE', 'Réunion'], ['RO', 'Romania'], ['RU', 'Russia'],
  ['RW', 'Rwanda'], ['BL', 'St. Barthélemy'], ['SH', 'St. Helena'], ['KN', 'St. Kitts and Nevis'], ['LC', 'St. Lucia'],
  ['MF', 'St. Martin'], ['PM', 'St. Pierre and Miquelon'], ['VC', 'St. Vincent and Grenadines'], ['WS', 'Samoa'], ['SM', 'San Marino'],
  ['ST', 'São Tomé and Príncipe'], ['SA', 'Saudi Arabia'], ['SN', 'Senegal'], ['RS', 'Serbia'], ['SC', 'Seychelles'],
  ['SL', 'Sierra Leone'], ['SG', 'Singapore'], ['SX', 'Sint Maarten'], ['SK', 'Slovakia'], ['SI', 'Slovenia'],
  ['SB', 'Solomon Islands'], ['SO', 'Somalia'], ['ZA', 'South Africa'], ['GS', 'South Georgia and South Sandwich Islands'], ['SS', 'South Sudan'],
  ['ES', 'Spain'], ['LK', 'Sri Lanka'], ['SD', 'Sudan'], ['SR', 'Suriname'], ['SJ', 'Svalbard and Jan Mayen'],
  ['SE', 'Sweden'], ['CH', 'Switzerland'], ['SY', 'Syria'], ['TW', 'Taiwan'], ['TJ', 'Tajikistan'],
  ['TZ', 'Tanzania'], ['TH', 'Thailand'], ['TL', 'Timor-Leste'], ['TG', 'Togo'], ['TK', 'Tokelau'],
  ['TO', 'Tonga'], ['TT', 'Trinidad and Tobago'], ['TN', 'Tunisia'], ['TR', 'Türkiye'], ['TM', 'Turkmenistan'],
  ['TC', 'Turks and Caicos Islands'], ['TV', 'Tuvalu'], ['UG', 'Uganda'], ['UA', 'Ukraine'], ['AE', 'United Arab Emirates'],
  ['GB', 'United Kingdom'], ['US', 'United States'], ['UM', 'U.S. Outlying Islands'], ['UY', 'Uruguay'], ['UZ', 'Uzbekistan'],
  ['VU', 'Vanuatu'], ['VE', 'Venezuela'], ['VN', 'Vietnam'], ['VG', 'British Virgin Islands'], ['VI', 'U.S. Virgin Islands'],
  ['WF', 'Wallis and Futuna'], ['EH', 'Western Sahara'], ['YE', 'Yemen'], ['ZM', 'Zambia'], ['ZW', 'Zimbabwe'],
];

/** Shown first, in this order (primary markets, then widely chosen others). */
export const POPULAR_CODES = ['US', 'GB', 'CA', 'AU', 'DE', 'FR', 'NL', 'IE', 'ES', 'IT', 'CH', 'SE', 'NO', 'DK', 'FI', 'IN', 'SG', 'AE'];

export const COUNTRY_CODES: string[] = DATA.map(([c]) => c);
const ENGLISH: Record<string, string> = Object.fromEntries(DATA);

export function isCountryCode(code: unknown): code is string {
  return typeof code === 'string' && code.toUpperCase() in ENGLISH;
}

/** Flag emoji from the two letters (regional indicator symbols). */
export function flagEmoji(code: string): string {
  if (!/^[A-Za-z]{2}$/.test(code)) return '';
  return String.fromCodePoint(...code.toUpperCase().split('').map((ch) => 0x1f1e6 + ch.charCodeAt(0) - 65));
}

let displayCache: { locale: string; dn: { of: (c: string) => string | undefined } | null } | null = null;

function displayNames(locale: string) {
  if (displayCache?.locale === locale) return displayCache.dn;
  let dn: { of: (c: string) => string | undefined } | null = null;
  try {
    const DN = (Intl as unknown as { DisplayNames?: new (l: string[], o: { type: string }) => { of: (c: string) => string | undefined } }).DisplayNames;
    if (DN) dn = new DN([locale], { type: 'region' });
  } catch {
    dn = null;
  }
  displayCache = { locale, dn };
  return dn;
}

/** Name in the interface language when available, else English. */
export function countryName(code: string, locale = 'en'): string {
  const c = code.toUpperCase();
  if (locale !== 'en') {
    const name = displayNames(locale)?.of(c);
    if (name && name !== c) return name;
  }
  return ENGLISH[c] ?? c;
}

const fold = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();

export function sortedCountries(locale = 'en'): Country[] {
  const list = COUNTRY_CODES.map((code) => ({ code, name: countryName(code, locale) }));
  let cmp: (a: string, b: string) => number;
  try {
    const collator = new Intl.Collator(locale, { sensitivity: 'base' });
    cmp = collator.compare;
  } catch {
    cmp = (a, b) => fold(a).localeCompare(fold(b));
  }
  return list.sort((a, b) => cmp(a.name, b.name));
}

export function popularCountries(locale = 'en'): Country[] {
  return POPULAR_CODES.map((code) => ({ code, name: countryName(code, locale) }));
}

/**
 * Search by name (interface language and English, accents ignored) or by ISO code.
 * An exact code match comes first, then names starting with the query, then the rest.
 */
export function searchCountries(query: string, locale = 'en'): Country[] {
  const q = fold(query);
  if (!q) return sortedCountries(locale);
  const all = sortedCountries(locale);
  const scored: { c: Country; s: number }[] = [];
  for (const c of all) {
    const names = [fold(c.name), fold(ENGLISH[c.code] ?? '')];
    let s = -1;
    if (c.code.toLowerCase() === q) s = 0;
    else if (names.some((n) => n.startsWith(q))) s = 1;
    else if (names.some((n) => n.split(/[\s\-(),.]+/).some((w) => w.startsWith(q)))) s = 2;
    else if (names.some((n) => n.includes(q))) s = 3;
    if (s >= 0) scored.push({ c, s });
  }
  return scored.sort((a, b) => a.s - b.s).map((x) => x.c);
}

/** A sensible suggestion from the device locale's region ("en-GB" -> GB). Only a suggestion. */
export function suggestedCountry(deviceLocales: readonly string[]): string | null {
  for (const tag of deviceLocales) {
    const m = /[-_]([A-Za-z]{2})(?:$|[-_])/.exec(tag);
    if (m && isCountryCode(m[1])) return m[1].toUpperCase();
  }
  return null;
}
