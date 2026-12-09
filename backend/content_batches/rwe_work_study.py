"""Real-world English, part 2: public transport, healthcare, education, workplace, job interviews (25 drafts)."""
from content_batches.library import S

N, CC, RW, CE, FI, CO, MC = ("natural_expression", "complete_conversation", "replace_word", "correct_expression",
                             "formal_informal", "collocation", "meaning_in_context")

RWE_WORK_STUDY = [
    # ---------------------------------------------------------------- public transport
    S("lib-buying-a-bus-ticket", "Buying a bus ticket", "transport", "A1",
      "Buy a ticket and check that the bus goes where you want.",
      "You are at a bus stop in a city you are visiting. You want to go to the museum and ask the driver.",
      """You: Hello. Does this bus go to the museum?
Driver: Yes, it does. It's about six stops.
You: Great. A single ticket, please.
Driver: That's two fifty. You can pay by card.
You: Thank you. Could you tell me when we get there?
Driver: No problem.""",
      [(N, "How do you check the bus route?",
        ["Does this bus go to the museum?", "This bus museum?", "Is this bus going museum to?"],
        "\"Does this bus go to ...?\" is the usual question."),
       (MC, "What is a \"single ticket\"?",
        ["A ticket for one journey in one direction.", "A ticket for one person and a child.", "A ticket for one day."],
        "A single is one way; a return is there and back (US: one-way and round-trip)."),
       (CC, "You want the driver to tell you your stop. What do you ask?",
        ["Could you tell me when we get there?", "Could you say me the stop?", "Tell when stop."],
        "\"Could you tell me when ...?\" is polite."),
       (CO, "Choose the partner: \"It's about six ____.\" (places where passengers get on and off)",
        ["stops", "stations of bus", "halts"],
        "Buses have stops; trains have stations.")],
      [("museum", "a building where you can see art, history or science objects"),
       ("single", "a ticket for a journey in one direction")],
      ["does this bus go to", "a single ticket", "could you tell me"],
      ("You", "Ask a driver if the bus goes to the train station and buy a ticket.",
       "does this bus go to", "Hello, does this bus go to the train station? One ticket, please."),
      regional=[("american", "Americans say \"one-way ticket\" and \"round-trip ticket\".")]),

    S("lib-train-platform-change", "A platform change", "transport", "A2",
      "Understand an announcement and check information with staff.",
      "You are waiting for a train when you hear an announcement about a change. You are not sure you understood it.",
      """Announcement: The ten fifteen service to Leeds will now depart from platform four.
You: Excuse me, did they say platform four for Leeds?
Staff: That's right. It's just over the bridge.
You: Is the train on time?
Staff: It's running about five minutes late.
You: Thanks for your help.""",
      [(N, "How do you check what you heard?",
        ["Did they say platform four for Leeds?", "What they said?", "Repeat the speaker."],
        "Repeat the key information as a question to check it."),
       (MC, "What does \"running about five minutes late\" mean?",
        ["It will arrive about five minutes after the planned time.", "People are running to it.", "It leaves five minutes early."],
        "A train that is \"running late\" is delayed."),
       (CC, "You ask if the train is on time. Which answer is natural?",
        ["It's running about five minutes late.", "It's late of five minutes.", "It makes five minutes delay."],
        "\"Running late\" is the usual expression."),
       (CO, "Choose the partner: \"The train will ____ from platform four.\"",
        ["depart", "exit", "go off"],
        "Announcements use \"depart from platform ...\".")],
      [("platform", "the area next to the tracks where you get on a train"),
       ("announcement", "a public spoken message")],
      ["did they say", "that's right", "running about five minutes late"],
      ("You", "You did not understand an announcement. Ask a staff member which platform your train leaves from.",
       "which platform", "Excuse me, which platform does the train to Bristol leave from?")),

    S("lib-wrong-metro-line", "Taking the wrong metro line", "transport", "B1",
      "Explain that you are lost and understand directions on the metro.",
      "You realise you are on the wrong metro line. You ask another passenger how to get back on track.",
      """You: Sorry, I think I'm on the wrong line. I need to get to Central Park.
Passenger: Ah, this is the green line. Get off at the next stop and change to the red line.
You: Which direction should I take?
Passenger: Towards Riverside. It's three stops from there.
You: Thanks, that's really helpful.""",
      [(N, "How do you explain your problem?",
        ["I think I'm on the wrong line.", "The line is wrong for me.", "I am in a bad metro."],
        "\"I'm on the wrong line/train/bus\" is the usual phrase."),
       (MC, "What does \"change to the red line\" mean?",
        ["Get off and take a red line train.", "Paint the line red.", "Wait for the train to change colour."],
        "To change (US: transfer) means to move from one line to another."),
       (CC, "You need to know which way to go. What do you ask?",
        ["Which direction should I take?", "What direction do I make?", "Where is the side?"],
        "Metro directions are usually named by the last station."),
       (CO, "Choose the partner: \"to ____ off at the next stop\"",
        ["get", "go", "take"],
        "You get on and get off buses, trains and metros.")],
      [("passenger", "a person travelling on a vehicle who is not the driver"),
       ("direction", "the way something is going")],
      ["i'm on the wrong line", "get off at the next stop", "which direction"],
      ("You", "Ask someone how to get to the airport from this metro station.",
       "get to", "Excuse me, how do I get to the airport from here? Do I need to change lines?"),
      regional=[("american", "Americans usually say \"subway\" and \"transfer\" instead of \"metro\" and \"change\".")]),

    S("lib-a-crowded-train", "Asking for a seat on a crowded train", "transport", "B1",
      "Ask politely for something you need from a stranger.",
      "You are on a crowded train with a heavy bag after a hospital appointment. Someone has put their bag on the only free seat.",
      """You: Excuse me, is anyone sitting here?
Passenger: Oh, sorry, that's my bag. Let me move it.
You: Thanks, I really appreciate it. I've just had a small operation on my knee.
Passenger: No worries. Do you need a hand with your bag?
You: That's kind, but I can manage. Thank you.""",
      [(N, "How do you ask about the seat?",
        ["Is anyone sitting here?", "Is this seat yours or not?", "Move your bag."],
        "\"Is anyone sitting here?\" is the polite standard question."),
       (MC, "What does \"Do you need a hand?\" mean?",
        ["Do you need help?", "Do you need a glove?", "Do you need to hold hands?"],
        "\"Give someone a hand\" means help them."),
       (CC, "You don't need help, but want to be polite. What do you say?",
        ["That's kind, but I can manage.", "No. Go away.", "I don't need you."],
        "\"I can manage\" refuses help politely."),
       (FI, "Which is the most informal reply to thanks?",
        ["No worries.", "You are most welcome.", "It was my pleasure to assist."],
        "\"No worries\" is very common in informal British, Australian and international English.")],
      [("crowded", "full of people"),
       ("operation", "medical treatment in which a doctor cuts into the body")],
      ["is anyone sitting here", "need a hand", "i can manage"],
      ("You", "Someone offers to carry your suitcase up the stairs. Accept their help politely.",
       "a hand", "Thank you, that's really kind. I could use a hand with it."),
      regional=[("australian", "\"No worries\" is especially common in Australian English.")]),

    S("lib-taxi-to-the-airport", "Taking a taxi to the airport", "transport", "B2",
      "Give clear instructions and ask about time and price.",
      "You are late for your flight. You get into a taxi and want to make sure you arrive in time without paying an unexpected price.",
      """You: Could you take me to Terminal 2 at the airport, please? I'm in a bit of a hurry.
Driver: Sure. Traffic is heavy on the motorway at this time, so I'll take the ring road.
You: How long do you think it'll take?
Driver: About forty minutes, if we're lucky.
You: Roughly how much will it cost?
Driver: It's metered, but usually around fifty.
You: That's fine. Can I pay by card?
Driver: Yes, no problem.""",
      [(N, "How do you tell the driver you need to hurry, politely?",
        ["I'm in a bit of a hurry.", "Drive fast now.", "Hurry or I don't pay."],
        "\"I'm in a bit of a hurry\" explains without being rude."),
       (MC, "What does \"It's metered\" mean?",
        ["The price is calculated by a meter in the taxi.", "The price is fixed in advance.", "The taxi is slow."],
        "A taxi meter calculates the fare by distance and time."),
       (CC, "You want an idea of the price. What do you ask?",
        ["Roughly how much will it cost?", "What does it make?", "How many is the price?"],
        "\"Roughly\" means approximately."),
       (CO, "Choose the partner: \"Traffic is ____.\"",
        ["heavy", "strong", "fat"],
        "Traffic is heavy or light.")],
      [("motorway", "a large, fast road between cities"),
       ("ring road", "a road that goes around a town")],
      ["i'm in a bit of a hurry", "how long do you think", "roughly how much"],
      ("You", "Ask a taxi driver how long it takes to get to the city centre.",
       "how long", "How long does it usually take to get to the city centre at this time of day?"),
      regional=[("american", "Americans say \"highway\" or \"freeway\" instead of \"motorway\".")]),

    # ---------------------------------------------------------------- health
    S("lib-making-a-doctors-appointment", "Making a doctor's appointment", "health", "A2",
      "Book an appointment and explain briefly why you need it.",
      "You have had a sore throat for a week. You call your local health centre to book an appointment.",
      """Receptionist: Good morning, Park Lane Health Centre.
You: Hello. I'd like to make an appointment with a doctor, please.
Receptionist: What seems to be the problem?
You: I've had a sore throat for about a week, and it's getting worse.
Receptionist: I can offer you tomorrow at nine twenty.
You: That's fine. Thank you.""",
      [(N, "How do you ask for an appointment?",
        ["I'd like to make an appointment with a doctor.", "I want a doctor meeting.", "Give me doctor."],
        "\"Make an appointment\" is the standard phrase."),
       (MC, "What does \"What seems to be the problem?\" mean?",
        ["Why do you need to see the doctor?", "Is there a problem with your phone?", "Why are you late?"],
        "Receptionists and doctors use this to ask about your symptoms."),
       (CC, "Explain your symptom. Which sentence is correct?",
        ["I've had a sore throat for about a week.", "I have a sore throat since a week.", "I had sore throat from a week."],
        "Use the present perfect with \"for\" for something that started in the past and continues."),
       (CO, "Choose the partner: \"a ____ throat\"",
        ["sore", "hurt", "pain"],
        "A sore throat is painful; \"sore\" is also used for muscles and eyes.")],
      [("appointment", "a fixed time to see someone, such as a doctor"),
       ("sore throat", "a painful throat, often with a cold")],
      ["make an appointment", "what seems to be the problem", "it's getting worse"],
      ("You", "Call to book an appointment because you have had a headache for three days.",
       "appointment", "Hello, I'd like to make an appointment. I've had a headache for three days.")),

    S("lib-describing-symptoms", "Describing symptoms to a doctor", "health", "B1",
      "Describe symptoms clearly and answer the doctor's questions.",
      "You are with a doctor. You have a pain in your stomach and feel sick after eating.",
      """Doctor: So, what brings you in today?
You: I've been having stomach pains for a few days, especially after meals.
Doctor: Where exactly does it hurt?
You: Here, just under my ribs. It's a sharp pain that comes and goes.
Doctor: Have you had a temperature?
You: No, but I've felt a bit sick in the mornings.""",
      [(MC, "What does \"What brings you in today?\" mean?",
        ["Why have you come to see the doctor?", "How did you travel here?", "What did you bring with you?"],
        "Doctors often start with this friendly question."),
       (N, "How do you describe a pain that is not constant?",
        ["It's a sharp pain that comes and goes.", "It's a pain going and coming.", "It pains sometimes yes."],
        "\"It comes and goes\" means it starts and stops."),
       (CC, "The doctor asks where it hurts. Which answer is natural?",
        ["Here, just under my ribs.", "In me, under.", "It hurts me the ribs."],
        "Point and use a short phrase: \"Here, just under my ribs.\""),
       (CO, "Choose the partner: \"to have a ____\" (high body heat)",
        ["temperature", "hotness", "warm"],
        "\"Have a temperature\" (or \"a fever\") means your body is hotter than normal.")],
      [("stomach", "the part of the body where food goes after you swallow it"),
       ("ribs", "the curved bones around your chest")],
      ["what brings you in", "comes and goes", "felt a bit sick"],
      ("You", "Tell the doctor you have had back pain for two weeks and it gets worse at night.",
       "back pain", "I've had back pain for about two weeks, and it gets worse at night."),
      regional=[("american", "Americans say \"have a fever\"; \"feel sick\" can mean \"feel ill\" in American English but \"feel like vomiting\" in British English.")]),

    S("lib-at-the-pharmacy", "At the pharmacy", "health", "A2",
      "Ask a pharmacist for advice and understand instructions.",
      "You have a cold and a cough. You go to a pharmacy to ask for something that will help.",
      """You: Hi. I've got a bad cold and a cough. What would you recommend?
Pharmacist: Are you taking any other medication?
You: No, nothing.
Pharmacist: This syrup should help. Take one spoonful three times a day after meals.
You: Will it make me sleepy?
Pharmacist: It might, so don't drive after taking it.""",
      [(N, "How do you ask for advice?",
        ["What would you recommend?", "What do you advise to me?", "Recommend something me."],
        "\"What would you recommend?\" is polite and natural."),
       (MC, "What does \"three times a day after meals\" mean?",
        ["Take it after breakfast, lunch and dinner.", "Take it every three hours.", "Take it three days later."],
        "It means three doses each day, after eating."),
       (CC, "You worry about side effects. What do you ask?",
        ["Will it make me sleepy?", "Does it do me sleeping?", "Sleeping it makes?"],
        "\"Will it make me (adjective)?\" asks about effects."),
       (CO, "Choose the partner: \"to ____ medication\"",
        ["take", "eat", "drink"],
        "In English you \"take\" medicine or medication.")],
      [("medication", "medicine that you take"),
       ("cough", "the action of pushing air out of your throat noisily")],
      ["what would you recommend", "three times a day", "make me sleepy"],
      ("You", "Ask a pharmacist for something for a headache.",
       "recommend", "Hi, I have a headache. What would you recommend?"),
      regional=[("american", "Americans often say \"drugstore\"; British speakers also say \"chemist's\".")]),

    S("lib-calling-in-sick", "Calling in sick to work", "health", "B1",
      "Tell your manager you are ill and arrange your work.",
      "You wake up with a high temperature and cannot go to work. You call your manager before nine.",
      """You: Hi Maria, it's Tom. I'm afraid I'm not feeling well. I've got a high temperature, so I won't be able to come in today.
Manager: Sorry to hear that. Take care of yourself.
You: Thanks. I've emailed the report to Alex so that it goes out on time.
Manager: That's very helpful. Let me know how you're feeling tomorrow.
You: Will do.""",
      [(N, "How do you tell your manager you can't come in?",
        ["I won't be able to come in today.", "I can't to come today.", "No work for me today."],
        "\"I won't be able to come in\" is clear and polite."),
       (MC, "What does \"come in\" mean here?",
        ["Come to the office.", "Enter a room.", "Arrive first."],
        "\"Come in (to work)\" means come to your workplace."),
       (CC, "Your manager says \"Let me know how you're feeling tomorrow.\" Reply briefly.",
        ["Will do.", "I will make.", "Yes I let."],
        "\"Will do\" is a short, informal way to say \"I will\"."),
       (FI, "Which is the most professional explanation?",
        ["I've got a high temperature, so I won't be able to come in today.", "I'm dying, bye.", "Not coming. Sick."],
        "Give a short reason and say you can't come.")],
      [("temperature", "a body heat higher than normal, a sign of illness"),
       ("report", "a document that gives information about a subject")],
      ["i'm afraid", "won't be able to come in", "take care of yourself"],
      ("You", "Send a short message to your manager saying you are ill and will work from home if you can.",
       "won't be able to", "Hi Sam, I'm not feeling well today, so I won't be able to come in. I'll check my emails if I can.")),

    S("lib-discussing-test-results", "Understanding test results", "health", "C1",
      "Ask a doctor to explain results clearly and check your understanding.",
      "A doctor is explaining your blood test results. Some of the words are technical, and you want to be sure you understand what to do next.",
      """Doctor: Your results are mostly within the normal range, but your iron levels are slightly low.
You: Could you explain what that means in practical terms?
Doctor: It may explain why you've been feeling tired. It isn't serious, but we should address it.
You: So, just to make sure I've understood: it's not urgent, but I should start taking supplements?
Doctor: Exactly. Take one a day with food, and we'll repeat the test in three months.
You: And should I change anything in my diet in the meantime?
Doctor: More leafy greens and pulses would help.""",
      [(N, "How do you ask for a simpler explanation?",
        ["Could you explain what that means in practical terms?", "Speak normal, please.", "That makes no sense."],
        "\"In practical terms\" asks what it means for daily life."),
       (MC, "What does \"within the normal range\" mean?",
        ["The results are normal.", "The results are very high.", "The test was done again."],
        "\"Within the normal range\" means between the usual lower and upper values."),
       (CC, "You want to check your understanding. What do you say?",
        ["So, just to make sure I've understood: it's not urgent?", "You said nothing urgent, right, whatever.", "OK, I don't care."],
        "Summarising in your own words is a good way to check."),
       (CO, "Choose the partner: \"We should ____ it.\" (deal with a problem)",
        ["address", "speak", "say"],
        "To address a problem is to start dealing with it.")],
      [("supplement", "a pill with vitamins or minerals"),
       ("pulses", "seeds such as lentils, beans and peas")],
      ["in practical terms", "just to make sure i've understood", "in the meantime"],
      ("You", "A doctor uses a word you don't understand. Ask them to explain it and check what you should do.",
       "just to make sure", "Sorry, could you explain that word? And just to make sure I've understood, I should rest for a week?")),

    # ---------------------------------------------------------------- education
    S("lib-first-day-of-a-course", "The first day of a language course", "education", "A1",
      "Introduce yourself in class and ask a simple question.",
      "It is the first day of an English course. The teacher asks everyone to say a few words about themselves.",
      """Teacher: Let's start with introductions. Could you tell us your name and where you're from?
You: Hi, I'm Leila. I'm from Morocco.
Teacher: Welcome, Leila. Why are you learning English?
You: For my job. I work in a hotel.
Teacher: Great. Does anyone have any questions before we start?
You: Yes. Do we need a book for the course?""",
      [(N, "How do you introduce yourself?",
        ["Hi, I'm Leila. I'm from Morocco.", "Hi, my name Leila, from Morocco I am.", "I call Leila."],
        "\"I'm (name). I'm from (country).\" is simple and correct."),
       (CC, "The teacher asks why you are learning English. Reply.",
        ["For my job. I work in a hotel.", "Because job.", "I learn for job in hotel working."],
        "\"For my job\" is a short, natural answer."),
       (MC, "What does \"before we start\" mean?",
        ["Now, before the lesson begins.", "After the lesson.", "Tomorrow."],
        "\"Before\" means earlier than the start."),
       (CO, "Choose the partner: \"Do we ____ a book?\"",
        ["need", "must", "should"],
        "\"Do we need ...?\" asks if something is necessary.")],
      [("course", "a series of lessons"),
       ("introductions", "telling people who you are")],
      ["let's start with", "where you're from", "do we need"],
      ("You", "Introduce yourself: say your name, where you are from and why you are learning English.",
       "i'm from", "Hi, I'm Daniel. I'm from Brazil, and I'm learning English for my studies.")),

    S("lib-asking-for-an-explanation", "Asking a teacher to explain again", "education", "A2",
      "Say politely that you did not understand and ask for help.",
      "Your teacher has just explained a grammar point, but you did not understand the difference between two tenses.",
      """You: Sorry, could you explain the difference again, please? I didn't quite get it.
Teacher: Of course. Which part was confusing?
You: When do we use the present perfect instead of the past simple?
Teacher: Good question. We use the past simple when we say exactly when something happened.
You: So I say \"I visited Rome in 2019\", not \"I have visited Rome in 2019\"?
Teacher: Exactly.""",
      [(N, "How do you ask for help politely?",
        ["Could you explain the difference again, please?", "Explain again, I don't understand you.", "Your explanation is not clear."],
        "\"Could you explain ... again?\" is polite and normal in class."),
       (MC, "What does \"I didn't quite get it\" mean?",
        ["I didn't fully understand.", "I didn't receive the paper.", "I didn't hear the bell."],
        "\"Get it\" is informal for \"understand it\"."),
       (CC, "The teacher explains. You want to check with an example. What do you say?",
        ["So I say \"I visited Rome in 2019\"?", "So is correct like this?", "Example me."],
        "Testing your understanding with an example is a good strategy."),
       (CO, "Choose the partner: \"Which part was ____?\"",
        ["confusing", "confused", "confusion"],
        "Things are confusing; people feel confused.")],
      [("tense", "a verb form that shows time"),
       ("confusing", "difficult to understand")],
      ["could you explain", "didn't quite get it", "good question"],
      ("You", "You did not understand a word in a text. Ask your teacher what it means.",
       "could you explain", "Sorry, could you explain what this word means? I didn't quite get it.")),

    S("lib-group-project", "Organising a group project", "education", "B1",
      "Divide tasks and agree on deadlines with classmates.",
      "You and three classmates must prepare a presentation about renewable energy. You meet in the library to plan it.",
      """You: OK, shall we divide the work?
Lina: Good idea. I can do the research on solar power.
Marco: I'll take wind energy, then.
You: Great. I'll put the slides together if you send me your parts by Friday.
Lina: Friday is a bit tight for me. Could we say Sunday evening?
You: Sure, Sunday evening works. Let's meet again on Monday to rehearse.""",
      [(N, "How do you suggest sharing the tasks?",
        ["Shall we divide the work?", "We cut the work?", "Work divide now."],
        "\"Shall we ...?\" makes a friendly suggestion."),
       (MC, "What does \"Friday is a bit tight for me\" mean?",
        ["Friday doesn't give me enough time.", "My clothes are tight on Friday.", "I'm free on Friday."],
        "A \"tight\" deadline leaves little time."),
       (CC, "Marco chooses a topic. Which sentence fits?",
        ["I'll take wind energy, then.", "I take wind energy, so.", "Wind energy is mine take."],
        "\"I'll take ...\" volunteers for a task."),
       (CO, "Choose the partner: \"to ____ the slides together\"",
        ["put", "make up", "do"],
        "To put something together means to prepare or assemble it.")],
      [("research", "detailed study to find information"),
       ("rehearse", "to practise a presentation before giving it")],
      ["shall we divide the work", "a bit tight", "sunday evening works"],
      ("You", "Offer to do one part of a group project and suggest a deadline.",
       "i'll", "I'll do the introduction and the conclusion. Can everyone send their parts by Thursday?")),

    S("lib-asking-for-an-extension-university", "Asking a tutor for more time", "education", "B2",
      "Request an extension politely with a reason and a plan.",
      "You have an essay due on Monday, but you have been ill this week. You go to your tutor's office hours.",
      """You: Thanks for seeing me. I wanted to ask about the essay due on Monday.
Tutor: Of course. What's the situation?
You: I've been ill most of this week, so I've fallen behind. Would it be possible to have a short extension?
Tutor: How much extra time do you think you'll need?
You: Three or four days should be enough. I've already done most of the reading.
Tutor: Let's say Friday. Please send me a short email so it's on record.""",
      [(N, "How do you ask for more time politely?",
        ["Would it be possible to have a short extension?", "Give me more time.", "I need extension, yes?"],
        "\"Would it be possible to ...?\" is polite and formal enough for a tutor."),
       (MC, "What does \"I've fallen behind\" mean?",
        ["I haven't done as much work as I should have.", "I fell over.", "I'm sitting at the back."],
        "To fall behind is to make less progress than planned."),
       (CC, "The tutor asks how much time you need. Which answer shows a plan?",
        ["Three or four days should be enough. I've already done most of the reading.", "A lot.", "I don't know, maybe a month."],
        "A specific request with evidence of progress is more convincing."),
       (MC, "Why does the tutor say \"so it's on record\"?",
        ["So there is a written note of the agreement.", "So they can record a song.", "So it is a world record."],
        "\"On record\" means officially written down.")],
      [("extension", "extra time to finish something"),
       ("office hours", "times when a teacher is available to see students")],
      ["would it be possible", "fallen behind", "on record"],
      ("You", "Write one or two sentences asking your teacher for two extra days to finish an assignment.",
       "would it be possible", "I've been unwell this week. Would it be possible to have two extra days to finish the assignment?")),

    S("lib-seminar-disagreement", "Disagreeing in a seminar", "education", "C1",
      "Challenge an idea respectfully and support your point with evidence.",
      "In a university seminar on urban planning, a classmate claims that building more roads always reduces traffic. You disagree and want to say so without sounding rude.",
      """Classmate: The solution is obvious: more roads mean less congestion.
You: I see where you're coming from, but there's quite a lot of evidence that new roads can actually increase traffic over time.
Classmate: Really? How does that work?
You: It's called induced demand. When driving becomes easier, more people choose to drive.
Tutor: That's an important point. Can you think of an example?
You: Several studies of motorway expansions have found that traffic returned to previous levels within a few years.""",
      [(N, "How do you start disagreeing politely?",
        ["I see where you're coming from, but ...", "You're completely wrong.", "That's a stupid idea."],
        "Acknowledging the other view first makes disagreement respectful."),
       (MC, "What is \"induced demand\"?",
        ["More use of something because it becomes easier to use.", "Demand that is forced by law.", "Less traffic after new roads."],
        "In transport, induced demand means extra capacity creates extra traffic."),
       (FI, "Which phrase is the most academic?",
        ["There's quite a lot of evidence that ...", "Everyone knows that ...", "Trust me, ..."],
        "Referring to evidence is expected in academic discussion."),
       (CO, "Choose the partner: \"traffic ____ to previous levels\"",
        ["returned", "came", "went"],
        "Levels \"return to\" an earlier point.")],
      [("congestion", "too much traffic in one place"),
       ("evidence", "facts that show something is true")],
      ["i see where you're coming from", "there's quite a lot of evidence", "that's an important point"],
      ("You", "A classmate says online learning is always better. Disagree respectfully and give a reason.",
       "i see where you're coming from", "I see where you're coming from, but some students find it harder to stay motivated without face-to-face contact.")),

    # ---------------------------------------------------------------- workplace
    S("lib-asking-a-colleague-for-help", "Asking a colleague for help", "workplace", "A2",
      "Ask a colleague for help with a task and thank them.",
      "It is your second week in a new job. You are not sure how to use the printer on your floor.",
      """You: Sorry to interrupt. Have you got a minute?
Colleague: Sure, what's up?
You: I'm trying to print this document in colour, but it keeps printing in black and white.
Colleague: Ah, you need to choose the colour printer in the list. It's the second one.
You: That's it! Thanks a lot.
Colleague: Anytime.""",
      [(N, "How do you start asking for help?",
        ["Sorry to interrupt. Have you got a minute?", "Stop, help me.", "You. Printer. Now."],
        "This opener is polite and common at work."),
       (MC, "What does \"What's up?\" mean here?",
        ["What do you need?", "What is above us?", "Are you angry?"],
        "\"What's up?\" is an informal way to ask what someone wants or how they are."),
       (CC, "Your colleague helped. They say \"Anytime.\" What does it mean?",
        ["You can ask again whenever you need.", "Come back any time of day only.", "The time is wrong."],
        "\"Anytime\" is an informal reply to thanks."),
       (CO, "Choose the partner: \"to print in ____\"",
        ["colour", "colourful", "colours"],
        "You print in colour or in black and white.")],
      [("document", "a piece of written work, often on a computer"),
       ("interrupt", "to stop someone while they are speaking or working")],
      ["sorry to interrupt", "have you got a minute", "anytime"],
      ("You", "Ask a colleague to show you how to book a meeting room.",
       "have you got a minute", "Have you got a minute? Could you show me how to book a meeting room?"),
      regional=[("american", "Americans say \"Do you have a minute?\" and write \"color\".")]),

    S("lib-giving-an-update", "Giving a project update", "workplace", "B1",
      "Report progress, problems and next steps clearly.",
      "Your manager asks for a quick update on a website project at the start of the week.",
      """Manager: Could you give me a quick update on the website?
You: Sure. The design is finished, and we're about halfway through the development.
Manager: Are we still on track for the launch?
You: Mostly. The payment page is taking longer than expected, but we're working on it.
Manager: Is there anything you need from me?
You: It would help if you could approve the final texts by Wednesday.""",
      [(N, "How do you report progress?",
        ["We're about halfway through the development.", "The development is in the middle of us.", "Half development is."],
        "\"We're halfway through\" is a common way to report progress."),
       (MC, "What does \"on track\" mean?",
        ["Going as planned.", "On a train.", "Running a race."],
        "\"On track\" means progressing as planned."),
       (CC, "Your manager asks if you need anything. Ask for something specific.",
        ["It would help if you could approve the final texts by Wednesday.", "Give me everything.", "Nothing, maybe."],
        "A specific request with a deadline is clear."),
       (RW, "Replace the awkward word: \"The payment page is taking more long than expected.\"",
        ["The payment page is taking longer than expected.", "The payment page is taking much long than expected.", "The payment page is taking longest than expected."],
        "\"Long\" becomes \"longer\" in comparisons.")],
      [("launch", "the start of a new product or service"),
       ("approve", "to officially agree to something")],
      ["quick update", "on track", "taking longer than expected"],
      ("You", "Give a short update: one task is finished and one is delayed.",
       "taking longer than expected", "The report is finished, but the budget is taking longer than expected. I'll send it tomorrow.")),

    S("lib-declining-extra-work", "Saying no to extra work", "workplace", "B2",
      "Decline a request politely and offer an alternative.",
      "A colleague from another team asks you to help with their project, but you already have two deadlines this week.",
      """Colleague: Could you help us with the customer survey this week? It shouldn't take long.
You: I'd like to help, but I'm afraid I'm already stretched quite thin with two deadlines.
Colleague: I understand. Is there any way you could fit it in?
You: Not this week, unfortunately. But I could take a look next Tuesday, if that's not too late.
Colleague: Tuesday could work. Thanks for being honest.""",
      [(N, "How do you say no politely?",
        ["I'd like to help, but I'm afraid I'm already stretched quite thin.", "No. Ask someone else.", "That's not my job."],
        "Show willingness, then give the reason."),
       (MC, "What does \"stretched quite thin\" mean?",
        ["Having too many things to do.", "Very tired after sport.", "Very thin."],
        "\"Stretched thin\" means your time and energy are divided between too many tasks."),
       (CC, "Offer an alternative. Which sentence fits?",
        ["I could take a look next Tuesday, if that's not too late.", "Never mind about Tuesday.", "Maybe some day."],
        "A specific alternative makes a refusal constructive."),
       (CO, "Choose the partner: \"Is there any way you could ____ it in?\"",
        ["fit", "put", "make"],
        "To fit something in means to find time for it.")],
      [("survey", "a set of questions asked to many people"),
       ("deadline", "a time by which something must be finished")],
      ["i'm afraid", "stretched quite thin", "fit it in"],
      ("You", "Your manager asks you to stay late tonight, but you have plans. Decline politely and offer another option.",
       "i'm afraid", "I'm afraid I can't stay late tonight, but I could come in early tomorrow to finish it.")),

    S("lib-onboarding-a-new-colleague", "Showing a new colleague around", "workplace", "B1",
      "Welcome a new colleague and explain how things work.",
      "A new colleague joins your team today. Your manager asks you to show them around the office.",
      """You: Welcome to the team! I'm Aisha. I'll show you around.
New colleague: Thanks, that's great.
You: This is the kitchen. Feel free to help yourself to tea and coffee.
New colleague: And where do people usually have lunch?
You: Most of us eat at our desks or go to the park nearby. Oh, and the team meeting is every Monday at ten.
New colleague: Good to know, thanks.""",
      [(N, "How do you welcome a new colleague?",
        ["Welcome to the team!", "Welcome in the team!", "You are welcomed team."],
        "\"Welcome to the team\" is the standard greeting."),
       (MC, "What does \"Feel free to help yourself\" mean?",
        ["You can take some without asking.", "You must help others.", "You need to pay."],
        "\"Help yourself\" invites someone to take food or drink."),
       (CC, "The new colleague learns useful information. What do they say?",
        ["Good to know, thanks.", "Good knowing.", "It is known now."],
        "\"Good to know\" shows the information is useful."),
       (CO, "Choose the partner: \"to show someone ____\"",
        ["around", "about it", "in round"],
        "To show someone around means to give them a tour.")],
      [("kitchen", "a room where food is prepared"),
       ("team meeting", "a regular meeting of the people who work together")],
      ["welcome to the team", "show you around", "help yourself"],
      ("You", "Tell a new colleague where the printer is and invite them to ask questions.",
       "feel free", "The printer is next to the kitchen. Feel free to ask me if you need anything.")),

    S("lib-feedback-from-a-manager", "Responding to critical feedback", "workplace", "C1",
      "Respond professionally to criticism and agree on improvements.",
      "In a one-to-one meeting, your manager says your recent reports have contained several errors.",
      """Manager: I wanted to talk about the last two reports. There were a few errors in the figures.
You: Thanks for raising it. I'd rather know than not. Could you show me which figures were affected?
Manager: Mainly the regional totals. The client spotted them before we did.
You: I see. That's not good enough, and I take responsibility for it. I'll build in a second check before anything goes out.
Manager: That would help. Maybe ask Ben to review the numbers too.
You: Good idea. I'll set that up from this week.""",
      [(N, "How do you respond to criticism professionally?",
        ["Thanks for raising it. Could you show me which figures were affected?", "That's not my fault.", "Everyone makes mistakes, relax."],
        "Thank, ask for details and avoid being defensive."),
       (MC, "What does \"I take responsibility for it\" mean?",
        ["I accept that it was my fault.", "I will give it to someone else.", "I will take it home."],
        "To take responsibility is to accept that you are accountable."),
       (CC, "Propose a solution. Which sentence is best?",
        ["I'll build in a second check before anything goes out.", "It won't happen again, probably.", "I'll try harder, I guess."],
        "A concrete step is more convincing than a vague promise."),
       (CO, "Choose the partner: \"to ____ an issue\" (mention it)",
        ["raise", "rise", "lift"],
        "You raise an issue or a question. \"Rise\" has no object.")],
      [("figures", "numbers, especially in reports"),
       ("client", "a person or company that pays for a service")],
      ["thanks for raising it", "i take responsibility", "build in a second check"],
      ("You", "Your manager says your emails to clients are too long. Respond professionally and suggest a change.",
       "thanks for raising it", "Thanks for raising it. I'll keep them shorter and put the main point in the first line.")),

    # ---------------------------------------------------------------- job interviews
    S("lib-interview-tell-me-about-yourself", "\"Tell me about yourself\"", "job_interviews", "B1",
      "Give a short, relevant answer to a common opening question.",
      "You are at an interview for a customer service job. The interviewer starts with a very common question.",
      """Interviewer: So, tell me a little about yourself.
You: Sure. I've worked in customer service for three years, most recently at a mobile phone shop.
Interviewer: What do you enjoy about the work?
You: I like solving problems for people. It's satisfying when a frustrated customer leaves happy.
Interviewer: Why are you interested in this role?
You: I'd like to work for a larger company where I can develop my skills and take on more responsibility.""",
      [(N, "Which answer is most suitable for \"Tell me about yourself\"?",
        ["I've worked in customer service for three years, most recently at a phone shop.", "I was born in a small town and I like pizza.", "What do you want to know?"],
        "Focus on your relevant work experience, not your whole life story."),
       (MC, "What does \"most recently\" mean?",
        ["In my latest job.", "Very soon.", "Most of the time."],
        "\"Most recently\" introduces the latest item in a series."),
       (CC, "The interviewer asks why you want the role. Which reply is strongest?",
        ["I'd like to develop my skills and take on more responsibility.", "I need money.", "My friend said it's easy."],
        "Show motivation that connects to the job."),
       (CO, "Choose the partner: \"to ____ on more responsibility\"",
        ["take", "get", "make"],
        "To take on responsibility means to accept more duties.")],
      [("customer service", "helping customers with questions and problems"),
       ("frustrated", "annoyed because you cannot do what you want")],
      ["tell me a little about yourself", "most recently", "take on more responsibility"],
      ("You", "Answer \"Tell me about yourself\" for a job you would like, in two sentences.",
       "most recently", "I've worked as a teaching assistant for two years, most recently in a primary school. I love helping children learn to read.")),

    S("lib-interview-strengths-weaknesses", "Talking about strengths and weaknesses", "job_interviews", "B2",
      "Answer honestly about a weakness and show how you are improving.",
      "The interviewer for an office manager position asks the question many candidates find difficult.",
      """Interviewer: What would you say is your main weakness?
You: I've sometimes found it hard to delegate. I used to try to do everything myself.
Interviewer: How have you dealt with that?
You: I've learned to trust my team more. Now I agree clear goals at the start and check in once a week.
Interviewer: And your main strength?
You: I'm very organised. I can keep several projects moving at the same time without losing track.""",
      [(N, "Which answer about a weakness is most effective?",
        ["I've sometimes found it hard to delegate, but I've learned to trust my team more.", "I'm a perfectionist and I work too hard.", "I don't have any weaknesses."],
        "An honest weakness plus what you are doing about it is credible."),
       (MC, "What does \"delegate\" mean?",
        ["Give tasks to other people.", "Travel for work.", "Make decisions alone."],
        "To delegate is to give part of your work to others."),
       (MC, "What does \"without losing track\" mean?",
        ["Without forgetting where each project is.", "Without running.", "Without losing a train."],
        "To lose track is to stop knowing what is happening."),
       (CO, "Choose the partner: \"to ____ in once a week\" (ask about progress)",
        ["check", "look", "see"],
        "To check in with someone is to ask how things are going.")],
      [("weakness", "something you are not good at"),
       ("organised", "able to plan and arrange things well")],
      ["what would you say is", "found it hard to", "without losing track"],
      ("You", "Answer \"What is your main strength?\" with an example.",
       "for example", "I'm good at staying calm under pressure. For example, I handled the busiest season at the shop without missing a deadline.")),

    S("lib-interview-asking-questions", "Asking questions at the end of an interview", "job_interviews", "B2",
      "Ask thoughtful questions that show interest in the role.",
      "Your interview is nearly over, and the interviewer asks if you have any questions for them.",
      """Interviewer: Do you have any questions for us?
You: Yes, a couple. What would a typical day look like in this role?
Interviewer: It's a mix of client calls, planning and team meetings.
You: And how do you measure success in the first six months?
Interviewer: Mainly by client feedback and how quickly you get up to speed with our systems.
You: That's helpful. What are the next steps in the process?
Interviewer: We'll be in touch by the end of next week.""",
      [(N, "Which question shows the most interest in the job?",
        ["What would a typical day look like in this role?", "How many holidays do I get?", "Can I leave early on Fridays?"],
        "Questions about the work itself show genuine interest."),
       (MC, "What does \"get up to speed\" mean?",
        ["Learn enough to work fully on your own.", "Drive faster.", "Arrive early."],
        "To get up to speed is to learn the necessary information quickly."),
       (CC, "You want to know what happens after the interview. What do you ask?",
        ["What are the next steps in the process?", "Did I get it?", "When do I start?"],
        "This is a polite way to ask about the timeline."),
       (MC, "What does \"We'll be in touch\" mean?",
        ["We will contact you.", "We will meet you in person tomorrow.", "We will touch your hand."],
        "\"Be in touch\" means contact someone.")],
      [("role", "the job and its duties"),
       ("feedback", "comments about how well someone has done")],
      ["a typical day", "get up to speed", "the next steps"],
      ("You", "At the end of an interview, ask one question about the team.",
       "team", "Could you tell me a little about the team I'd be working with?")),

    S("lib-interview-salary", "Discussing salary", "job_interviews", "C1",
      "Negotiate pay with tact, using research rather than personal need.",
      "You have been offered a job, but the salary is lower than you expected. You call the recruiter to discuss it.",
      """Recruiter: So, how do you feel about the offer?
You: I'm very excited about the role, thank you. I'd like to talk about the salary, if that's all right.
Recruiter: Of course.
You: Based on my research and my experience with similar projects, I was expecting something closer to fifty-two thousand.
Recruiter: The budget is limited, but there may be some flexibility.
You: I understand. If the base salary can't move much, would you be open to discussing an extra week of holiday or a review after six months?
Recruiter: Let me speak to the hiring manager and come back to you.""",
      [(N, "How do you raise the subject of pay tactfully?",
        ["I'd like to talk about the salary, if that's all right.", "The money is too low.", "Pay me more or I go."],
        "Showing enthusiasm first, then raising pay politely, keeps the tone positive."),
       (MC, "What does \"there may be some flexibility\" mean?",
        ["The offer might change a little.", "The job involves exercise.", "The offer is final."],
        "Flexibility here means the possibility of changing the terms."),
       (CC, "The salary can't change much. Suggest an alternative.",
        ["Would you be open to discussing an extra week of holiday?", "Then I don't want it.", "Fine, whatever you pay."],
        "Negotiating other benefits is common when pay is fixed."),
       (FI, "Which justification is most professional?",
        ["Based on my research and my experience with similar projects ...", "Because my rent went up ...", "Because my friend earns more ..."],
        "Market research and experience are stronger than personal reasons.")],
      [("recruiter", "a person who finds candidates for jobs"),
       ("base salary", "the fixed pay before extra benefits")],
      ["if that's all right", "there may be some flexibility", "would you be open to"],
      ("You", "Politely ask if the start date can be moved two weeks later.",
       "would you be open to", "I'm really pleased with the offer. Would you be open to a start date two weeks later?"),
      regional=[("american", "Americans say \"vacation\" instead of \"holiday\".")]),

    S("lib-interview-by-video", "A video interview", "job_interviews", "B1",
      "Handle technical problems calmly during an online interview.",
      "Your video interview starts, but the interviewer's sound keeps breaking up.",
      """Interviewer: Hello, can you hear me?
You: Hello! Yes, but you're breaking up a little.
Interviewer: Is that better now?
You: Much better, thanks. Sorry about that.
Interviewer: No problem. Let's begin. Can you tell me why you applied?
You: Of course. I've been following your company for a while, and I really like your approach to sustainable design.""",
      [(MC, "What does \"you're breaking up\" mean in a call?",
        ["Your sound or video keeps cutting out.", "You are ending our relationship.", "You are laughing."],
        "When a connection is poor, the voice \"breaks up\"."),
       (N, "How do you mention a technical problem politely?",
        ["Yes, but you're breaking up a little.", "Your internet is terrible.", "I can't hear anything you say, fix it."],
        "Describe the problem gently so it does not sound like criticism."),
       (CC, "The sound is fixed. What do you say?",
        ["Much better, thanks.", "More good now.", "It is betterer."],
        "\"Much better\" is the natural phrase."),
       (CO, "Choose the partner: \"I've been ____ your company for a while.\"",
        ["following", "looking", "watching at"],
        "To follow a company means to pay attention to its news.")],
      [("approach", "a way of doing something"),
       ("sustainable", "able to continue without harming the environment")],
      ["can you hear me", "you're breaking up", "much better"],
      ("You", "Your camera stops working in a video interview. Explain politely and suggest a solution.",
       "sorry about that", "Sorry about that, my camera has stopped working. Would it be OK if I rejoined the call?")),
]
