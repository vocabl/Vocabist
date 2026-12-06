import type { Messages } from './en';

// Portuguese: onboarding and common labels only (other strings fall back to English).
// Machine-authored; needs native review.
const pt: Partial<Messages> = {
  'common.continue': 'Continuar', 'common.back': 'Voltar', 'common.skip': 'Pular', 'common.save': 'Salvar',
  'common.done': 'Concluído', 'common.cancel': 'Cancelar', 'common.change': 'Alterar', 'common.notSet': 'Não definido',
  'common.search': 'Pesquisar', 'common.noMatches': 'Nenhum resultado', 'common.stepOf': 'Etapa {current} de {total}',
  'welcome.title': 'Construa um vocabulário melhor.',
  'welcome.subtitle': 'Descubra palavras. Entenda o significado. Use-as com confiança.',
  'welcome.getStarted': 'Começar', 'welcome.haveAccount': 'Já tenho uma conta',
  'country.title': 'Onde você está?', 'country.subtitle': 'Isso nos ajuda a escolher exemplos relevantes. Não muda o seu idioma nem o inglês que você aprende.',
  'country.search': 'Pesquisar país ou código', 'country.popular': 'Populares', 'country.all': 'Todos os países e regiões',
  'language.title': 'Em que idioma você prefere aprender?', 'language.interface': 'Idioma do app',
  'language.interfaceHint': 'Menus, instruções e mensagens.', 'language.explanation': 'Explicar significados em',
  'language.explanationHint': 'As palavras continuam em inglês. Os significados podem ser explicados neste idioma.',
  'language.partial': 'Tradução parcial',
  'english.title': 'Qual inglês você quer aprender?', 'english.subtitle': 'Você pode mudar a qualquer momento. Não depende de onde você mora.',
  'english.international': 'Inglês internacional', 'english.internationalDesc': 'Palavras compreendidas em todo lugar, com diferenças regionais explicadas.',
  'english.american': 'Inglês americano', 'english.americanDesc': 'Ortografia, vocabulário e pronúncia dos EUA.',
  'english.british': 'Inglês britânico', 'english.britishDesc': 'Ortografia, vocabulário e pronúncia do Reino Unido.',
  'english.australian': 'Inglês australiano', 'english.australianDesc': 'Ortografia e uso australianos.',
  'english.canadian': 'Inglês canadense', 'english.canadianDesc': 'Ortografia e uso canadenses.',
  'goals.title': 'O que você quer alcançar?', 'goals.subtitle': 'Escolha todas as opções que se aplicam.',
  'goal.everyday': 'Melhorar o inglês do dia a dia', 'goal.speaking': 'Falar com mais confiança', 'goal.professional': 'Comunicar-me melhor no trabalho',
  'goal.study_abroad': 'Preparar-me para estudar no exterior', 'goal.academic': 'Ampliar o vocabulário acadêmico',
  'goal.reading': 'Ler inglês avançado com facilidade', 'goal.writing': 'Escrever com mais clareza',
  'goal.proficiency_test': 'Preparar-me para um exame de inglês', 'goal.career': 'Crescer na carreira',
  'daily.title': 'Quanto tempo por dia?', 'daily.subtitle': 'Prática curta e regular funciona melhor.',
  'daily.minutes': { one: '{count} minuto', other: '{count} minutos' }, 'daily.recommended': 'Recomendado',
  'notify.title': 'Mantenha o ritmo', 'notify.subtitle': 'Um lembrete curto na hora certa facilita muito criar um hábito diário.',
  'notify.daily': 'Lembrete diário', 'notify.review': 'Lembretes de revisão', 'notify.streak': 'Lembrete de sequência',
  'notify.note': 'Os lembretes chegam numa próxima atualização. Pediremos sua permissão antes de enviar qualquer um.',
  'summary.title': 'Sua jornada de aprendizado começa aqui.', 'summary.country': 'Local', 'summary.language': 'Idioma do app',
  'summary.english': 'Inglês', 'summary.goal': 'Objetivo', 'summary.daily': 'Por dia', 'summary.start': 'Começar a aprender',
  'summary.account': 'Crie uma conta gratuita para salvar suas escolhas e seu progresso.',
};
export default pt;
