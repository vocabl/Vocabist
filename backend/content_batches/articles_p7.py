"""Phase 7 reading articles (AI-assisted drafts, status REVIEW). Imported by an admin with
POST /api/admin/articles/import-batch; learners see them only after an editor publishes each one."""


def _rotate(items):
    for a in items:
        seed = sum(ord(c) for c in a["id"])
        for i, q in enumerate(a["questions"]):
            n = len(q["options"])
            k = (seed + 5 * i) % n
            q["options"] = q["options"][k:] + q["options"][:k]
            q["answer"] = (q["answer"] - k) % n
    return items


ARTICLES_P7 = _rotate([
    {
        "id": "a-new-phone", "title": "A New Phone", "level": "A1", "topic": "everyday", "minutes": 1,
        "excerpt": "Leo buys a new phone and learns how to use it.",
        "body": ("Leo has a new phone. His old phone was very slow, and the battery was bad. "
                 "On Saturday morning he goes to a shop near the station. The phone is not cheap, "
                 "but it is not too expensive. At home, Leo turns on the phone. He downloads three apps: "
                 "a map, a music app and an app for learning English. Then he chooses a new password. "
                 "In the evening he calls his sister. She is happy to hear him. \"Your phone is great,\" she says. "
                 "\"I can hear you very well!\" Leo is tired, but he is happy too. He goes to bed early."),
        "questions": [
            {"question": "Why does Leo buy a new phone?", "options": ["His old phone was slow", "He lost his phone", "It was a gift"],
             "answer": 0, "explanation": "\"His old phone was very slow, and the battery was bad.\""},
            {"question": "How many apps does Leo download?", "options": ["Three", "Two", "Five"], "answer": 0,
             "explanation": "\"He downloads three apps.\""},
            {"question": "Who does Leo call in the evening?", "options": ["His sister", "His teacher", "The shop"], "answer": 0,
             "explanation": "\"In the evening he calls his sister.\""},
        ],
        "key_expressions": ["turns on the phone", "goes to bed early"],
        "vocabulary": [{"headword": "download", "note": "copy a file or app from the internet to your phone"},
                       {"headword": "password", "note": "a secret word that keeps your phone or account safe"}],
    },
    {
        "id": "getting-around-a-new-city", "title": "Getting Around a New City", "level": "A2", "topic": "everyday",
        "minutes": 2, "excerpt": "Simple tips for travelling around a city you don't know.",
        "body": ("Arriving in a new city can be exciting, but it can also be confusing. Here are some simple tips. "
                 "First, find out how the public transport works before you arrive. Many cities have an app where you "
                 "can buy a ticket and see when the next bus or train leaves. Second, try to avoid travelling at rush hour, "
                 "when buses and trains are very crowded. Third, download a map so you can use it without the internet. "
                 "If you get lost, don't worry. Most people are happy to help if you ask politely. Say \"Excuse me\" and "
                 "show them the address on your phone. Finally, walk when you can. Walking is free, it's healthy, and you "
                 "often discover interesting places that are not in the guidebook."),
        "questions": [
            {"question": "Why should you avoid rush hour?", "options": ["Buses and trains are very crowded", "Tickets are cheaper",
                                                                        "The shops are closed"],
             "answer": 0, "explanation": "\"...rush hour, when buses and trains are very crowded.\""},
            {"question": "What should you do if you get lost?", "options": ["Ask someone politely", "Go back to the hotel", "Call the police"],
             "answer": 0, "explanation": "\"Most people are happy to help if you ask politely.\""},
            {"question": "What is one good thing about walking, according to the text?",
             "options": ["You discover interesting places", "It is faster than the train", "You can buy tickets on the way"],
             "answer": 0, "explanation": "\"you often discover interesting places that are not in the guidebook.\""},
        ],
        "key_expressions": ["find out", "rush hour", "get lost"],
        "vocabulary": [{"headword": "crowded", "note": "full of people"},
                       {"headword": "discover", "note": "find something for the first time"}],
    },
    {
        "id": "working-well-in-a-team", "title": "Working Well in a Team", "level": "B1", "topic": "business",
        "minutes": 2, "excerpt": "What makes some teams work better than others?",
        "body": ("Most jobs involve working with other people, and good teamwork is a skill that employers value highly. "
                 "But what makes a team work well? Research and experience suggest a few simple habits. "
                 "First, good teams communicate clearly. People share updates regularly, so nobody is surprised by a "
                 "missed deadline. Second, members feel safe to ask questions and admit mistakes. When people are afraid "
                 "of looking foolish, small problems become big ones. Third, everyone knows who is responsible for what. "
                 "This avoids two people doing the same task while another task is forgotten. Finally, good teams give "
                 "feedback in a positive way. Instead of saying \"This is wrong,\" a helpful colleague says \"This part works "
                 "well; could we make this section clearer?\" None of these habits is difficult, but they all take practice."),
        "questions": [
            {"question": "Why do good teams share updates regularly?",
             "options": ["So nobody is surprised by a missed deadline", "Because managers require it", "To avoid meetings"],
             "answer": 0, "explanation": "\"People share updates regularly, so nobody is surprised by a missed deadline.\""},
            {"question": "What happens when people are afraid of looking foolish?",
             "options": ["Small problems become big ones", "They work faster", "They give more feedback"],
             "answer": 0, "explanation": "\"When people are afraid of looking foolish, small problems become big ones.\""},
            {"question": "Which sentence is an example of positive feedback in the text?",
             "options": ["This part works well; could we make this section clearer?", "This is wrong.", "Do it again."],
             "answer": 0, "explanation": "The helpful colleague starts with what works and suggests one change."},
        ],
        "key_expressions": ["missed deadline", "admit mistakes", "give feedback"],
        "vocabulary": [{"headword": "involve", "note": "include as a necessary part"},
                       {"headword": "responsible", "note": "having the job of dealing with something"},
                       {"headword": "feedback", "note": "comments about how well someone has done something"}],
    },
    {
        "id": "how-false-news-spreads", "title": "How False News Spreads", "level": "B2", "topic": "society",
        "minutes": 3, "excerpt": "Why misleading stories travel fast online, and how to check them.",
        "body": ("False or misleading news is not new, but social media allows it to spread faster and further than ever. "
                 "Several studies have found that surprising or emotional stories are shared more often than calm, "
                 "accurate ones. A headline that makes people angry or afraid encourages them to react quickly, often "
                 "before they have read the article. This creates a problem: by the time a story has been checked and "
                 "corrected, it may already have reached millions of people. There is no simple solution, but individual "
                 "readers can make a difference. Before sharing something, ask who published it and whether other "
                 "reliable sources are reporting the same thing. Be especially careful with images, which are easy to take "
                 "out of context. Finally, notice your own reaction. If a story makes you very angry, that is a good reason "
                 "to slow down and check it, not a reason to share it immediately. Taking a few seconds to think is one of "
                 "the most effective ways to stop misleading information from becoming widespread."),
        "questions": [
            {"question": "According to the text, which stories are shared more often?",
             "options": ["Surprising or emotional ones", "Calm and accurate ones", "Long and detailed ones"],
             "answer": 0, "explanation": "\"surprising or emotional stories are shared more often than calm, accurate ones.\""},
            {"question": "Why is a correction often not enough?",
             "options": ["The story may already have reached millions of people", "Corrections are never published",
                         "Readers prefer images"],
             "answer": 0, "explanation": "\"by the time a story has been checked and corrected, it may already have reached millions\""},
            {"question": "What does the writer suggest when a story makes you very angry?",
             "options": ["Slow down and check it", "Share it quickly", "Ignore all news"],
             "answer": 0, "explanation": "\"that is a good reason to slow down and check it\""},
        ],
        "key_expressions": ["out of context", "make a difference", "slow down"],
        "vocabulary": [{"headword": "misleading", "note": "giving a wrong idea"},
                       {"headword": "reliable", "note": "able to be trusted"},
                       {"headword": "widespread", "note": "happening in many places or among many people"}],
    },
    {
        "id": "the-real-cost-of-free-apps", "title": "The Real Cost of Free Apps", "level": "C1", "topic": "business",
        "minutes": 3, "excerpt": "If an app costs nothing, how does the company make money?",
        "body": ("Many of the apps we use every day cost nothing to download, yet the companies behind them are often "
                 "highly profitable. How is this viable? The most common answer is advertising. Free apps attract a large "
                 "number of users, and advertisers pay to reach them. The more a company knows about its users' interests, "
                 "the more valuable its advertising becomes, which is why data collection is inherent in this business "
                 "model. A second approach is the \"freemium\" model, in which basic features are free but advanced ones "
                 "require payment. Here, the free version acts as a long trial, and only a small share of users needs to "
                 "pay for the business to work. Neither model is necessarily harmful, but the costs are often implicit "
                 "rather than explicit: users pay with their attention or their personal information instead of money. "
                 "Reading an app's privacy settings and permissions, rather than accepting them without thought, is a "
                 "simple way to understand the real price of a free service."),
        "questions": [
            {"question": "Why does data collection matter in the advertising model?",
             "options": ["It makes the advertising more valuable", "It is required by law", "It makes the app faster"],
             "answer": 0, "explanation": "\"The more a company knows about its users' interests, the more valuable its advertising becomes\""},
            {"question": "In the freemium model, who needs to pay?",
             "options": ["Only a small share of users", "Every user", "Only advertisers"],
             "answer": 0, "explanation": "\"only a small share of users needs to pay for the business to work\""},
            {"question": "What does the writer mean by costs that are \"implicit rather than explicit\"?",
             "options": ["Users pay with attention or data, not money", "The price is printed on the app", "The costs are illegal"],
             "answer": 0, "explanation": "\"users pay with their attention or their personal information instead of money\""},
        ],
        "key_expressions": ["business model", "privacy settings"],
        "vocabulary": [{"headword": "viable", "note": "able to work successfully"},
                       {"headword": "inherent", "note": "existing as a natural part of something"},
                       {"headword": "implicit", "note": "suggested but not stated directly"},
                       {"headword": "explicit", "note": "stated clearly and directly"}],
    },
    {
        "id": "the-myth-of-multitasking", "title": "The Myth of Multitasking", "level": "C2", "topic": "academic",
        "minutes": 3, "excerpt": "Why doing several things at once rarely works as well as we think.",
        "body": ("It is tempting to believe that answering messages during a meeting, or listening to a lecture while "
                 "checking the news, is an efficient use of time. The research, however, is far less sanguine. Psychologists "
                 "have repeatedly found that what we call multitasking is usually rapid switching between tasks, and that "
                 "each switch carries a small cost in attention and accuracy. The cost is easy to overlook, because the "
                 "feeling of being busy is persuasive in itself. A salient finding is that people who multitask heavily "
                 "are often no better at it than those who rarely do; if anything, they find it harder to ignore "
                 "distractions. This does not mean that all combined activity is harmful: walking while talking, or "
                 "listening to music during routine work, places few demands on the same mental resources. The pernicious "
                 "cases are those in which two tasks compete for the same kind of attention, such as reading and writing "
                 "messages at once. The practical lesson is tacit in most productivity advice: protect periods of focused "
                 "work, and treat interruptions as a cost rather than a sign of efficiency."),
        "questions": [
            {"question": "According to the research described, what is multitasking usually?",
             "options": ["Rapid switching between tasks", "Doing two things with equal attention", "A skill that improves with practice"],
             "answer": 0, "explanation": "\"what we call multitasking is usually rapid switching between tasks\""},
            {"question": "Why is the cost of switching easy to overlook?",
             "options": ["Feeling busy is persuasive in itself", "It never affects accuracy", "Researchers disagree"],
             "answer": 0, "explanation": "\"the feeling of being busy is persuasive in itself\""},
            {"question": "Which combination does the writer consider less harmful?",
             "options": ["Walking while talking", "Reading and writing messages at once", "Checking news during a lecture"],
             "answer": 0, "explanation": "\"walking while talking ... places few demands on the same mental resources\""},
        ],
        "key_expressions": ["focused work", "mental resources"],
        "vocabulary": [{"headword": "sanguine", "note": "hopeful and positive"},
                       {"headword": "salient", "note": "most important or noticeable"},
                       {"headword": "pernicious", "note": "harmful, often in a way that is not easily noticed"},
                       {"headword": "tacit", "note": "understood without being said directly"}],
    },
])
for _a in ARTICLES_P7:
    _a.update({"status": "REVIEW", "provenance": "AI_GENERATED"})
