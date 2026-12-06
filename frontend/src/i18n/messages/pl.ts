import type { Messages } from './en';

// Polish: onboarding and common labels only (other strings fall back to English).
// Machine-authored; needs native review.
const pl: Partial<Messages> = {
  'common.continue': 'Dalej', 'common.back': 'Wstecz', 'common.skip': 'Pomiń', 'common.save': 'Zapisz',
  'common.done': 'Gotowe', 'common.cancel': 'Anuluj', 'common.change': 'Zmień', 'common.notSet': 'Nie ustawiono',
  'common.search': 'Szukaj', 'common.noMatches': 'Brak wyników', 'common.stepOf': 'Krok {current} z {total}',
  'welcome.title': 'Zbuduj lepsze słownictwo.',
  'welcome.subtitle': 'Odkrywaj słowa. Rozumiej ich znaczenie. Używaj ich z pewnością siebie.',
  'welcome.getStarted': 'Zaczynamy', 'welcome.haveAccount': 'Mam już konto',
  'country.title': 'Gdzie mieszkasz?', 'country.subtitle': 'Dzięki temu dobierzemy trafne przykłady. Nie zmienia to języka ani odmiany angielskiego, której się uczysz.',
  'country.search': 'Szukaj kraju lub kodu', 'country.popular': 'Popularne', 'country.all': 'Wszystkie kraje i regiony',
  'language.title': 'W jakim języku wolisz się uczyć?', 'language.interface': 'Język aplikacji',
  'language.interfaceHint': 'Menu, instrukcje i komunikaty.', 'language.explanation': 'Wyjaśniaj znaczenia w języku',
  'language.explanationHint': 'Słowa pozostają po angielsku. Znaczenia mogą być wyjaśniane w tym języku.',
  'language.partial': 'Częściowo przetłumaczone',
  'english.title': 'Którego angielskiego chcesz się uczyć?', 'english.subtitle': 'Możesz to zmienić w dowolnym momencie. Nie zależy to od miejsca zamieszkania.',
  'english.international': 'Angielski międzynarodowy', 'english.internationalDesc': 'Słowa rozumiane wszędzie, z wyjaśnieniem różnic regionalnych.',
  'english.american': 'Angielski amerykański', 'english.americanDesc': 'Pisownia, słownictwo i wymowa z USA.',
  'english.british': 'Angielski brytyjski', 'english.britishDesc': 'Pisownia, słownictwo i wymowa z Wielkiej Brytanii.',
  'english.australian': 'Angielski australijski', 'english.australianDesc': 'Australijska pisownia i użycie.',
  'english.canadian': 'Angielski kanadyjski', 'english.canadianDesc': 'Kanadyjska pisownia i użycie.',
  'goals.title': 'Co chcesz osiągnąć?', 'goals.subtitle': 'Wybierz wszystko, co pasuje.',
  'goal.everyday': 'Poprawić codzienny angielski', 'goal.speaking': 'Mówić pewniej', 'goal.professional': 'Lepiej komunikować się w pracy',
  'goal.study_abroad': 'Przygotować się do studiów za granicą', 'goal.academic': 'Rozwinąć słownictwo akademickie',
  'goal.reading': 'Swobodnie czytać zaawansowany angielski', 'goal.writing': 'Pisać jaśniej',
  'goal.proficiency_test': 'Przygotować się do egzaminu z angielskiego', 'goal.career': 'Rozwijać karierę',
  'daily.title': 'Ile czasu dziennie?', 'daily.subtitle': 'Krótka, regularna nauka działa najlepiej.',
  'daily.minutes': { one: '{count} minuta', few: '{count} minuty', many: '{count} minut', other: '{count} minuty' },
  'daily.recommended': 'Zalecane',
  'notify.title': 'Trzymaj tempo', 'notify.subtitle': 'Krótkie przypomnienie we właściwym momencie bardzo ułatwia codzienny nawyk.',
  'notify.daily': 'Codzienne przypomnienie', 'notify.review': 'Przypomnienia o powtórkach', 'notify.streak': 'Przypomnienie o serii',
  'notify.note': 'Przypomnienia pojawią się w przyszłej aktualizacji. Zanim jakieś wyślemy, poprosimy o zgodę.',
  'summary.title': 'Tu zaczyna się Twoja nauka.', 'summary.country': 'Miejsce', 'summary.language': 'Język aplikacji',
  'summary.english': 'Angielski', 'summary.goal': 'Cel', 'summary.daily': 'Dziennie', 'summary.start': 'Zacznij naukę',
  'summary.account': 'Załóż bezpłatne konto, aby zapisać wybory i postępy.',
};
export default pl;
