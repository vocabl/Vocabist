import type { Messages } from './en';

// Hindi: onboarding and common labels only (other strings fall back to English).
// Machine-authored; needs native review.
const hi: Partial<Messages> = {
  'common.continue': 'आगे बढ़ें', 'common.back': 'वापस', 'common.skip': 'छोड़ें', 'common.save': 'सहेजें',
  'common.done': 'हो गया', 'common.cancel': 'रद्द करें', 'common.change': 'बदलें', 'common.notSet': 'तय नहीं',
  'common.search': 'खोजें', 'common.noMatches': 'कोई परिणाम नहीं', 'common.stepOf': 'चरण {current} / {total}',
  'welcome.title': 'बेहतर शब्दावली बनाएँ।',
  'welcome.subtitle': 'शब्द खोजें। अर्थ समझें। आत्मविश्वास से इस्तेमाल करें।',
  'welcome.getStarted': 'शुरू करें', 'welcome.haveAccount': 'मेरा खाता पहले से है',
  'country.title': 'आप कहाँ रहते हैं?', 'country.subtitle': 'इससे हम उपयुक्त उदाहरण चुन पाते हैं। इससे आपकी भाषा या आप जो अंग्रेज़ी सीखते हैं, वह नहीं बदलती।',
  'country.search': 'देश या कोड खोजें', 'country.popular': 'लोकप्रिय', 'country.all': 'सभी देश और क्षेत्र',
  'language.title': 'आप किस भाषा में सीखना पसंद करेंगे?', 'language.interface': 'ऐप की भाषा',
  'language.interfaceHint': 'मेन्यू, निर्देश और संदेश।', 'language.explanation': 'अर्थ इस भाषा में समझाएँ',
  'language.explanationHint': 'शब्द अंग्रेज़ी में ही रहते हैं। उनके अर्थ इस भाषा में समझाए जा सकते हैं।',
  'language.partial': 'आंशिक अनुवाद',
  'english.title': 'आप कौन-सी अंग्रेज़ी सीखना चाहेंगे?', 'english.subtitle': 'आप इसे कभी भी बदल सकते हैं। यह आपके रहने की जगह पर निर्भर नहीं है।',
  'english.international': 'अंतरराष्ट्रीय अंग्रेज़ी', 'english.internationalDesc': 'हर जगह समझे जाने वाले शब्द, क्षेत्रीय अंतरों की व्याख्या के साथ।',
  'english.american': 'अमेरिकी अंग्रेज़ी', 'english.americanDesc': 'अमेरिका की वर्तनी, शब्दावली और उच्चारण।',
  'english.british': 'ब्रिटिश अंग्रेज़ी', 'english.britishDesc': 'ब्रिटेन की वर्तनी, शब्दावली और उच्चारण।',
  'english.australian': 'ऑस्ट्रेलियाई अंग्रेज़ी', 'english.australianDesc': 'ऑस्ट्रेलियाई वर्तनी और प्रयोग।',
  'english.canadian': 'कनाडाई अंग्रेज़ी', 'english.canadianDesc': 'कनाडाई वर्तनी और प्रयोग।',
  'goals.title': 'आप क्या हासिल करना चाहते हैं?', 'goals.subtitle': 'जो भी लागू हो, चुनें।',
  'goal.everyday': 'रोज़मर्रा की अंग्रेज़ी सुधारना', 'goal.speaking': 'ज़्यादा आत्मविश्वास से बोलना', 'goal.professional': 'काम पर बेहतर संवाद',
  'goal.study_abroad': 'विदेश में पढ़ाई की तैयारी', 'goal.academic': 'शैक्षणिक शब्दावली बढ़ाना',
  'goal.reading': 'कठिन अंग्रेज़ी आसानी से पढ़ना', 'goal.writing': 'ज़्यादा स्पष्ट लिखना',
  'goal.proficiency_test': 'अंग्रेज़ी परीक्षा की तैयारी', 'goal.career': 'करियर में आगे बढ़ना',
  'daily.title': 'रोज़ कितना समय?', 'daily.subtitle': 'थोड़ा और नियमित अभ्यास सबसे अच्छा काम करता है।',
  'daily.minutes': { one: '{count} मिनट', other: '{count} मिनट' }, 'daily.recommended': 'सुझाया गया',
  'notify.title': 'नियमित बने रहें', 'notify.subtitle': 'सही समय पर एक छोटा रिमाइंडर रोज़ की आदत बनाना बहुत आसान कर देता है।',
  'notify.daily': 'रोज़ का रिमाइंडर', 'notify.review': 'दोहराने के रिमाइंडर', 'notify.streak': 'लगातार दिनों का रिमाइंडर',
  'notify.note': 'रिमाइंडर आने वाले अपडेट में मिलेंगे। कोई भी भेजने से पहले हम आपकी अनुमति लेंगे।',
  'summary.title': 'आपकी सीखने की यात्रा यहीं से शुरू होती है।', 'summary.country': 'स्थान', 'summary.language': 'ऐप की भाषा',
  'summary.english': 'अंग्रेज़ी', 'summary.goal': 'लक्ष्य', 'summary.daily': 'रोज़', 'summary.start': 'सीखना शुरू करें',
  'summary.account': 'अपनी पसंद और प्रगति सहेजने के लिए मुफ़्त खाता बनाएँ।',
};
export default hi;
