import type { Messages } from './en';

// Italian: onboarding and common labels only (other strings fall back to English).
// Machine-authored; needs native review.
const it: Partial<Messages> = {
  'common.continue': 'Continua', 'common.back': 'Indietro', 'common.skip': 'Salta', 'common.save': 'Salva',
  'common.done': 'Fatto', 'common.cancel': 'Annulla', 'common.change': 'Modifica', 'common.notSet': 'Non impostato',
  'common.search': 'Cerca', 'common.noMatches': 'Nessun risultato', 'common.stepOf': 'Passo {current} di {total}',
  'welcome.title': 'Costruisci un vocabolario migliore.',
  'welcome.subtitle': 'Scopri parole. Capisci il significato. Usale con sicurezza.',
  'welcome.getStarted': 'Inizia', 'welcome.haveAccount': 'Ho già un account',
  'country.title': 'Dove ti trovi?', 'country.subtitle': "Ci aiuta a scegliere esempi pertinenti. Non cambia la tua lingua né l'inglese che impari.",
  'country.search': 'Cerca paese o codice', 'country.popular': 'Più scelti', 'country.all': 'Tutti i paesi e le regioni',
  'language.title': 'In quale lingua preferisci imparare?', 'language.interface': "Lingua dell'app",
  'language.interfaceHint': 'Menu, istruzioni e messaggi.', 'language.explanation': 'Spiega i significati in',
  'language.explanationHint': 'Le parole restano in inglese. I significati possono essere spiegati in questa lingua.',
  'language.partial': 'Traduzione parziale',
  'english.title': 'Quale inglese vuoi imparare?', 'english.subtitle': 'Puoi cambiarlo quando vuoi. Non dipende da dove vivi.',
  'english.international': 'Inglese internazionale', 'english.internationalDesc': 'Parole comprese ovunque, con le differenze regionali spiegate.',
  'english.american': 'Inglese americano', 'english.americanDesc': 'Ortografia, lessico e pronuncia degli Stati Uniti.',
  'english.british': 'Inglese britannico', 'english.britishDesc': 'Ortografia, lessico e pronuncia del Regno Unito.',
  'english.australian': 'Inglese australiano', 'english.australianDesc': 'Ortografia e uso australiani.',
  'english.canadian': 'Inglese canadese', 'english.canadianDesc': 'Ortografia e uso canadesi.',
  'goals.title': 'Cosa vuoi ottenere?', 'goals.subtitle': 'Scegli tutte le opzioni che ti interessano.',
  'goal.everyday': "Migliorare l'inglese di tutti i giorni", 'goal.speaking': 'Parlare con più sicurezza', 'goal.professional': 'Comunicare meglio al lavoro',
  'goal.study_abroad': "Prepararmi a studiare all'estero", 'goal.academic': 'Ampliare il lessico accademico',
  'goal.reading': 'Leggere inglese avanzato con facilità', 'goal.writing': 'Scrivere in modo più chiaro',
  'goal.proficiency_test': 'Prepararmi a un esame di inglese', 'goal.career': 'Crescere nella carriera',
  'daily.title': 'Quanto tempo al giorno?', 'daily.subtitle': 'Una pratica breve e regolare funziona meglio.',
  'daily.minutes': { one: '{count} minuto', other: '{count} minuti' }, 'daily.recommended': 'Consigliato',
  'notify.title': 'Mantieni il ritmo', 'notify.subtitle': "Un breve promemoria al momento giusto aiuta molto a creare un'abitudine.",
  'notify.daily': 'Promemoria giornaliero', 'notify.review': 'Promemoria di ripasso', 'notify.streak': 'Promemoria della serie',
  'notify.note': 'I promemoria arriveranno con un prossimo aggiornamento. Ti chiederemo il permesso prima di inviarne.',
  'summary.title': 'Il tuo percorso inizia qui.', 'summary.country': 'Paese', 'summary.language': "Lingua dell'app",
  'summary.english': 'Inglese', 'summary.goal': 'Obiettivo', 'summary.daily': 'Ogni giorno', 'summary.start': 'Inizia a imparare',
  'summary.account': 'Crea un account gratuito per salvare le tue scelte e i tuoi progressi.',
};
export default it;
