/**
 * English interface strings: the complete reference and the fallback for every other
 * language. Keys are flat; plural strings are objects keyed by Intl.PluralRules category.
 * Screens outside onboarding and Preferences still use inline English (see docs/I18N.md).
 */
export type PluralForms = { zero?: string; one?: string; two?: string; few?: string; many?: string; other: string };

const en = {
  'common.continue': 'Continue',
  'common.back': 'Back',
  'common.skip': 'Skip',
  'common.save': 'Save',
  'common.done': 'Done',
  'common.cancel': 'Cancel',
  'common.change': 'Change',
  'common.notSet': 'Not set',
  'common.search': 'Search',
  'common.noMatches': 'No matches',
  'common.stepOf': 'Step {current} of {total}',

  'welcome.title': 'Build a better vocabulary.',
  'welcome.subtitle': 'Discover words. Understand meaning. Use them with confidence.',
  'welcome.getStarted': 'Get started',
  'welcome.haveAccount': 'I already have an account',

  'country.title': 'Where are you based?',
  'country.subtitle': "This helps us choose relevant examples. It doesn't change your language or the English you learn.",
  'country.search': 'Search by country or code',
  'country.popular': 'Popular',
  'country.all': 'All countries and regions',

  'language.title': 'What language would you prefer for learning?',
  'language.interface': 'App language',
  'language.interfaceHint': 'Menus, instructions and messages.',
  'language.explanation': 'Explain meanings in',
  'language.explanationHint': 'Words stay in English. Meanings can be explained in this language.',
  'language.partial': 'Partly translated',

  'english.title': 'Which English would you like to learn?',
  'english.subtitle': "You can change this any time. It doesn't depend on where you live.",
  'english.international': 'International English',
  'english.internationalDesc': 'Widely understood words, with regional differences explained.',
  'english.american': 'American English',
  'english.americanDesc': 'US spelling, vocabulary and pronunciation.',
  'english.british': 'British English',
  'english.britishDesc': 'UK spelling, vocabulary and pronunciation.',
  'english.australian': 'Australian English',
  'english.australianDesc': 'Australian spelling and usage.',
  'english.canadian': 'Canadian English',
  'english.canadianDesc': 'Canadian spelling and usage.',

  'goals.title': 'What would you like to achieve?',
  'goals.subtitle': 'Choose any that apply. You can change them later.',
  'goal.everyday': 'Improve everyday English',
  'goal.speaking': 'Speak more confidently',
  'goal.professional': 'Communicate better at work',
  'goal.study_abroad': 'Prepare to study abroad',
  'goal.academic': 'Build academic vocabulary',
  'goal.reading': 'Read advanced English with ease',
  'goal.writing': 'Write more clearly',
  'goal.proficiency_test': 'Prepare for an English test',
  'goal.career': 'Grow my career',

  'daily.title': 'How much time each day?',
  'daily.subtitle': 'Short, regular practice works best.',
  'daily.minutes': { one: '{count} minute', other: '{count} minutes' },
  'daily.recommended': 'Recommended',

  'notify.title': 'Stay on track',
  'notify.subtitle': 'A short reminder at the right time makes a daily habit much easier.',
  'notify.daily': 'Daily learning reminder',
  'notify.review': 'Review reminders',
  'notify.streak': 'Streak reminder',
  'notify.note': "Reminders come in a future update. We'll ask your permission before sending any.",

  'onb.english.title': 'Your English',

  'onb.english.subtitle': 'This helps Vocabist choose words at the right level. You can change everything later.',

  'onb.level': 'Your level',

  'onb.levelHint': 'Not sure? Choose “Not sure”: Vocabist starts at B1 and adapts as you practise.',

  'onb.notSure': 'Not sure',

  'onb.variety': 'English variety',

  'onb.country': 'Country (optional)',

  'onb.countrySuggested': 'Use {country}',

  'onb.goals.title': 'Your goals',

  'onb.goals.subtitle': 'Choose any that apply, or skip this for now.',

  'onb.routine.title': 'Your routine',

  'onb.routine.words': 'About {count} words a day',

  'onb.routine.note': 'The number of words is an estimate: reviews that are due come first, then new words.',

  'onb.createAccount': 'Create my account',

  'onb.startLearning': 'Start learning',

  'summary.title': 'Your learning journey starts here.',
  'summary.country': 'Based in',
  'summary.language': 'App language',
  'summary.english': 'English',
  'summary.goal': 'Goal',
  'summary.daily': 'Each day',
  'summary.start': 'Start learning',
  'summary.account': 'Create a free account to save your choices and progress.',

  'prefs.title': 'Preferences',
  'prefs.historySafe': 'Changing these never affects your progress, streak or saved words.',
  'prefs.regional': 'Language & region',
  'prefs.country': 'Country or region',
  'prefs.english': 'English variant',
  'prefs.interface': 'App language',
  'prefs.explanation': 'Explain meanings in',
  'prefs.timezone': 'Time zone',
  'prefs.timezoneDevice': "Use this device's time zone",
  'prefs.timezoneManual': 'Choose a time zone',
  'prefs.timezoneHint': 'Your time zone decides when each learning day starts: daily goals, reviews, streaks and reminders.',
  'prefs.timezoneCurrent': 'Learning day follows {zone}',
  'prefs.timezoneUpdated': 'Last updated {date}',
  'prefs.display': 'Display',
  'prefs.appearance': 'Appearance',
  'appearance.system': 'System',
  'appearance.light': 'Light',
  'appearance.dark': 'Dark',
  'prefs.appearanceNote': 'Vocabist uses a light appearance for now. Your choice is saved for a later update.',
  'prefs.appearanceLightOnly': "Vocabist uses a light appearance. Dark mode isn't available yet.",
  'prefs.appearanceChoice': "System follows your phone's light or dark setting. Your choice is kept on this device and in your account.",
  'prefs.timeFormat': 'Time format',
  'time.auto': 'Automatic',
  'time.12h': '12-hour',
  'time.24h': '24-hour',
  'prefs.dateFormat': 'Date format',
  'date.auto': 'Automatic',
  'prefs.weekStart': 'Week starts on',
  'week.auto': 'Automatic',
  'week.monday': 'Monday',
  'week.sunday': 'Sunday',
  'week.saturday': 'Saturday',
  'prefs.learning': 'Learning',
  'prefs.dailyGoal': 'Daily goal',
  'prefs.goals': 'Goals',
  'prefs.difficulty': 'Difficulty',
  'difficulty.gentle': 'Gentle',
  'difficulty.balanced': 'Balanced',
  'difficulty.challenging': 'Challenging',
  'prefs.notifications': 'Reminders',
  'prefs.reminderTime': 'Reminder time',
  'prefs.saved': 'Saved',
  'prefs.saveError': "Couldn't save. Check your connection and try again.",
  'prefs.saveError.offline': "Not saved: you're offline. Your previous choice is kept.",
  'prefs.saveError.timeout': 'Not saved: the server took too long to answer. Your previous choice is kept.',
  'prefs.saveError.outdated': "Not saved: the Vocabist server doesn't support this setting yet. Your previous choice is kept.",
  'prefs.saveError.invalid': 'Not saved: the server did not accept this value ({detail}).',
  'prefs.saveError.signedOut': 'Not saved: please sign in again.',
  'prefs.saveError.server': 'Not saved: the server had a problem. Your previous choice is kept.',
  'prefs.retry': 'Try again',
  'prefs.saving': 'Saving…',
  'prefs.comingLater': 'Coming in a later update',
  'prefs.notifyUnavailable': "Reminders aren't available yet, so these are off and can't be turned on. Vocabist won't ask for notification permission until reminders exist.",
  'prefs.notifyRoadmap': 'On-device daily, review and streak reminders will turn on after the next Android build includes the local notification module and POST_NOTIFICATIONS permission.',
  'prefs.notifyTime': 'Reminder time',
  'prefs.notifyTimeHint': 'Review reminders follow 30 minutes later. Streak check-ins fire at 8:00 PM or later ({zone}).',
  'prefs.notifyActive': '{count} on-device reminders scheduled ({zone}).',
  'prefs.notifyOff': "No reminders scheduled. We'll ask notification permission only when you turn one on.",
  'prefs.notifyDenied': 'Notifications are blocked on this device. Enable them in Android Settings to receive reminders.',
  'prefs.notifyOpenSettings': 'Open Settings',
  'prefs.notifyWebNote': 'On-device reminders are available in the Vocabist Android and iOS apps.',
  'prefs.notifyTapHint': 'Tapping a reminder opens the matching screen directly.',
  'prefs.translationNote': 'Also used for “Show in your language” on word pages.',
  'prefs.accentNote': 'Pronunciation audio is chosen separately on this device (Profile → Learning preferences → Pronunciation audio).',
  'prefs.savedNotActive': "Saved for a later update. It doesn't change anything yet.",
  'prefs.dateFormatNote': 'Used for numeric dates, such as when your time zone was last updated.',

  'setup.title': 'Confirm your region',
  'setup.body': 'Check your country, English variant and time zone. Your progress stays exactly as it is.',
  'setup.cta': 'Review',
  'setup.dismiss': 'Not now',
  'setup.confirm': 'Looks right',
} satisfies Record<string, string | PluralForms>;

export type MessageKey = keyof typeof en;
export type Messages = { [K in MessageKey]: string | PluralForms };
export default en as Messages;
