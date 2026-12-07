"""Contextual-English scenarios, drafted for Vocabist by an AI assistant (Kiro Agent,
commit 5f055bb). Stored with provenance AI_GENERATED: Phase 5/6 labelled them "curated,
not AI-generated"; Phase 7.1 corrected that. Each needs a person's review before publishing.

They are imported into the ``scenarios`` table as REVIEW by an admin
(POST /api/admin/scenarios/import-curated) and reach learners only after an editor
publishes each one. International settings, no country-specific assumptions; regional
differences are labelled in ``regional_notes``.
"""

PROVENANCE = "AI_GENERATED"

SCENARIOS = [
    {
        "id": "returning-an-item",
        "title": "Returning an item to a shop",
        "category": "shopping", "level": "A2",
        "objective": "Explain a problem with something you bought and ask politely for a refund or exchange.",
        "context": "You bought a jacket last week. At home you noticed that the zip is broken. "
                   "You go back to the shop with the jacket and your receipt.",
        "dialogue": [
            {"speaker": "Assistant", "text": "Hi, how can I help you?"},
            {"speaker": "You", "text": "Hi. I bought this jacket last week, but the zip is broken."},
            {"speaker": "Assistant", "text": "Oh, I'm sorry about that. Do you have the receipt?"},
            {"speaker": "You", "text": "Yes, here it is. Could I get a refund, please?"},
            {"speaker": "Assistant", "text": "Of course. Or would you like to exchange it for a new one?"},
            {"speaker": "You", "text": "An exchange is fine, if you have my size."},
        ],
        "questions": [
            {"type": "natural_expression", "prompt": "You want your money back. What do you say?",
             "options": ["Could I get a refund, please?", "Give me my money again.", "I want the money return."],
             "answer": 0, "explanation": "“Could I get a refund, please?” is polite and natural. A refund is money paid back."},
            {"type": "complete_conversation",
             "prompt": "Assistant: “Do you have the receipt?” You: “Yes, ____.”",
             "options": ["here it is", "here is it", "it is here for you now"],
             "answer": 0, "explanation": "When you give something to someone, English says “Here it is.”"},
            {"type": "meaning_in_context", "prompt": "“Would you like to exchange it?” What does the assistant offer?",
             "options": ["To give you a new jacket instead", "To repair the zip later", "To give you a discount"],
             "answer": 0, "explanation": "To exchange something is to give it back and get another one."},
            {"type": "replace_word", "prompt": "“The zip is broke.” Which word should replace “broke”?",
             "options": ["broken", "breaking", "break"],
             "answer": 0, "explanation": "After “is”, use the adjective “broken”. “Broke” is the past tense (or means “without money”)."},
        ],
        "vocabulary": [
            {"headword": "receipt", "note": "the paper that shows what you paid"},
            {"headword": "refund", "note": "money that a shop pays back to you"},
            {"headword": "exchange", "note": "to give something back and get a different one"},
        ],
        "key_expressions": ["could i get a refund, please?", "here it is"],
        "regional_notes": [{"variant": "american", "note": "In American English a zip is usually called a “zipper”."}],
        "writing_task": {"prompt": "Write one polite sentence to explain a different problem with something you bought."},
    },
    {
        "id": "a-delayed-train",
        "title": "A delayed train",
        "category": "travel", "level": "B1",
        "objective": "Understand a delay announcement and ask staff about your options.",
        "context": "You are at a station. Your train to the airport is delayed, and you have a flight in three hours. "
                   "You speak to a member of staff at the information desk.",
        "dialogue": [
            {"speaker": "You", "text": "Excuse me, the 10:15 to the airport is delayed. Do you know how long it will be?"},
            {"speaker": "Staff", "text": "About forty minutes, I'm afraid. There's a problem with the signals."},
            {"speaker": "You", "text": "I have a flight to catch. Is there another way to get there?"},
            {"speaker": "Staff", "text": "You could take the bus from outside. Your ticket is valid on it today."},
            {"speaker": "You", "text": "Great, thanks. How often does it run?"},
            {"speaker": "Staff", "text": "Every twenty minutes. The next one leaves at ten thirty."},
        ],
        "questions": [
            {"type": "collocation", "prompt": "“I have a flight to ____.” Which verb is natural?",
             "options": ["catch", "take up", "reach"],
             "answer": 0, "explanation": "We “catch” a flight, train or bus that leaves at a set time."},
            {"type": "meaning_in_context", "prompt": "“Your ticket is valid on it today.” What does “valid” mean here?",
             "options": ["You can use it", "It is cheaper", "It must be printed"],
             "answer": 0, "explanation": "A valid ticket is one that is accepted, so you can travel on the bus with it."},
            {"type": "natural_expression", "prompt": "You want to know how frequent the bus is. What do you ask?",
             "options": ["How often does it run?", "How much times it goes?", "When it is going each?"],
             "answer": 0, "explanation": "“How often does it run?” asks about frequency. Buses and trains “run”."},
            {"type": "complete_conversation",
             "prompt": "Staff: “About forty minutes, ____.” (bad news, said politely)",
             "options": ["I'm afraid", "I'm scared", "no problem"],
             "answer": 0, "explanation": "“I'm afraid” softens bad news. It does not mean the person is frightened."},
        ],
        "vocabulary": [
            {"headword": "delayed", "note": "later than planned"},
            {"headword": "valid", "note": "accepted; can be used"},
        ],
        "key_expressions": ["i'm afraid", "how often does it run?", "i have a flight to catch"],
        "writing_task": {"prompt": "Write a short message to a friend explaining that your train is delayed and what you will do."},
    },
    {
        "id": "rescheduling-a-meeting",
        "title": "Rescheduling a meeting",
        "category": "meetings", "level": "B1",
        "objective": "Move a meeting politely and agree on a new time.",
        "context": "You have a meeting with a colleague, Lena, on Thursday at 2 pm, but your manager has asked you "
                   "to join a client call at the same time. You call Lena to move the meeting.",
        "dialogue": [
            {"speaker": "You", "text": "Hi Lena, it's about our meeting on Thursday. Something has come up and I can't make it at two."},
            {"speaker": "Lena", "text": "No problem. When would suit you?"},
            {"speaker": "You", "text": "Would Friday morning work for you? Any time before eleven."},
            {"speaker": "Lena", "text": "Friday at ten is fine. Shall I send a new invitation?"},
            {"speaker": "You", "text": "That would be great. Sorry for the short notice."},
        ],
        "questions": [
            {"type": "natural_expression", "prompt": "You cannot come to the meeting. What is the most natural way to say it?",
             "options": ["I can't make it at two.", "I can't do it present at two.", "I am not able to arrive the meeting."],
             "answer": 0, "explanation": "“I can't make it” is the usual way to say you cannot attend."},
            {"type": "formal_informal", "prompt": "Which question is more formal?",
             "options": ["Would Friday morning work for you?", "Friday morning OK?"],
             "answer": 0, "explanation": "“Would … work for you?” is polite and suits work. “Friday morning OK?” is casual."},
            {"type": "meaning_in_context", "prompt": "“Something has come up.” What does it mean?",
             "options": ["Something unexpected needs your time", "Something has gone up in price", "You remembered something"],
             "answer": 0, "explanation": "“Something has come up” means an unexpected task or problem appeared."},
            {"type": "correct_expression", "prompt": "Which apology fits a late change of plan?",
             "options": ["Sorry for the short notice.", "Sorry for the small notice.", "Sorry for the quick notice."],
             "answer": 0, "explanation": "“At short notice” and “sorry for the short notice” are fixed expressions."},
        ],
        "vocabulary": [
            {"headword": "suit", "note": "be convenient for someone (“When would suit you?”)"},
            {"headword": "invitation", "note": "here, a calendar invitation to the meeting"},
        ],
        "key_expressions": ["something has come up", "would friday morning work for you?", "sorry for the short notice"],
        "writing_task": {"prompt": "Write a short email moving a meeting to another day."},
    },
    {
        "id": "asking-for-an-extension",
        "title": "Asking for more time on an assignment",
        "category": "education", "level": "B1",
        "objective": "Ask a teacher for an extension, give a reason and suggest a new deadline.",
        "context": "Your essay is due on Monday. You were ill for four days and could not finish it. "
                   "You speak to your teacher after class.",
        "dialogue": [
            {"speaker": "You", "text": "Excuse me, do you have a minute? It's about the essay that's due on Monday."},
            {"speaker": "Teacher", "text": "Sure. What's the problem?"},
            {"speaker": "You", "text": "I was ill last week, so I'm behind. Would it be possible to have an extension?"},
            {"speaker": "Teacher", "text": "How much more time do you need?"},
            {"speaker": "You", "text": "Could I hand it in on Thursday instead?"},
            {"speaker": "Teacher", "text": "Thursday is fine. Please send me a short email so I have it in writing."},
        ],
        "questions": [
            {"type": "natural_expression", "prompt": "How do you start the conversation politely?",
             "options": ["Excuse me, do you have a minute?", "Hey, listen to me now.", "I need to speak you."],
             "answer": 0, "explanation": "“Do you have a minute?” asks politely for a short conversation."},
            {"type": "collocation", "prompt": "“Could I ____ it in on Thursday?”",
             "options": ["hand", "give", "put"],
             "answer": 0, "explanation": "You “hand in” homework or an essay: you give it to the teacher."},
            {"type": "meaning_in_context", "prompt": "“I'm behind.” What does the student mean?",
             "options": ["The work is not as far along as planned", "They are sitting at the back", "They arrived late to class"],
             "answer": 0, "explanation": "Being behind with work means you have done less than you should have by now."},
            {"type": "replace_word", "prompt": "“The essay is due to Monday.” Which word should replace “to”?",
             "options": ["on", "at", "for"],
             "answer": 0, "explanation": "Use “on” with days: due on Monday."},
            {"type": "formal_informal", "prompt": "Which request is more polite for a teacher?",
             "options": ["Would it be possible to have an extension?", "Give me more time, OK?"],
             "answer": 0, "explanation": "“Would it be possible to …?” is a polite way to ask for something."},
        ],
        "vocabulary": [
            {"headword": "extension", "note": "extra time after a deadline"},
            {"headword": "due", "note": "expected or required on a certain day"},
        ],
        "key_expressions": ["do you have a minute?", "would it be possible to have an extension?", "hand it in"],
        "writing_task": {"prompt": "Write the short email the teacher asked for, confirming the new deadline."},
    },
    {
        "id": "following-up-by-email",
        "title": "Following up on an email",
        "category": "correspondence", "level": "B2",
        "objective": "Write a polite, concise follow-up when someone has not replied.",
        "context": "Ten days ago you sent a supplier a request for a price quote. You have not had a reply, "
                   "and you need the information by Friday. You read two possible openings for your follow-up email.",
        "dialogue": [
            {"speaker": "Draft A", "text": "Why haven't you answered my email? I need the prices now."},
            {"speaker": "Draft B", "text": "I'm just following up on my email of 3 March about a price quote. "
                                          "Could you let me know by Friday whether you can send it? A concise reply is fine."},
            {"speaker": "Colleague", "text": "Draft B is better. It's friendly, it gives a clear deadline and it's easy to answer."},
        ],
        "questions": [
            {"type": "correct_expression", "prompt": "Draft A sounds rude. Which opening is appropriate?",
             "options": ["I'm just following up on my email of 3 March.", "Why haven't you answered my email?",
                         "You forgot my email, I think."],
             "answer": 0, "explanation": "“I'm just following up on …” reminds someone without blaming them."},
            {"type": "meaning_in_context", "prompt": "“A concise reply is fine.” What does the writer want?",
             "options": ["A short, clear answer", "A detailed report", "A phone call"],
             "answer": 0, "explanation": "Concise means short and clear, with no unnecessary words."},
            {"type": "collocation", "prompt": "Which phrase is natural in a business email?",
             "options": ["send a quote", "make a quote", "do a quote"],
             "answer": 0, "explanation": "You “send” or “provide” a quote; “make/do a quote” are not used."},
            {"type": "formal_informal", "prompt": "Which closing suits this email?",
             "options": ["Many thanks in advance.", "Cheers, mate!"],
             "answer": 0, "explanation": "“Many thanks in advance” is polite and professional; “Cheers, mate!” is very informal."},
        ],
        "vocabulary": [
            {"headword": "concise", "note": "short and clear"},
            {"headword": "following up", "note": "contacting someone again about something you asked before"},
            {"headword": "quote", "note": "a written price for a job or product"},
        ],
        "key_expressions": ["i'm just following up on my email", "could you let me know by friday"],
        "regional_notes": [{"variant": "british", "note": "“Cheers” is a common informal British way to say thanks."}],
        "writing_task": {"prompt": "Write the first two sentences of a polite follow-up email to someone who has not replied.",
                         "headword": "concise"},
    },
    {
        "id": "giving-feedback-to-a-colleague",
        "title": "Giving honest feedback to a colleague",
        "category": "workplace", "level": "B2",
        "objective": "Give candid but kind feedback and suggest one clear improvement.",
        "context": "A colleague, Omar, asks for your opinion on his slides before an important presentation. "
                   "The content is good, but the slides contain too much text.",
        "dialogue": [
            {"speaker": "Omar", "text": "Can you be candid with me? What do you think of the slides?"},
            {"speaker": "You", "text": "The content is really strong, and the structure is clear."},
            {"speaker": "You", "text": "One thing I'd change: some slides have a lot of text. You could keep just the key points."},
            {"speaker": "Omar", "text": "That's fair. I'll cut it down and say the details instead."},
            {"speaker": "You", "text": "Good idea. Let me know if you want me to look at them again."},
        ],
        "questions": [
            {"type": "meaning_in_context", "prompt": "“Can you be candid with me?” What does Omar want?",
             "options": ["Your honest opinion", "A quick answer", "Your help with the slides"],
             "answer": 0, "explanation": "Candid means honest and direct, even when the truth is not easy to hear."},
            {"type": "natural_expression", "prompt": "Which sentence introduces a suggestion in a kind way?",
             "options": ["One thing I'd change is …", "Your slides are wrong because …", "You must change …"],
             "answer": 0, "explanation": "“One thing I'd change …” focuses on one improvement and sounds supportive."},
            {"type": "collocation", "prompt": "“I'll ____ it down.” (make the text shorter)",
             "options": ["cut", "break", "drop"],
             "answer": 0, "explanation": "To “cut something down” is to make it shorter or smaller."},
            {"type": "correct_expression", "prompt": "Which reply is too harsh for a colleague asking for help?",
             "options": ["These slides are boring.", "The content is really strong.", "You could keep just the key points."],
             "answer": 0, "explanation": "“These slides are boring” criticises without helping. Good feedback names a change."},
        ],
        "vocabulary": [
            {"headword": "candid", "note": "honest and direct"},
            {"headword": "key points", "note": "the most important ideas"},
        ],
        "key_expressions": ["one thing i'd change", "that's fair", "let me know if"],
        "writing_task": {"prompt": "Write one candid but kind sentence of feedback on a colleague's work.",
                         "headword": "candid"},
    },
    {
        "id": "fixing-a-login-problem",
        "title": "Asking IT support for help",
        "category": "technology", "level": "B1",
        "objective": "Describe a technical problem clearly and follow instructions.",
        "context": "You cannot sign in to your work account. You start a chat with the IT help desk.",
        "dialogue": [
            {"speaker": "You", "text": "Hi, I can't sign in to my account. It says my password is incorrect."},
            {"speaker": "IT", "text": "Thanks for letting me know. Have you changed your password recently?"},
            {"speaker": "You", "text": "No, I haven't. It worked fine yesterday."},
            {"speaker": "IT", "text": "Your account may be locked after too many attempts. I'll unlock it and send you a reset link."},
            {"speaker": "You", "text": "Thanks. Should I choose a new password?"},
            {"speaker": "IT", "text": "Yes, please. Use the link within the next hour, before it expires."},
        ],
        "questions": [
            {"type": "natural_expression", "prompt": "How do you describe the problem clearly?",
             "options": ["I can't sign in to my account.", "My account is not entering.", "The computer refuses me."],
             "answer": 0, "explanation": "“I can't sign in (log in) to my account” names the action that fails."},
            {"type": "meaning_in_context", "prompt": "“Use the link before it expires.” What happens after an hour?",
             "options": ["The link stops working", "The link is sent again", "The password changes automatically"],
             "answer": 0, "explanation": "When something expires, it is no longer valid."},
            {"type": "complete_conversation", "prompt": "IT: “Have you changed your password recently?” You: “No, ____.”",
             "options": ["I haven't", "I didn't changed", "I don't"],
             "answer": 0, "explanation": "A short answer repeats the auxiliary of the question: “Have you …?” – “No, I haven't.”"},
            {"type": "collocation", "prompt": "“I'll send you a ____ link.”",
             "options": ["reset", "repair", "return"],
             "answer": 0, "explanation": "A “reset link” lets you set a new password."},
        ],
        "vocabulary": [
            {"headword": "locked", "note": "blocked, so you cannot use it until it is unlocked"},
            {"headword": "expires", "note": "stops being valid after a certain time"},
        ],
        "key_expressions": ["i can't sign in to my account", "thanks for letting me know"],
        "regional_notes": [{"variant": "international", "note": "“Sign in” and “log in” mean the same; both are used everywhere."}],
        "writing_task": {"prompt": "Write a message to IT support describing a different problem with your computer."},
    },
    {
        "id": "small-talk-at-an-event",
        "title": "Small talk at a networking event",
        "category": "social", "level": "B1",
        "objective": "Start and continue a friendly conversation with someone you have just met.",
        "context": "You are at a conference reception. You do not know anyone. A person next to you is getting a coffee.",
        "dialogue": [
            {"speaker": "You", "text": "Hi, I'm Alex. Is this your first time at the conference?"},
            {"speaker": "Yuki", "text": "Nice to meet you. I'm Yuki. No, I came last year too. How about you?"},
            {"speaker": "You", "text": "It's my first time. What did you think of the morning talks?"},
            {"speaker": "Yuki", "text": "I enjoyed the one on design. The speaker was very eloquent."},
            {"speaker": "You", "text": "Me too. What do you do, by the way?"},
            {"speaker": "Yuki", "text": "I work in product design for a small software company."},
        ],
        "questions": [
            {"type": "natural_expression", "prompt": "Which question keeps the conversation going?",
             "options": ["What did you think of the morning talks?", "Do you like coffee yes or no?", "Why are you here?"],
             "answer": 0, "explanation": "An open question about a shared experience invites a longer answer."},
            {"type": "complete_conversation", "prompt": "Yuki: “I came last year too. ____?”",
             "options": ["How about you", "And you are who", "What about it"],
             "answer": 0, "explanation": "“How about you?” returns the question to the other person."},
            {"type": "meaning_in_context", "prompt": "“The speaker was very eloquent.” What does Yuki mean?",
             "options": ["The speaker expressed ideas clearly and well", "The speaker talked for too long", "The speaker was famous"],
             "answer": 0, "explanation": "An eloquent speaker uses language clearly and persuasively."},
            {"type": "formal_informal", "prompt": "Which question is too personal for a first conversation?",
             "options": ["How much do you earn?", "What do you do?", "Where are you based?"],
             "answer": 0, "explanation": "Asking about salary is usually too personal when you have just met someone."},
        ],
        "vocabulary": [
            {"headword": "eloquent", "note": "able to express ideas clearly and well"},
            {"headword": "by the way", "note": "used to change the topic naturally"},
        ],
        "key_expressions": ["is this your first time", "how about you?", "what do you do, by the way?"],
        "writing_task": {"prompt": "Write two questions you could ask to start a conversation with someone at an event.",
                         "headword": "eloquent"},
    },
    {
        "id": "presenting-results",
        "title": "Presenting results to a team",
        "category": "presentations", "level": "C1",
        "objective": "Present results coherently, signal structure and handle a difficult question.",
        "context": "You present the results of a three-month project to your team. Sales rose, "
                   "but costs rose more than expected. A team member asks a challenging question.",
        "dialogue": [
            {"speaker": "You", "text": "I'll start with the headline results, then look at costs, and finish with next steps."},
            {"speaker": "You", "text": "Overall, sales rose by twelve percent. That said, costs were higher than we had forecast."},
            {"speaker": "Colleague", "text": "Were the extra costs avoidable?"},
            {"speaker": "You", "text": "That's a fair question. Some were. We've identified two areas where we can be more prudent."},
            {"speaker": "You", "text": "To sum up: strong growth, higher costs, and a clear plan to address them."},
        ],
        "questions": [
            {"type": "natural_expression", "prompt": "Which sentence signals the structure of the talk?",
             "options": ["I'll start with the headline results, then look at costs.", "Now I talk results and costs.",
                         "Results, costs, steps: go."],
             "answer": 0, "explanation": "Signposting (“I'll start with …, then …”) helps listeners follow a coherent talk."},
            {"type": "meaning_in_context", "prompt": "“That said, costs were higher than we had forecast.” What does “That said” do?",
             "options": ["It introduces a contrast", "It repeats the last point", "It ends the presentation"],
             "answer": 0, "explanation": "“That said” means “however”: it adds a point that contrasts with the one before."},
            {"type": "complete_conversation", "prompt": "Colleague: “Were the extra costs avoidable?” You: “____ Some were.”",
             "options": ["That's a fair question.", "That's not your business.", "I don't know nothing."],
             "answer": 0, "explanation": "Acknowledging the question first keeps the discussion constructive."},
            {"type": "collocation", "prompt": "“Sales ____ by twelve percent.”",
             "options": ["rose", "raised", "grew up"],
             "answer": 0, "explanation": "“Rise” has no object (sales rose). “Raise” needs one (we raised prices)."},
            {"type": "replace_word", "prompt": "“We can be more prudent.” Which word is closest in meaning here?",
             "options": ["careful", "generous", "quick"],
             "answer": 0, "explanation": "Prudent means careful and sensible, especially with money."},
        ],
        "vocabulary": [
            {"headword": "prudent", "note": "careful and sensible, especially with money"},
            {"headword": "forecast", "note": "predicted in advance"},
            {"headword": "to sum up", "note": "used to introduce a short summary"},
        ],
        "key_expressions": ["that said", "that's a fair question", "to sum up"],
        "writing_task": {"prompt": "Write a sentence that presents one result and then a contrast, using “That said”.",
                         "headword": "prudent"},
    },
]


NEW_SCENARIOS = [
    {
        "id": "meeting-a-new-colleague",
        "title": "Meeting a new colleague",
        "category": "meeting_people", "level": "A2",
        "objective": "Introduce yourself, ask simple questions and end the conversation politely.",
        "context": "It is your first day in a new job. In the kitchen, a colleague you have not met starts a conversation.",
        "dialogue": [
            {"speaker": "Daniel", "text": "Hi, I don't think we've met. I'm Daniel, from the finance team."},
            {"speaker": "You", "text": "Nice to meet you, Daniel. I'm Sara. It's my first day."},
            {"speaker": "Daniel", "text": "Welcome! Which team are you in?"},
            {"speaker": "You", "text": "I'm in marketing. I'm looking forward to meeting everyone."},
            {"speaker": "Daniel", "text": "You'll like it here. Let me know if you need anything."},
            {"speaker": "You", "text": "Thanks, that's very kind. See you later!"},
        ],
        "questions": [
            {"type": "natural_expression", "prompt": "Daniel says his name. What do you say first?",
             "options": ["Nice to meet you.", "Nice to know you.", "I am happy for meeting."],
             "answer": 0, "explanation": "“Nice to meet you” is the usual reply when you meet someone for the first time."},
            {"type": "complete_conversation", "prompt": "Daniel: “Which team are you in?” You: “____ marketing.”",
             "options": ["I'm in", "I'm on the", "I work at"],
             "answer": 0, "explanation": "We say “I'm in marketing” or “I work in marketing” for a department."},
            {"type": "correct_expression", "prompt": "Which sentence is correct?",
             "options": ["I'm looking forward to meeting everyone.", "I'm looking forward to meet everyone."],
             "answer": 0, "explanation": "After “look forward to” use an -ing form: “to meeting”."},
            {"type": "meaning_in_context", "prompt": "“Let me know if you need anything.” What does Daniel offer?",
             "options": ["To help you", "To show you his work", "To tell you a secret"],
             "answer": 0, "explanation": "He is offering help if you need it."},
        ],
        "vocabulary": [{"headword": "welcome", "note": "said to someone who has just arrived"}],
        "key_expressions": ["nice to meet you", "let me know if you need anything"],
        "response_tasks": [{
            "turn": "Daniel: “Is it your first day?”",
            "prompt": "Reply: say yes, say your name and that you are looking forward to working with the team.",
            "target": "look forward to",
            "model_answer": "Yes, it is! I'm Sara, and I'm really looking forward to working with the team."}],
    },
    {
        "id": "a-problem-with-a-delivery",
        "title": "A problem with a delivery",
        "category": "problem_solving", "level": "B1",
        "objective": "Explain a problem clearly, ask for a solution and agree on what happens next.",
        "context": "You ordered a desk lamp online. The website says it was delivered yesterday, but it never arrived. "
                   "You start a chat with customer support.",
        "dialogue": [
            {"speaker": "You", "text": "Hello. My order says it was delivered yesterday, but I haven't received it."},
            {"speaker": "Support", "text": "I'm sorry to hear that. Could you give me your order number?"},
            {"speaker": "You", "text": "It's 48213. I checked with my neighbours, too."},
            {"speaker": "Support", "text": "Thank you. I'll contact the courier and figure out what happened."},
            {"speaker": "You", "text": "Thanks. If you can't find it, could you send a replacement?"},
            {"speaker": "Support", "text": "Of course. I'll get back to you by tomorrow afternoon."},
        ],
        "questions": [
            {"type": "natural_expression", "prompt": "How do you state the problem clearly?",
             "options": ["My order says it was delivered, but I haven't received it.", "My order is lost by you.",
                         "Where is my thing?"],
             "answer": 0, "explanation": "It says what the website shows and what actually happened, politely."},
            {"type": "meaning_in_context", "prompt": "“I'll get back to you by tomorrow afternoon.” What will Support do?",
             "options": ["Contact you again with an answer", "Return the money today", "Visit your home"],
             "answer": 0, "explanation": "To “get back to someone” is to contact them again later with information."},
            {"type": "collocation", "prompt": "“Could you send a ____?” (a new lamp instead of the lost one)",
             "options": ["replacement", "changing", "returning"],
             "answer": 0, "explanation": "A replacement is a new item that takes the place of the missing one."},
            {"type": "formal_informal", "prompt": "Which request suits a support chat best?",
             "options": ["Could you check what happened, please?", "Find my lamp now."],
             "answer": 0, "explanation": "“Could you …, please?” is polite and clear."},
        ],
        "vocabulary": [{"headword": "replacement", "note": "a new thing that takes the place of one that is lost or broken"},
                       {"headword": "courier", "note": "the company or person that delivers parcels"}],
        "key_expressions": ["i'm sorry to hear that", "i'll get back to you"],
        "response_tasks": [{
            "turn": "Support: “How can I help you today?”",
            "prompt": "Explain that your lamp did not arrive and ask them to find out what happened.",
            "target": "figure out",
            "model_answer": "My lamp didn't arrive. Could you figure out what happened to it, please?"}],
    },
    {
        "id": "writing-a-short-review",
        "title": "Writing a short review",
        "category": "reading_writing", "level": "B2",
        "objective": "Write a clear, balanced review: what was good, what could be better, and a recommendation.",
        "context": "You stayed two nights in a small hotel and the booking site asks for a short review. "
                   "You read a draft written by your friend before writing your own.",
        "dialogue": [
            {"speaker": "Draft", "text": "The room was clean and the staff were friendly. Breakfast was good value."},
            {"speaker": "Draft", "text": "However, the walls were thin, so it was noisy at night."},
            {"speaker": "Draft", "text": "Overall, I would recommend it for a short stay, but bring earplugs!"},
            {"speaker": "Friend", "text": "Is it balanced? I didn't want to sound too negative."},
        ],
        "questions": [
            {"type": "natural_expression", "prompt": "Which word introduces the negative point?",
             "options": ["However", "Because", "Finally"],
             "answer": 0, "explanation": "“However” introduces a contrast with what came before."},
            {"type": "meaning_in_context", "prompt": "“Breakfast was good value.” What does it mean?",
             "options": ["It was worth the price", "It was very cheap but bad", "It was free"],
             "answer": 0, "explanation": "Good value means the quality is good for the price you pay."},
            {"type": "replace_word", "prompt": "“The staff were very nice.” Which word is more precise for a review?",
             "options": ["helpful", "good", "big"],
             "answer": 0, "explanation": "“Helpful” tells the reader what the staff actually did."},
            {"type": "formal_informal", "prompt": "Which closing suits a public review?",
             "options": ["Overall, I would recommend it for a short stay.", "Overall it's kinda OK lol."],
             "answer": 0, "explanation": "A review for strangers should be clear and neutral, not chat-style."},
        ],
        "vocabulary": [{"headword": "overall", "note": "considering everything"},
                       {"headword": "good value", "note": "worth the money"}],
        "key_expressions": ["overall, i would recommend it", "however"],
        "response_tasks": [{
            "turn": "Booking site: “Tell other guests about your stay.”",
            "prompt": "Write one sentence about something you found by chance during the stay.",
            "target": "come across",
            "model_answer": "We came across a lovely café just around the corner from the hotel."}],
        "writing_task": {"prompt": "Write a three-sentence review of a place you stayed or visited: one good point, "
                                   "one weaker point and a recommendation."},
    },
]

# Reply tasks for existing scenarios (the learner writes, or says, their own turn).
_REPLIES = {
    "rescheduling-a-meeting": {
        "turn": "Lena: “Is everything OK for Thursday?”",
        "prompt": "Ask to move the meeting to a later day, politely.",
        "target": "put off",
        "model_answer": "Something has come up. Could we put off the meeting until Friday morning?"},
    "small-talk-at-an-event": {
        "turn": "(A quiet group stands near you at the reception.)",
        "prompt": "Start a friendly conversation with the group.",
        "target": "break the ice",
        "model_answer": "Hi, I'm Alex. Nobody was talking, so I thought I'd break the ice. Is this your first conference?"},
    "giving-feedback-to-a-colleague": {
        "turn": "Omar: “Be honest: what's one thing I should change?”",
        "prompt": "Give one candid but kind suggestion about the slides.",
        "target": "candid",
        "model_answer": "To be candid, some slides have too much text, so I'd keep just the key points."},
}

SCENARIOS.extend(NEW_SCENARIOS)
for _s in SCENARIOS:
    if _s["id"] in _REPLIES:
        _s.setdefault("response_tasks", []).append(_REPLIES[_s["id"]])


def _spread_answers(items):
    """The options above are written with the answer first; rotate each question by a
    deterministic offset so the stored order (and the correct position) varies."""
    for s in items:
        seed = sum(ord(c) for c in s["id"])
        for i, q in enumerate(s["questions"]):
            n = len(q["options"])
            k = (seed + 7 * i) % n
            q["options"] = q["options"][k:] + q["options"][:k]
            q["answer"] = (q["answer"] - k) % n
    return items


_spread_answers(SCENARIOS)
