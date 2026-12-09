"""Real-world English, part 3: telephone, emails, directions, requests, apologies and disagreements (25 drafts)."""
from content_batches.library import S

N, CC, RW, CE, FI, CO, MC = ("natural_expression", "complete_conversation", "replace_word", "correct_expression",
                             "formal_informal", "collocation", "meaning_in_context")

RWE_COMMUNICATION = [
    # ---------------------------------------------------------------- telephone
    S("lib-phone-asking-for-someone", "Asking to speak to someone", "telephone", "A2",
      "Ask for a person on the phone and leave a short message.",
      "You call a company to speak to Mr Ali about an order, but he is not at his desk.",
      """Receptionist: Good morning, Green Office Supplies. How can I help?
You: Hello. Could I speak to Mr Ali, please?
Receptionist: I'm afraid he's in a meeting. Can I take a message?
You: Yes, please. My name is Ana Ruiz. Could you ask him to call me back about order 4521?
Receptionist: Of course. What's the best number to reach you on?
You: It's 0765 312 894.""",
      [(N, "How do you ask for a person politely?",
        ["Could I speak to Mr Ali, please?", "I want Mr Ali.", "Give me Mr Ali."],
        "\"Could I speak to ...?\" is the standard polite request."),
       (MC, "What does \"Can I take a message?\" mean?",
        ["Shall I write down what you want to tell him?", "Can I take your phone?", "Can I send you a text?"],
        "To take a message is to write it down for someone who is not available."),
       (CC, "You want him to phone you. What do you say?",
        ["Could you ask him to call me back?", "Could you ask him back to call?", "Tell him phone me again later back."],
        "To call someone back is to return their call."),
       (CO, "Choose the partner: \"the best number to ____ you on\"",
        ["reach", "arrive", "touch"],
        "To reach someone means to contact them.")],
      [("message", "information you send or leave for someone"),
       ("order", "a request to buy something")],
      ["could i speak to", "can i take a message", "call me back"],
      ("You", "The person you called is not available. Leave a message with your name and number.",
       "call me back", "Could you tell her that Jun called? Please ask her to call me back on 0712 445 990.")),

    S("lib-phone-wrong-number", "Calling the wrong number", "telephone", "A2",
      "Apologise for a wrong number and check the number you have.",
      "You call what you think is a dentist's office, but a stranger answers.",
      """Stranger: Hello?
You: Hi, is that the Smile Dental Clinic?
Stranger: No, sorry, I think you've got the wrong number.
You: Oh, I'm so sorry. Is this 0207 555 0193?
Stranger: No, this is 0207 555 0139.
You: I must have mixed up the numbers. Sorry to bother you.
Stranger: No problem.""",
      [(MC, "What does \"you've got the wrong number\" mean?",
        ["You called a different person by mistake.", "Your phone is broken.", "Your number is wrong in my list."],
        "It means you dialled the wrong number."),
       (N, "How do you apologise?",
        ["I'm so sorry. Sorry to bother you.", "Mistake. Bye.", "Why do you answer?"],
        "A short apology is polite."),
       (CC, "You realise you swapped two digits. What do you say?",
        ["I must have mixed up the numbers.", "The numbers mixed me.", "I mixed the numbers up of me."],
        "\"Must have\" expresses a logical guess about the past."),
       (RW, "Replace the awkward word: \"Is this the Smile Dental Clinic?\" is fine. On the phone, people often say:",
        ["Is that the Smile Dental Clinic?", "Is it there the Smile Dental Clinic?", "Are you the Smile Dental Clinic place?"],
        "British speakers often use \"Is that ...?\" for the other person on the phone; \"Is this ...?\" is common in American English.")],
      [("dentist", "a doctor for your teeth"),
       ("clinic", "a place where people get medical treatment")],
      ["is that the", "you've got the wrong number", "sorry to bother you"],
      ("You", "You called the wrong number. Apologise politely.",
       "wrong number", "Oh, sorry, I think I've got the wrong number. Sorry to bother you."),
      regional=[("american", "Americans usually ask \"Is this ...?\" on the phone; British speakers often ask \"Is that ...?\".")]),

    S("lib-phone-customer-service", "Calling customer service", "telephone", "B1",
      "Explain a billing problem clearly and ask what happens next.",
      "Your internet bill is higher than usual. You call your provider's customer service line.",
      """Agent: Thanks for calling. Can I have your account number, please?
You: Sure, it's 88 23 41. I'm calling about my latest bill. It's twenty euros more than usual.
Agent: Let me take a look. I can see a charge for extra data.
You: That can't be right. I have unlimited data on my plan.
Agent: You're right, I'm sorry. I'll remove the charge, and you'll see the correction on your next bill.
You: Thank you. Could you send me confirmation by email?""",
      [(N, "How do you explain the reason for your call?",
        ["I'm calling about my latest bill.", "I call because bill.", "Bill problem is me."],
        "\"I'm calling about ...\" states your reason clearly."),
       (MC, "What does \"That can't be right\" mean?",
        ["I think there is a mistake.", "That is not fair to me.", "That is the right answer."],
        "\"That can't be right\" politely disagrees with information."),
       (CC, "The agent fixes the problem. Ask for proof.",
        ["Could you send me confirmation by email?", "Send me a proof of email.", "Email me a confirming."],
        "Asking for written confirmation is sensible."),
       (CO, "Choose the partner: \"to ____ a charge\" (take it off the bill)",
        ["remove", "erase out", "delete off"],
        "Companies remove or cancel charges.")],
      [("account number", "the number that identifies you as a customer"),
       ("unlimited", "without a limit")],
      ["i'm calling about", "that can't be right", "let me take a look"],
      ("You", "Call a company because you were charged twice. Explain the problem.",
       "i'm calling about", "Hello, I'm calling about my order. I think I've been charged twice.")),

    S("lib-phone-arranging-a-repair", "Arranging a repair visit", "telephone", "B1",
      "Arrange a visit and narrow down a time window.",
      "Your washing machine has stopped draining water. You call a repair company to arrange a visit.",
      """Agent: We can send an engineer on Thursday. Is that convenient?
You: Thursday is fine. Do you know roughly what time?
Agent: Between eight and one.
You: That's quite a long window. Is there any chance of a more precise time?
Agent: The engineer will call you thirty minutes before arriving.
You: That's great. Could you make a note that there's no parking outside my building?""",
      [(N, "How do you ask about time?",
        ["Do you know roughly what time?", "What time exact?", "Time when?"],
        "\"Roughly\" asks for an approximate time."),
       (MC, "What is \"a long window\" here?",
        ["A long period of time when the visit could happen.", "A big window in your flat.", "A long wait on the phone."],
        "A time window is the period during which something will happen."),
       (CC, "You want a better idea of the time. What do you ask?",
        ["Is there any chance of a more precise time?", "Give a precise time now.", "Precise, please, time."],
        "\"Is there any chance of ...?\" is polite."),
       (CO, "Choose the partner: \"Could you ____ a note?\"",
        ["make", "do", "put"],
        "To make a note is to write something down so you remember it.")],
      [("engineer", "a person who repairs or designs machines"),
       ("convenient", "suitable for your plans")],
      ["is that convenient", "roughly what time", "make a note"],
      ("You", "Ask the repair company if the visit can be in the afternoon.",
       "convenient", "Would an afternoon visit be possible? The morning isn't convenient for me.")),

    S("lib-phone-conference-call", "Leading a short phone meeting", "telephone", "C1",
      "Manage turns and keep a call focused.",
      "You are leading a call with three people in different countries to agree on an event date. People keep talking at the same time.",
      """You: Thanks for joining, everyone. We've got fifteen minutes, so let's keep it focused.
Ines: Sorry, I think we're talking over each other.
You: Good point. Let's go one at a time. Ines, would you like to start?
Ines: Sure. The second week of June works best for our team.
Kofi: Could I come in here? That clashes with a trade fair for us.
You: Noted. Let's park the June idea and look at early July. Does anyone object to that?""",
      [(MC, "What does \"we're talking over each other\" mean?",
        ["People are speaking at the same time.", "People are talking about each other.", "People are talking too loudly."],
        "To talk over someone is to speak while they are speaking."),
       (N, "How do you organise turns politely?",
        ["Let's go one at a time. Ines, would you like to start?", "Everyone be quiet.", "Stop talking, all of you."],
        "Naming the next speaker keeps a call orderly."),
       (MC, "What does \"Let's park the June idea\" mean?",
        ["Let's put that idea aside for now.", "Let's meet in a car park in June.", "Let's choose June."],
        "To park an idea is to leave it for later."),
       (CO, "Choose the partner: \"That ____ with a trade fair.\" (happens at the same time)",
        ["clashes", "crashes", "hits"],
        "Two events clash when they happen at the same time.")],
      [("trade fair", "an event where companies show their products"),
       ("object", "to say that you do not agree")],
      ["let's keep it focused", "one at a time", "could i come in here"],
      ("You", "You are leading a call and two people are speaking at once. Organise the turns politely.",
       "one at a time", "Sorry, let's go one at a time. Maria, please go ahead, and then Tom.")),

    # ---------------------------------------------------------------- emails and professional communication
    S("lib-email-introducing-yourself", "An email introducing yourself", "correspondence", "B1",
      "Write a short, clear introduction email to a new contact.",
      "You have started a new job and need to contact a supplier you will work with. Your manager has given you their email address.",
      """You (email): Dear Ms Novak, I hope this email finds you well. My name is Ravi Shah, and I've recently joined Bright Foods as purchasing coordinator.
You (email): Tomasz Lee suggested I get in touch, as I'll be your main contact from now on.
You (email): Would you have time for a short call next week to go through our upcoming orders?
You (email): Kind regards, Ravi Shah
Ms Novak (reply): Dear Ravi, thank you for getting in touch. Tuesday at 10 would suit me.""",
      [(N, "Which opening is suitable for a first business email?",
        ["I hope this email finds you well.", "Hey, what's going on?", "Listen, I need something."],
        "This opening is polite and common in professional emails."),
       (MC, "What does \"get in touch\" mean?",
        ["Contact someone.", "Touch something.", "Get a reply."],
        "\"Get in touch\" means contact someone."),
       (FI, "Which closing is appropriate?",
        ["Kind regards,", "Bye!!", "Love,"],
        "\"Kind regards\" is a neutral, professional closing."),
       (CO, "Choose the partner: \"to ____ through our upcoming orders\" (discuss in detail)",
        ["go", "come", "pass"],
        "To go through something is to look at or discuss it in detail.")],
      [("supplier", "a company that provides goods to another company"),
       ("upcoming", "happening soon")],
      ["i hope this email finds you well", "get in touch", "kind regards"],
      ("You", "Write the first sentence of an email introducing yourself to a new client.",
       "i've recently joined", "Dear Mr Brown, my name is Lea Martin, and I've recently joined Nova Design as your account manager.")),

    S("lib-email-following-up", "Following up politely", "correspondence", "B2",
      "Remind someone about a request without sounding impatient.",
      "You sent a quote to a potential client a week ago and have had no reply. You write a follow-up email.",
      """You (email): Dear Mr Okafor, I'm just following up on my email of 3 March regarding the website quote.
You (email): I wanted to check whether you had any questions or needed any further information.
You (email): I'd be happy to arrange a short call if that would be helpful.
You (email): Best regards, Julia
Mr Okafor (reply): Dear Julia, apologies for the delay. We're reviewing the quote this week and will get back to you by Friday.""",
      [(N, "Which sentence is a polite reminder?",
        ["I'm just following up on my email of 3 March.", "Why haven't you replied?", "You forgot my email."],
        "\"Just following up\" is a gentle, professional reminder."),
       (MC, "What does \"get back to you\" mean?",
        ["Reply to you later.", "Return your money.", "Go back to your office."],
        "To get back to someone is to reply or contact them again."),
       (RW, "Replace the awkward word: \"I wanted to check whether you had any questions or needed any more informations.\"",
        ["I wanted to check whether you had any questions or needed any further information.", "I wanted to check whether you had any questions or needed any informations further.", "I wanted to check whether you had any question or needed an information."],
        "\"Information\" is uncountable: no plural and no \"an\"."),
       (FI, "Which closing is suitable?",
        ["Best regards,", "Cheers mate,", "XOXO"],
        "\"Best regards\" is professional and friendly.")],
      [("quote", "a document that says how much a job will cost"),
       ("further", "more or additional")],
      ["just following up", "further information", "get back to you"],
      ("You", "Write a short follow-up to a colleague who has not answered your question about a report.",
       "following up", "Hi Sam, I'm just following up on my question about the report. Could you let me know when you have a moment?")),

    S("lib-email-apologising-to-a-client", "Apologising to a client by email", "correspondence", "C1",
      "Apologise for a mistake, take responsibility and explain the fix.",
      "Your company sent a client the wrong product. You write to apologise and explain what you will do.",
      """You (email): Dear Ms Park, please accept our sincere apologies for the error with your recent order.
You (email): Due to a mistake in our warehouse, you received model X200 instead of X300. This was entirely our fault.
You (email): We have dispatched the correct item by express delivery, and it should arrive tomorrow. A courier will collect the incorrect item at no cost to you.
You (email): As a gesture of goodwill, we have also applied a ten percent discount to your next order.
Ms Park (reply): Thank you for resolving this so quickly.""",
      [(N, "Which sentence takes responsibility clearly?",
        ["This was entirely our fault.", "Mistakes happen.", "Our warehouse is not perfect, you know."],
        "Clear ownership helps rebuild trust."),
       (MC, "What is \"a gesture of goodwill\"?",
        ["Something you give to show you want to keep a good relationship.", "A hand signal.", "A legal requirement."],
        "A goodwill gesture is offered voluntarily to make up for a problem."),
       (CO, "Choose the partner: \"to ____ the correct item\" (send it)",
        ["dispatch", "despatch off", "deliver out"],
        "\"Dispatch\" means send, especially goods."),
       (FI, "Which sentence is the most formal?",
        ["Please accept our sincere apologies for the error.", "Sorry about the mess-up!", "Oops, our bad."],
        "This form suits formal business writing.")],
      [("warehouse", "a large building where goods are stored"),
       ("courier", "a person or company that delivers parcels")],
      ["please accept our sincere apologies", "entirely our fault", "a gesture of goodwill"],
      ("You", "Write two sentences apologising to a customer whose delivery was late.",
       "please accept our apologies", "Please accept our apologies for the late delivery. Your parcel has now been sent by express post.")),

    S("lib-email-requesting-information", "Requesting information by email", "correspondence", "B1",
      "Ask clear questions in a short, structured email.",
      "You want to join an evening photography course at a community centre. You email them for details.",
      """You (email): Dear Sir or Madam, I am interested in your evening photography course and would be grateful if you could send me some more information.
You (email): In particular, I would like to know how much it costs, how many weeks it lasts and whether I need my own camera.
You (email): I look forward to hearing from you.
You (email): Yours faithfully, Noor Ahmed
Centre (reply): Dear Noor, thank you for your interest. The course lasts ten weeks and costs 120 pounds. Cameras can be borrowed.""",
      [(N, "Which sentence asks for information politely?",
        ["I would be grateful if you could send me some more information.", "Send information.", "I demand information."],
        "\"I would be grateful if you could ...\" is polite and formal."),
       (MC, "When do British writers use \"Yours faithfully\"?",
        ["When they don't know the reader's name.", "When writing to a friend.", "When they are angry."],
        "\"Dear Sir or Madam ... Yours faithfully\" is the traditional British pair."),
       (CC, "Which sentence ends a formal email naturally?",
        ["I look forward to hearing from you.", "I look forward to hear from you.", "I wait your answer."],
        "\"Look forward to\" is followed by -ing."),
       (CO, "Choose the partner: \"In ____, I would like to know ...\"",
        ["particular", "special", "specially"],
        "\"In particular\" introduces specific points.")],
      [("course", "a series of lessons on one subject"),
       ("grateful", "thankful")],
      ["would be grateful if you could", "in particular", "i look forward to hearing from you"],
      ("You", "Write a sentence asking a language school about the start dates of their courses.",
       "would be grateful", "I would be grateful if you could tell me when your next courses start."),
      regional=[("american", "Americans usually close with \"Sincerely\" in both cases.")]),

    S("lib-email-out-of-office", "Delegating while you are away", "correspondence", "B2",
      "Write an out-of-office message and a handover note.",
      "You are going on holiday for two weeks. You prepare an automatic reply and a short handover email to a colleague.",
      """Auto-reply: Thank you for your email. I am out of the office until 18 August with limited access to email.
Auto-reply: For urgent matters, please contact my colleague Dana White at dana.white@example.com.
You (to Dana): Hi Dana, thanks again for covering for me. The main thing to keep an eye on is the Lopez contract, which should be signed next week.
You (to Dana): Everything else can wait until I'm back.
Dana (reply): No problem. Enjoy your break!""",
      [(N, "Which sentence suits an automatic reply?",
        ["I am out of the office until 18 August with limited access to email.", "I'm not here, go away.", "Holiday! No emails!"],
        "Auto-replies are short, neutral and give a return date."),
       (MC, "What does \"covering for me\" mean?",
        ["Doing my work while I'm away.", "Hiding me.", "Paying for me."],
        "To cover for someone is to do their job in their absence."),
       (MC, "What does \"keep an eye on\" mean?",
        ["Watch and check regularly.", "Stare at someone.", "Close one eye."],
        "To keep an eye on something is to watch it carefully."),
       (CO, "Choose the partner: \"For ____ matters, please contact ...\"",
        ["urgent", "hurry", "fast"],
        "\"Urgent matters\" are things that cannot wait.")],
      [("contract", "a written legal agreement"),
       ("limited", "not much, restricted")],
      ["out of the office", "covering for me", "keep an eye on"],
      ("You", "Write a one-sentence out-of-office message for a three-day absence.",
       "out of the office", "I am out of the office until Thursday; for urgent matters, please contact Ali Reza.")),

    # ---------------------------------------------------------------- directions
    S("lib-directions-to-the-station", "Asking the way to the station", "directions", "A1",
      "Ask for directions and repeat them to check.",
      "You are new in town and want to walk to the train station.",
      """You: Excuse me, how do I get to the train station?
Local: Go straight on, then take the second left.
You: Second left?
Local: Yes. Then it's on your right, opposite the bank.
You: Is it far?
Local: No, it's about five minutes on foot.
You: Thank you very much.""",
      [(N, "How do you ask the way?",
        ["Excuse me, how do I get to the train station?", "Where train station is?", "Station, please, where?"],
        "\"How do I get to ...?\" is a natural question."),
       (MC, "What does \"opposite the bank\" mean?",
        ["On the other side of the street from the bank.", "Next to the bank.", "Inside the bank."],
        "Opposite means facing something, across from it."),
       (CC, "You want to check the distance. What do you ask?",
        ["Is it far?", "Is it long?", "Is it big?"],
        "\"Is it far?\" asks about distance."),
       (CO, "Choose the partner: \"about five minutes on ____\"",
        ["foot", "feet", "walking"],
        "\"On foot\" means walking.")],
      [("straight on", "forward, without turning"),
       ("opposite", "facing something on the other side")],
      ["how do i get to", "take the second left", "is it far"],
      ("You", "Ask someone how to get to the nearest pharmacy.",
       "how do i get to", "Excuse me, how do I get to the nearest pharmacy?"),
      regional=[("american", "Americans often say \"go straight\" and \"across from\" instead of \"straight on\" and \"opposite\".")]),

    S("lib-directions-in-a-building", "Finding a room in a large building", "directions", "A2",
      "Ask for directions inside a building and understand floors and signs.",
      "You are visiting a university for an exam and cannot find room B214.",
      """You: Sorry, could you tell me where room B214 is?
Student: Sure. Take the lift to the second floor, then turn right.
You: And then?
Student: Follow the signs for Block B. It's at the end of the corridor.
You: Great, thanks. Are there stairs as well?
Student: Yes, just behind the lift.""",
      [(N, "How do you ask politely?",
        ["Could you tell me where room B214 is?", "Where is room B214 is?", "Tell me B214."],
        "Embedded questions use normal word order: \"where room B214 is\"."),
       (MC, "What does \"at the end of the corridor\" mean?",
        ["Where the hall finishes.", "In the middle of the hall.", "Outside the building."],
        "A corridor is a long passage; the end is the last part."),
       (CC, "You want more information after the first step. What do you say?",
        ["And then?", "After?", "What more then?"],
        "\"And then?\" invites the next instruction."),
       (CO, "Choose the partner: \"Follow the ____ for Block B.\"",
        ["signs", "signals", "marks"],
        "Signs show directions in buildings.")],
      [("corridor", "a long passage in a building"),
       ("floor", "a level of a building")],
      ["could you tell me where", "turn right", "follow the signs"],
      ("You", "Ask a receptionist how to find the meeting room on the third floor.",
       "could you tell me", "Could you tell me how to get to the meeting room on the third floor?"),
      regional=[("american", "In American English, the second floor is one level above the ground.")]),

    S("lib-directions-by-car", "Giving directions to a driver", "directions", "B1",
      "Give clear driving directions to your home.",
      "A friend is driving to your house for the first time and calls you from a petrol station nearby.",
      """Friend: I'm at the petrol station on Hill Road. Where do I go from here?
You: Turn left out of the petrol station and keep going until you reach a roundabout.
Friend: OK, a roundabout.
You: Take the third exit, then it's the first right after the school.
Friend: What number are you?
You: Number twelve, the house with the blue door. You can park on the drive.""",
      [(N, "How do you give the first instruction?",
        ["Turn left out of the petrol station.", "You turn on the left of station.", "Left is the way."],
        "Use the imperative for directions: turn, take, keep going."),
       (MC, "What does \"keep going\" mean?",
        ["Continue in the same direction.", "Stop and wait.", "Turn around."],
        "\"Keep going\" means continue."),
       (CO, "Choose the partner: \"Take the third ____.\" (at a roundabout)",
        ["exit", "out", "door"],
        "At roundabouts you take an exit."),
       (MC, "What is \"the drive\" here?",
        ["The private area in front of a house where you park.", "A journey by car.", "A computer part."],
        "A drive (or driveway) is a private road or space in front of a house.")],
      [("roundabout", "a circular junction where cars go around"),
       ("petrol station", "a place where you buy fuel")],
      ["keep going", "take the third exit", "park on the drive"],
      ("You", "Give a friend directions from the bus stop to your flat.",
       "turn", "When you get off the bus, turn right and walk to the end of the street. My flat is above the bakery."),
      regional=[("american", "Americans say \"gas station\", \"traffic circle\" or \"rotary\", and \"driveway\".")]),

    S("lib-directions-lost-tourist", "Helping a lost tourist", "directions", "B1",
      "Offer help to a stranger and give simple directions.",
      "You see a tourist looking at a map, clearly confused. You offer to help.",
      """You: Hi, you look a bit lost. Can I help?
Tourist: Oh, thank you! I'm trying to find the old market.
You: You're not far. Go back the way you came, and turn right at the traffic lights.
Tourist: The traffic lights by the cafe?
You: Exactly. The market is just past the church. You can't miss it.
Tourist: Thanks so much!""",
      [(N, "How do you offer help?",
        ["You look a bit lost. Can I help?", "You are lost, yes?", "Lost person, what?"],
        "This is friendly and natural."),
       (MC, "What does \"Go back the way you came\" mean?",
        ["Return along the same street.", "Go home.", "Go to the beginning of the city."],
        "It means walk back along the route you have just taken."),
       (MC, "What does \"You can't miss it\" mean?",
        ["It's easy to see.", "You must not miss the bus.", "You will be late."],
        "It means the place is very easy to find."),
       (CO, "Choose the partner: \"turn right at the traffic ____\"",
        ["lights", "lamps", "signals"],
        "Traffic lights control cars at junctions.")],
      [("market", "a place where people buy and sell things"),
       ("church", "a building for Christian worship")],
      ["can i help", "go back the way you came", "you can't miss it"],
      ("You", "A tourist asks where the museum is. It is near. Give simple directions.",
       "you can't miss it", "It's very close. Walk straight ahead for two minutes. It's a big white building; you can't miss it.")),

    S("lib-directions-on-the-phone-delivery", "Guiding a delivery driver", "directions", "B2",
      "Give precise directions for a hard-to-find address.",
      "A delivery driver calls because they cannot find your building, which is behind another building and has no street sign.",
      """Driver: Hi, I'm outside number 40, but I can't see your entrance.
You: Ah, it's a bit tricky to find. We're actually behind number 40. Can you see a narrow passage on the left of the pharmacy?
Driver: Yes, the one with the green gate?
You: That's it. Go through the gate, and our door is the second one on the right.
Driver: Got it. Is there somewhere I can leave the van for five minutes?
You: There's a loading bay just in front of the pharmacy.""",
      [(MC, "What does \"it's a bit tricky to find\" mean?",
        ["It's not easy to find.", "It's a trick.", "It's very easy to find."],
        "Tricky means difficult."),
       (N, "How do you check what the driver can see?",
        ["Can you see a narrow passage on the left of the pharmacy?", "Look at the left.", "Find the passage, please, now."],
        "Asking about landmarks helps guide someone."),
       (CC, "The driver describes the right place. You confirm. What do you say?",
        ["That's it.", "That's this.", "It is that one it."],
        "\"That's it\" confirms something is correct."),
       (CO, "Choose the partner: \"a loading ____\"",
        ["bay", "place for lorry", "parking"],
        "A loading bay is a space where vehicles stop to load and unload.")],
      [("passage", "a narrow way between buildings"),
       ("van", "a vehicle for carrying goods")],
      ["a bit tricky to find", "that's it", "go through the gate"],
      ("You", "Tell a visitor that your office entrance is round the back of the building.",
       "round the back", "Our entrance is round the back of the building, next to the car park.")),

    # ---------------------------------------------------------------- requests
    S("lib-request-to-a-neighbour", "Asking a neighbour to keep the noise down", "requests", "B1",
      "Make a sensitive request politely and agree on a solution.",
      "Your neighbour often plays loud music late at night. You have an early start for work, so you knock on their door.",
      """You: Hi, sorry to bother you. I'm from the flat upstairs.
Neighbour: Oh, hi. Is everything OK?
You: It's about the music. I don't mind it during the day, but it's quite loud after eleven, and I have to get up at five.
Neighbour: Oh no, I had no idea it was that loud. Sorry about that.
You: No worries. Would you mind turning it down a bit after eleven?
Neighbour: Of course. Let me know if it's still a problem.""",
      [(N, "How do you start the conversation?",
        ["Hi, sorry to bother you. I'm from the flat upstairs.", "Your music is terrible.", "Stop the noise now."],
        "Starting politely makes it easier to discuss the problem."),
       (CC, "Make the request. Which sentence is best?",
        ["Would you mind turning it down a bit after eleven?", "Turn it off forever.", "You must stop music."],
        "\"Would you mind + -ing\" is a polite request."),
       (MC, "What does \"turn it down\" mean here?",
        ["Make it quieter.", "Refuse an offer.", "Turn it upside down."],
        "To turn down music means to reduce the volume."),
       (FI, "Which reply to an apology is relaxed and friendly?",
        ["No worries.", "Apology accepted, formally.", "Do not repeat this offence."],
        "\"No worries\" is informal and friendly.")],
      [("upstairs", "on a higher floor"),
       ("early start", "needing to begin work or a journey very early")],
      ["sorry to bother you", "i don't mind", "would you mind turning it down"],
      ("You", "Ask a neighbour politely not to park in front of your garage.",
       "would you mind", "Would you mind not parking in front of my garage? I need to get my car out early.")),

    S("lib-request-swap-shifts", "Asking a colleague to swap shifts", "requests", "B1",
      "Ask for a favour at work and offer something in return.",
      "You work in a restaurant. You have a family wedding on Saturday, but you are on the rota for that evening.",
      """You: Hi Jo, can I ask you a favour?
Jo: Sure, what is it?
You: I'm working on Saturday evening, but my cousin is getting married. Would you be able to swap shifts with me?
Jo: Hmm, I'm working Sunday lunch. Would you take that one instead?
You: Absolutely. That would be a huge help. I'll let the manager know.""",
      [(N, "How do you introduce the request?",
        ["Can I ask you a favour?", "I need you to do me.", "Give me a favour."],
        "\"Can I ask you a favour?\" prepares the listener."),
       (MC, "What does \"swap shifts\" mean?",
        ["Exchange working times.", "Change jobs.", "Stop working."],
        "A shift is a period of work; to swap is to exchange."),
       (CC, "Jo offers her Sunday shift. You accept enthusiastically. What do you say?",
        ["Absolutely. That would be a huge help.", "Maybe, I think about it.", "Sunday is bad but OK fine."],
        "Accepting warmly shows gratitude."),
       (CO, "Choose the partner: \"I'm on the ____ for Saturday.\" (the work schedule)",
        ["rota", "rotation", "rolling"],
        "A rota (US: schedule) lists who works when.")],
      [("shift", "a period of work"),
       ("rota", "a list showing who works at which time")],
      ["can i ask you a favour", "would you be able to", "a huge help"],
      ("You", "Ask a classmate if they could lend you their notes from yesterday's lecture.",
       "would you be able to", "Would you be able to lend me your notes from yesterday? I missed the lecture."),
      regional=[("american", "Americans say \"schedule\" rather than \"rota\".")]),

    S("lib-request-formal-letter-landlord", "Asking a landlord for a repair", "requests", "B2",
      "Make a formal request with a deadline and a clear description.",
      "The heating in your rented flat has not worked properly for a week, and it is winter. You write to your landlord.",
      """You (email): Dear Mr Hughes, I am writing about the heating in the flat, which has not been working properly since last Monday.
You (email): Two of the radiators stay cold even when the boiler is on.
You (email): Could you please arrange for an engineer to look at it as soon as possible, ideally by the end of this week?
You (email): I am available every afternoon to let them in.
Mr Hughes (reply): Thank you for letting me know. An engineer will visit on Thursday afternoon.""",
      [(N, "How do you state the purpose of a formal email?",
        ["I am writing about the heating in the flat.", "Heating is broken, fix it.", "Hey, the heating?"],
        "\"I am writing about/regarding ...\" is a standard formal opening."),
       (MC, "What does \"as soon as possible\" mean?",
        ["Very soon, without delay.", "Only if possible.", "Sometime next year."],
        "It means at the earliest moment."),
       (CO, "Choose the partner: \"Could you please ____ for an engineer to look at it?\"",
        ["arrange", "organise to", "make"],
        "To arrange for someone to do something is to organise it."),
       (RW, "Replace the awkward word: \"The radiators stay cold even when the boiler is open.\"",
        ["The radiators stay cold even when the boiler is on.", "The radiators stay cold even when the boiler is opened.", "The radiators stay cold even when the boiler is working on."],
        "Machines are on or off, not open.")],
      [("radiator", "a metal device that heats a room"),
       ("boiler", "a machine that heats water for a building")],
      ["i am writing about", "as soon as possible", "arrange for an engineer"],
      ("You", "Write a sentence asking your landlord to fix a leaking tap this week.",
       "could you please", "Could you please arrange for someone to fix the leaking kitchen tap this week?"),
      regional=[("american", "Americans say \"faucet\" more often than \"tap\".")]),

    S("lib-request-asking-for-a-reference", "Asking for a reference", "requests", "C1",
      "Make a request that takes someone's time and make it easy to say yes.",
      "You are applying for a master's programme and want to ask a former manager to write a reference for you.",
      """You (email): Dear Helen, I hope you're well. I'm applying for a master's in public health and wondered whether you might be willing to act as one of my referees.
You (email): You supervised my work on the vaccination campaign, so I think you could speak to my project management skills in particular.
You (email): The deadline is 15 May. I've attached my CV and the programme description to save you time.
You (email): I completely understand if you're too busy, and I'd be grateful either way.
Helen (reply): Dear Sam, I'd be delighted to. Please send me the form when you have it.""",
      [(N, "Which sentence makes the request politely?",
        ["I wondered whether you might be willing to act as one of my referees.", "Write me a reference.", "You have to be my referee."],
        "\"I wondered whether you might be willing to ...\" is very polite."),
       (MC, "What does \"speak to my project management skills\" mean here?",
        ["Describe and confirm my skills in that area.", "Talk to my skills directly.", "Teach me project management."],
        "To speak to something is to give information or evidence about it."),
       (CC, "Which sentence makes it easy for the person to say no?",
        ["I completely understand if you're too busy.", "You can't say no to me.", "Please don't refuse."],
        "Offering an easy way out shows respect for the person's time."),
       (MC, "Why does the writer attach a CV and programme description?",
        ["To save the referee time.", "To fill the email with files.", "To show the email is long."],
        "Providing materials makes the task easier.")],
      [("referee", "a person who writes a reference about you"),
       ("supervised", "watched over and directed someone's work")],
      ["wondered whether", "speak to my", "i'd be grateful either way"],
      ("You", "Ask a former teacher if they would be willing to write a reference for a job.",
       "willing", "I'm applying for a job at a museum and wondered whether you might be willing to write a short reference for me.")),

    S("lib-request-borrowing-the-car", "Asking a family member for a big favour", "requests", "B2",
      "Ask for something important, explain why and accept conditions.",
      "You need to move some furniture this weekend and want to borrow your sister's car, which she uses every day.",
      """You: I know it's a big ask, but could I borrow your car on Saturday morning?
Sister: What do you need it for?
You: I'm picking up a bookcase from a friend. I'd have it back by one, with a full tank.
Sister: OK, as long as you're careful. The back seat folds down, by the way.
You: Thanks so much. I owe you one.""",
      [(MC, "What does \"I know it's a big ask\" mean?",
        ["I know this is a lot to ask for.", "I know my question is long.", "I know you are big."],
        "\"A big ask\" is an informal noun phrase meaning a difficult request."),
       (N, "How do you make your request more acceptable?",
        ["I'd have it back by one, with a full tank.", "I'll return it whenever.", "I might keep it."],
        "Offering clear conditions shows you respect the favour."),
       (MC, "What does \"I owe you one\" mean?",
        ["I will do a favour for you in return.", "I owe you one euro.", "I have one of yours."],
        "It means you are grateful and will return the favour."),
       (CO, "Choose the partner: \"The back seat ____ down.\"",
        ["folds", "bends", "falls"],
        "Seats fold down to make more space.")],
      [("bookcase", "a piece of furniture with shelves for books"),
       ("tank", "the container for fuel in a car")],
      ["a big ask", "as long as", "i owe you one"],
      ("You", "Ask a friend if you can stay at their place for two nights next month.",
       "a big ask", "I know it's a big ask, but could I stay at yours for two nights next month? I'll cook dinner!")),

    # ---------------------------------------------------------------- apologies and disagreements
    S("lib-apology-for-being-late", "Apologising for being late", "disagreements", "A2",
      "Apologise for being late and give a short reason.",
      "You arrive fifteen minutes late to meet a friend at the cinema.",
      """You: I'm so sorry I'm late. The bus was stuck in traffic.
Friend: Don't worry. The film hasn't started yet.
You: I should have left earlier. Have you been waiting long?
Friend: Only about ten minutes. I got us some popcorn.
You: You're the best. Next time, the drinks are on me.""",
      [(N, "How do you apologise?",
        ["I'm so sorry I'm late.", "I am late, sorry for me.", "Sorry the late."],
        "\"I'm sorry I'm late\" is the standard apology."),
       (CC, "Your friend says \"Don't worry.\" What does it show?",
        ["They are not angry.", "They are very worried.", "They want you to leave."],
        "\"Don't worry\" accepts an apology."),
       (RW, "Replace the awkward word: \"I should have left more early.\"",
        ["I should have left earlier.", "I should have left most early.", "I should have left earliest."],
        "\"Early\" becomes \"earlier\" in the comparative."),
       (MC, "What does \"the drinks are on me\" mean?",
        ["I will pay for the drinks.", "I will spill the drinks.", "I will choose the drinks."],
        "\"It's on me\" means I will pay.")],
      [("traffic", "the cars and other vehicles on a road"),
       ("popcorn", "a snack made from heated corn")],
      ["i'm so sorry i'm late", "i should have left earlier", "the drinks are on me"],
      ("You", "You are ten minutes late for a meeting with a classmate. Apologise and give a reason.",
       "sorry i'm late", "Sorry I'm late, my train was delayed. Have you been waiting long?")),

    S("lib-apology-forgot-a-birthday", "Apologising for forgetting a birthday", "disagreements", "B1",
      "Make a sincere apology and suggest a way to make it up.",
      "You forgot your close friend's birthday yesterday. You call them the next day.",
      """You: I'm really sorry. I completely forgot your birthday yesterday. I feel terrible.
Friend: It's OK, these things happen.
You: No, it's not OK. You always remember mine. Let me make it up to you. Can I take you out for dinner this week?
Friend: That's sweet. Friday would be nice.
You: Friday it is. And happy belated birthday!""",
      [(N, "Which sentence sounds sincere?",
        ["I'm really sorry. I completely forgot. I feel terrible.", "Sorry, whatever.", "It's your fault for not reminding me."],
        "A sincere apology names the mistake and shows regret."),
       (MC, "What does \"make it up to you\" mean?",
        ["Do something nice to compensate.", "Invent a story.", "Put on make-up."],
        "To make it up to someone is to do something good after a mistake."),
       (MC, "What does \"belated\" mean?",
        ["Coming later than it should.", "Very happy.", "Very early."],
        "A belated birthday wish is a late one."),
       (CC, "Your friend chooses Friday. Confirm.",
        ["Friday it is.", "It is Friday is.", "Friday so be it."],
        "Saying the day followed by \"it is\" is a natural way to confirm a choice.")],
      [("terrible", "very bad"),
       ("belated", "late")],
      ["i completely forgot", "make it up to you", "happy belated birthday"],
      ("You", "You forgot to reply to a friend's message for a week. Apologise.",
       "i'm really sorry", "I'm really sorry I didn't reply. Things have been crazy at work, but that's no excuse.")),

    S("lib-disagreeing-with-a-colleague", "Disagreeing with a colleague's plan", "disagreements", "B2",
      "Disagree constructively and propose an alternative.",
      "In a team meeting, a colleague suggests sending a long newsletter to all customers every day. You think it will annoy people.",
      """Colleague: I think we should send the newsletter every day. More contact means more sales.
You: I can see the logic, but I'm not sure daily emails are the best approach. People might unsubscribe.
Colleague: Do you have any data on that?
You: Our last campaign lost about five percent of subscribers when we increased the frequency.
Colleague: That's a fair point.
You: What if we tried twice a week and compared the results after a month?""",
      [(N, "How do you disagree politely?",
        ["I can see the logic, but I'm not sure daily emails are the best approach.", "That's a terrible idea.", "No way."],
        "Acknowledge, then express doubt politely."),
       (MC, "What does \"That's a fair point\" mean?",
        ["Your argument is reasonable.", "That's not fair.", "That's a sharp point."],
        "It accepts that the other person's argument is valid."),
       (CC, "Suggest a compromise. Which sentence is best?",
        ["What if we tried twice a week and compared the results?", "Just do what I say.", "Forget the newsletter."],
        "\"What if we ...?\" proposes an alternative collaboratively."),
       (CO, "Choose the partner: \"to ____ the frequency\" (make it higher)",
        ["increase", "grow", "rise"],
        "You increase something; \"rise\" has no object.")],
      [("newsletter", "a regular email or paper with news"),
       ("unsubscribe", "to stop receiving emails from a list")],
      ["i can see the logic", "that's a fair point", "what if we"],
      ("You", "A friend wants to drive to a city centre at rush hour. Disagree and suggest the train.",
       "what if we", "I see your point, but traffic will be awful. What if we took the train instead?")),

    S("lib-handling-a-complaint-at-work", "Calming an upset customer", "disagreements", "C1",
      "Acknowledge feelings, avoid blame and move to a solution.",
      "You work at a gym. A member is angry because their class was cancelled without notice for the second time.",
      """Member: This is the second time my class has been cancelled at the last minute. It's ridiculous.
You: I completely understand why you're frustrated. You made time for it, and we let you down.
Member: Exactly. Nobody even sent a message.
You: You're right, and I'm sorry. Our instructor was ill, but we should have informed you straight away.
Member: So what are you going to do about it?
You: I'll add two free classes to your account, and I'll raise the issue of notifications with our manager today.""",
      [(N, "How do you respond first to an angry customer?",
        ["I completely understand why you're frustrated.", "Calm down.", "It's not my fault."],
        "Acknowledging feelings first often reduces tension."),
       (MC, "What does \"we let you down\" mean?",
        ["We disappointed you.", "We dropped you.", "We moved your class to a lower floor."],
        "To let someone down is to disappoint them."),
       (CC, "The member asks what you will do. Which reply is best?",
        ["I'll add two free classes to your account and raise the issue with our manager today.", "Nothing, sorry.", "Maybe later."],
        "Concrete actions show you take the complaint seriously."),
       (FI, "Which sentence avoids blaming others most professionally?",
        ["We should have informed you straight away.", "The instructor ruined everything.", "Management never tells me anything."],
        "Taking responsibility as an organisation is more professional than blaming individuals.")],
      [("cancelled", "stopped from happening"),
       ("notifications", "messages that tell you about something")],
      ["i completely understand why", "we let you down", "raise the issue"],
      ("You", "A customer complains that their food arrived cold. Respond and offer a solution.",
       "i completely understand", "I completely understand. I'm sorry about that; I'll ask the kitchen to prepare a fresh one right away.")),

    S("lib-agreeing-to-disagree", "Agreeing to disagree", "disagreements", "C2",
      "End a disagreement gracefully while keeping a good relationship.",
      "You and a friend have been debating for a while whether remote work is good for society. Neither of you is changing your mind.",
      """Friend: I just think offices are essential. People need face-to-face contact to build trust.
You: I hear you, and I don't deny that. I just think the benefits of flexibility outweigh the costs for most people.
Friend: We're going round in circles, aren't we?
You: We are. Let's agree to disagree. Either way, it's been a good discussion.
Friend: Definitely. Same time next week for round two?
You: You're on.""",
      [(MC, "What does \"We're going round in circles\" mean?",
        ["We keep repeating the same arguments.", "We are walking in a circle.", "We are getting dizzy."],
        "It means a discussion is not making progress."),
       (N, "How do you end the debate politely?",
        ["Let's agree to disagree.", "You're wrong and I'm right.", "This is pointless, bye."],
        "\"Agree to disagree\" accepts different opinions."),
       (MC, "What does \"outweigh\" mean?",
        ["Be more important than.", "Weigh less than.", "Be heavier than a person."],
        "If benefits outweigh costs, they are greater or more important."),
       (CC, "Your friend suggests another debate. You accept informally. What do you say?",
        ["You're on.", "You are on top.", "It is on you."],
        "\"You're on\" accepts a challenge or suggestion informally.")],
      [("essential", "absolutely necessary"),
       ("flexibility", "the ability to change easily")],
      ["i hear you", "going round in circles", "agree to disagree"],
      ("You", "End a friendly argument about football with a friend who supports a different team.",
       "agree to disagree", "We're never going to agree on this, are we? Let's just agree to disagree and watch the match.")),
]
