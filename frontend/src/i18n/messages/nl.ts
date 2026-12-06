import type { Messages } from './en';

// Dutch: onboarding and common labels only (other strings fall back to English).
// Machine-authored; needs native review.
const nl: Partial<Messages> = {
  'common.continue': 'Doorgaan', 'common.back': 'Terug', 'common.skip': 'Overslaan', 'common.save': 'Opslaan',
  'common.done': 'Klaar', 'common.cancel': 'Annuleren', 'common.change': 'Wijzigen', 'common.notSet': 'Niet ingesteld',
  'common.search': 'Zoeken', 'common.noMatches': 'Geen resultaten', 'common.stepOf': 'Stap {current} van {total}',
  'welcome.title': 'Bouw een betere woordenschat op.',
  'welcome.subtitle': 'Ontdek woorden. Begrijp de betekenis. Gebruik ze met vertrouwen.',
  'welcome.getStarted': 'Aan de slag', 'welcome.haveAccount': 'Ik heb al een account',
  'country.title': 'Waar woon je?', 'country.subtitle': 'Zo kiezen we relevante voorbeelden. Je taal en het Engels dat je leert veranderen niet.',
  'country.search': 'Zoek op land of code', 'country.popular': 'Populair', 'country.all': 'Alle landen en regio’s',
  'language.title': 'In welke taal wil je liever leren?', 'language.interface': 'Taal van de app',
  'language.interfaceHint': 'Menu’s, instructies en berichten.', 'language.explanation': 'Betekenissen uitleggen in',
  'language.explanationHint': 'De woorden blijven Engels. Betekenissen kunnen in deze taal worden uitgelegd.',
  'language.partial': 'Gedeeltelijk vertaald',
  'english.title': 'Welk Engels wil je leren?', 'english.subtitle': 'Je kunt dit altijd wijzigen. Het hangt niet af van waar je woont.',
  'english.international': 'Internationaal Engels', 'english.internationalDesc': 'Overal begrepen woorden, met uitleg over regionale verschillen.',
  'english.american': 'Amerikaans Engels', 'english.americanDesc': 'Spelling, woordenschat en uitspraak uit de VS.',
  'english.british': 'Brits Engels', 'english.britishDesc': 'Spelling, woordenschat en uitspraak uit het VK.',
  'english.australian': 'Australisch Engels', 'english.australianDesc': 'Australische spelling en gebruik.',
  'english.canadian': 'Canadees Engels', 'english.canadianDesc': 'Canadese spelling en gebruik.',
  'goals.title': 'Wat wil je bereiken?', 'goals.subtitle': 'Kies alles wat van toepassing is.',
  'goal.everyday': 'Mijn dagelijkse Engels verbeteren', 'goal.speaking': 'Met meer zelfvertrouwen spreken', 'goal.professional': 'Beter communiceren op het werk',
  'goal.study_abroad': 'Me voorbereiden op studeren in het buitenland', 'goal.academic': 'Academische woordenschat opbouwen',
  'goal.reading': 'Moeiteloos geavanceerd Engels lezen', 'goal.writing': 'Duidelijker schrijven',
  'goal.proficiency_test': 'Me voorbereiden op een Engelse toets', 'goal.career': 'Groeien in mijn loopbaan',
  'daily.title': 'Hoeveel tijd per dag?', 'daily.subtitle': 'Korte, regelmatige oefening werkt het best.',
  'daily.minutes': { one: '{count} minuut', other: '{count} minuten' }, 'daily.recommended': 'Aanbevolen',
  'notify.title': 'Blijf op koers', 'notify.subtitle': 'Een korte herinnering op het juiste moment maakt een dagelijkse gewoonte veel makkelijker.',
  'notify.daily': 'Dagelijkse herinnering', 'notify.review': 'Herhalingsherinneringen', 'notify.streak': 'Reeksherinnering',
  'notify.note': 'Herinneringen komen in een volgende update. We vragen eerst om je toestemming.',
  'summary.title': 'Hier begint je leertraject.', 'summary.country': 'Woonplaats', 'summary.language': 'Taal van de app',
  'summary.english': 'Engels', 'summary.goal': 'Doel', 'summary.daily': 'Per dag', 'summary.start': 'Begin met leren',
  'summary.account': 'Maak een gratis account om je keuzes en voortgang te bewaren.',
};
export default nl;
