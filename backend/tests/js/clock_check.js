// Vérifie js/clock.js : fuseau Africa/Djibouti (UTC+3) et limites des salutations. Exécuté par tests/test_clock_js.py.
const assert = require('assert');
const C = require('../../../js/clock.js');
const at = (h, m, s = 0) => Date.UTC(2026, 5, 15, h - 3, m, s);          // heure de Djibouti -> instant UTC (UTC+3)
const cases = [
  [4, 59, 59, 'evening'], [5, 0, 0, 'morning'], [11, 29, 59, 'morning'], [11, 30, 0, 'noon'], [14, 11, 8, 'noon'],
  [14, 19, 59, 'noon'], [14, 20, 0, 'afternoon'], [17, 59, 59, 'afternoon'], [18, 0, 0, 'evening'], [23, 59, 59, 'evening'],
  [0, 0, 0, 'evening'], [3, 30, 0, 'evening'],
];
for (const [h, m, s, want] of cases) assert.strictEqual(C.periodAt(at(h, m, s)), want, `${h}:${m}:${s}`);
assert.strictEqual(C.greeting(at(14, 11, 8)), 'Bon midi');
assert.strictEqual(C.greeting(at(14, 20)), 'Bon après-midi');
assert.strictEqual(C.time(at(14, 11, 8)), '14:11:08');
assert.strictEqual(C.time(Date.UTC(2026, 0, 1, 21, 0, 0)), '00:00:00');   // 21:00 UTC = minuit à Djibouti
assert.strictEqual(C.time(Date.UTC(2026, 6, 1, 21, 5, 9)), '00:05:09');   // pas d'heure d'été : même décalage en juillet
assert.strictEqual(C.ZONE, 'Africa/Djibouti');
// indépendant du fuseau du processus
process.env.TZ = 'America/Los_Angeles';
assert.strictEqual(C.time(at(7, 0, 1)), '07:00:01');
// fuseau du profil (EnviTime.zone(), js/auth.js) : l'horloge et la salutation suivent le pays de résidence
let zone = 'Europe/Paris';
global.EnviTime = { zone: () => zone };
assert.strictEqual(C.zone(), 'Europe/Paris');
assert.strictEqual(C.time(Date.UTC(2026, 0, 15, 12, 0, 0)), '13:00:00');   // hiver : UTC+1
assert.strictEqual(C.time(Date.UTC(2026, 6, 15, 12, 0, 0)), '14:00:00');   // été : UTC+2
assert.strictEqual(C.time(Date.UTC(2026, 2, 29, 0, 59, 59)), '01:59:59');  // juste avant le passage à l'heure d'été
assert.strictEqual(C.time(Date.UTC(2026, 2, 29, 1, 0, 0)), '03:00:00');    // 29/03/2026 01:00 UTC : 02:00 -> 03:00
assert.strictEqual(C.time(Date.UTC(2026, 9, 25, 1, 0, 0)), '02:00:00');    // 25/10/2026 : retour à l'heure d'hiver
assert.strictEqual(C.periodAt(Date.UTC(2026, 6, 15, 4, 0, 0)), 'morning');  // 06:00 à Paris (été)
zone = 'Asia/Dubai';
assert.strictEqual(C.time(Date.UTC(2026, 6, 15, 12, 0, 0)), '16:00:00');   // UTC+4, sans heure d'été
zone = 'Asia/Kolkata';
assert.strictEqual(C.time(Date.UTC(2026, 6, 15, 12, 0, 0)), '17:30:00');   // UTC+5:30
assert.strictEqual(C.greeting(Date.UTC(2026, 6, 15, 13, 0, 0)), 'Bonsoir'); // 18:30 en Inde
zone = 'America/New_York';
assert.strictEqual(C.time(Date.UTC(2026, 0, 15, 12, 0, 0)), '07:00:00');   // UTC-5 en hiver
assert.strictEqual(C.time(Date.UTC(2026, 6, 15, 12, 0, 0)), '08:00:00');   // UTC-4 en été
assert.strictEqual(C.greeting(Date.UTC(2026, 6, 15, 12, 0, 0)), 'Bonjour');
zone = 'Africa/Djibouti';
assert.strictEqual(C.greeting(Date.UTC(2026, 6, 15, 12, 0, 0)), 'Bon après-midi'); // 15:00 à Djibouti
delete global.EnviTime;
assert.strictEqual(C.zone(), 'Africa/Djibouti');                           // repli sans profil
console.log('clock ok');