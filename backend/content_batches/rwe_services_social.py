"""Real-world English, part 4: social introductions, emergencies, banking and services, online
communication, meetings and presentations (25 drafts)."""
from content_batches.library import S

N, CC, RW, CE, FI, CO, MC = ("natural_expression", "complete_conversation", "replace_word", "correct_expression",
                             "formal_informal", "collocation", "meaning_in_context")

RWE_SERVICES_SOCIAL = [
    # ---------------------------------------------------------------- social introductions
    S("lib-meeting-at-a-party", "Meeting someone at a party", "meeting_people", "A1",
      "Introduce yourself and ask simple questions to keep a conversation going.",
      "You are at a friend's birthday party and you don't know many people. Someone stands next to you near the food.",
      """Guest: Hi, I'm Marta. How do you know Ben?
You: Hi, Marta, I'm Kenji. We work together. What about you?
Guest: We went to school together. Nice to meet you, Kenji.
You: Nice to meet you too. Have you tried the cake? It's really good.
Guest: Not yet, but I will now!""",
      [(N, "How do you introduce yourself?",
        ["Hi, I'm Kenji.", "Hi, I am called myself Kenji.", "My name it is Kenji."],
        "\"Hi, I'm (name)\" is the most common introduction."),
       (CC, "Marta says \"Nice to meet you.\" Reply.",
        ["Nice to meet you too.", "Nice to meet me too.", "Too nice to meet."],
        "Add \"too\" to return the greeting."),
       (MC, "Why does Marta ask \"How do you know Ben?\"",
        ["To start a conversation about your connection to the host.", "Because she doesn't know Ben.", "To ask for Ben's phone number."],
        "This is a common question at parties to find something in common."),
       (CO, "Choose the partner: \"We ____ to school together.\"",
        ["went", "made", "did"],
        "You go to school; the past is \"went\".")],
      [("party", "a social event with food, drinks and often music"),
       ("cake", "a sweet food baked in an oven")],
      ["how do you know", "nice to meet you", "what about you"],
      ("You", "Introduce yourself to someone at a party and ask how they know the host.",
       "how do you know", "Hi, I'm Sara. How do you know Julia?")),

    S("lib-introducing-two-people", "Introducing two friends", "meeting_people", "A2",
      "Introduce two people and give them something to talk about.",
      "You are with your friend Omar when you meet your colleague Lucy in the street. They have not met before.",
      """You: Lucy, this is my friend Omar. Omar, this is Lucy. We work together.
Lucy: Hi, Omar. Nice to meet you.
Omar: Nice to meet you too.
You: Omar has just moved here from Toronto. Lucy lived in Canada for a few years, didn't you?
Lucy: Yes, in Vancouver! How are you finding it here?
Omar: I love it, but I'm still getting used to the weather.""",
      [(N, "How do you introduce someone?",
        ["Lucy, this is my friend Omar.", "Lucy, he is Omar friend.", "Lucy, present you Omar."],
        "\"This is ...\" is used to introduce people."),
       (MC, "Why does the speaker mention that Lucy lived in Canada?",
        ["To give them something to talk about.", "To end the conversation.", "Because it's a secret."],
        "A shared topic helps a new conversation start."),
       (MC, "What does \"How are you finding it here?\" mean?",
        ["How do you like living here?", "How did you find your way here?", "Where are you staying?"],
        "\"How are you finding ...?\" asks about someone's experience."),
       (CO, "Choose the partner: \"I'm still getting ____ to the weather.\"",
        ["used", "use", "using"],
        "\"Get used to\" means become familiar with something.")],
      [("colleague", "a person you work with"),
       ("weather", "the conditions outside, such as rain or sun")],
      ["this is my friend", "how are you finding it", "getting used to"],
      ("You", "Introduce your sister to a classmate and mention something they have in common.",
       "this is", "Ana, this is my sister Clara. Clara, this is Ana. You both love climbing!")),

    S("lib-networking-event", "Joining a conversation at a networking event", "meeting_people", "B2",
      "Start a conversation with a stranger, find common ground and exchange contacts.",
      "You are at a professional networking event for people who work in renewable energy. You approach someone standing alone.",
      """You: Hi, do you mind if I join you? I don't know many people here.
Guest: Not at all. I'm Femi, I work in solar installation.
You: Nice to meet you, Femi. I'm Chloe, I'm a project manager at a wind farm company. How did you get into solar?
Guest: Pretty much by accident. I was an electrician and kept getting solar jobs.
You: That's interesting. We're actually looking for partners for a new project. Shall we exchange details?
Guest: Definitely. Here's my card.""",
      [(N, "How do you join someone politely?",
        ["Do you mind if I join you?", "I will join you now.", "Move, I'm coming."],
        "\"Do you mind if I ...?\" asks politely for permission."),
       (MC, "What does \"Not at all\" mean in reply to \"Do you mind?\"",
        ["No, I don't mind. Please join.", "No, you can't join.", "I don't know."],
        "\"Not at all\" means it is no problem."),
       (CC, "You want to keep in contact. What do you suggest?",
        ["Shall we exchange details?", "Give me all your information.", "Your number, please, now."],
        "\"Exchange details\" means swap contact information."),
       (CO, "Choose the partner: \"How did you ____ into solar?\" (start working in)",
        ["get", "come", "go"],
        "\"Get into\" a field means start working in it.")],
      [("networking", "meeting people who might be useful in your work"),
       ("electrician", "a person whose job is to install and repair electrical equipment")],
      ["do you mind if i join you", "not at all", "exchange details"],
      ("You", "At a conference, start a conversation with the person next to you.",
       "do you mind", "Hi, do you mind if I sit here? Have you been to this conference before?")),

    S("lib-meeting-your-partners-parents", "Meeting a partner's parents", "meeting_people", "B1",
      "Make a good first impression with polite, warm conversation.",
      "You are meeting your partner's parents for the first time at their home for Sunday lunch.",
      """Parent: Come in, come in! It's lovely to finally meet you.
You: Thank you for having me. It's lovely to meet you too. These are for you.
Parent: Oh, flowers! You shouldn't have.
You: Something smells delicious.
Parent: It's my mother's recipe. Make yourself at home.
You: Thank you. You have a beautiful garden.""",
      [(N, "What do you say when you arrive as a guest?",
        ["Thank you for having me.", "Thank you for taking me.", "Thanks for getting me."],
        "\"Thank you for having me\" thanks hosts for inviting you."),
       (MC, "What does \"You shouldn't have\" mean?",
        ["Thank you, that's very kind (you didn't need to).", "You did something wrong.", "Take the flowers back."],
        "It is a polite way to thank someone for a gift."),
       (MC, "What does \"Make yourself at home\" mean?",
        ["Relax and feel comfortable here.", "Go back to your home.", "Build a house."],
        "Hosts say this to make guests feel welcome."),
       (FI, "Which compliment is appropriate?",
        ["You have a beautiful garden.", "Your house is better than I expected.", "How much did this house cost?"],
        "A simple, sincere compliment is best.")],
      [("recipe", "instructions for cooking a dish"),
       ("garden", "an area of land next to a house with plants")],
      ["thank you for having me", "you shouldn't have", "make yourself at home"],
      ("You", "You arrive at a friend's home for dinner. Greet the host and give a small present.",
       "thank you for having me", "Hi! Thank you for having me. I brought some chocolates for dessert.")),

    S("lib-remembering-a-name", "Forgetting someone's name", "meeting_people", "B2",
      "Handle an awkward moment gracefully when you forget a name.",
      "At a conference, someone greets you warmly. You have met before, but you cannot remember their name.",
      """Guest: Hi! Great to see you again!
You: Hi! Lovely to see you too. I'm so sorry, your name has completely slipped my mind.
Guest: Don't worry, it's Diego. We met in Berlin last year.
You: Of course, Diego! You gave that talk on urban farming. How have you been?
Guest: Busy, but good. And you?
You: Same here. I've just started a new role, actually.""",
      [(N, "How do you admit you have forgotten a name politely?",
        ["I'm so sorry, your name has completely slipped my mind.", "Who are you?", "I don't remember you."],
        "This phrase is honest and polite."),
       (MC, "What does \"slipped my mind\" mean?",
        ["I forgot it.", "I hurt my head.", "I said it wrongly."],
        "If something slips your mind, you forget it."),
       (CC, "Show you remember the person now. What do you say?",
        ["Of course, Diego! You gave that talk on urban farming.", "Oh, OK.", "Never heard of you."],
        "Mentioning a detail shows you remember them."),
       (CO, "Choose the partner: \"to ____ a talk\" (present it)",
        ["give", "make", "say"],
        "You give a talk or a presentation.")],
      [("conference", "a large meeting where people discuss a subject"),
       ("role", "a job or position")],
      ["great to see you again", "slipped my mind", "how have you been"],
      ("You", "You meet someone whose name you have forgotten. Apologise and ask.",
       "slipped my mind", "I'm so sorry, your name has slipped my mind. Could you remind me?")),

    # ---------------------------------------------------------------- emergencies
    S("lib-calling-an-ambulance", "Calling for an ambulance", "emergencies", "B1",
      "Give essential information clearly in an emergency call.",
      "An older man has fallen in the street and is not moving much. You call the emergency number.",
      """Operator: Emergency. Which service do you need?
You: An ambulance, please. A man has fallen and hit his head.
Operator: Is he conscious and breathing?
You: Yes, he's conscious and breathing, but he's bleeding from his head.
Operator: What's the exact address?
You: Outside the post office on King Street, near the corner of Bridge Road.
Operator: An ambulance is on its way. Stay with him and don't move him.""",
      [(N, "What do you say first?",
        ["An ambulance, please. A man has fallen and hit his head.", "Hello, how are you today?", "I think maybe something is wrong."],
        "Say which service you need and what happened."),
       (MC, "What does \"conscious\" mean?",
        ["Awake and aware.", "Very worried.", "Asleep."],
        "A conscious person is awake and can respond."),
       (CC, "The operator asks for the address. Which answer is most helpful?",
        ["Outside the post office on King Street, near the corner of Bridge Road.", "Near some shops.", "In the city."],
        "Give a street name and a landmark."),
       (MC, "What does \"on its way\" mean?",
        ["Coming now.", "Waiting at the hospital.", "Lost."],
        "\"On its way\" means it has left and is coming.")],
      [("ambulance", "a vehicle that takes ill or injured people to hospital"),
       ("bleeding", "losing blood")],
      ["which service do you need", "conscious and breathing", "on its way"],
      ("You", "You see a car accident. Call for help and give the location.",
       "ambulance", "I need an ambulance, please. There's been a car accident on the bridge near the station."),
      regional=[("international", "Emergency numbers differ: 112 in the EU, 999 in the UK, 911 in the US and Canada, 000 in Australia.")]),

    S("lib-reporting-a-theft", "Reporting a theft", "emergencies", "B1",
      "Report a stolen item to the police and describe what happened.",
      "Your wallet was stolen on the metro. You go to a police station to report it.",
      """Officer: How can I help you?
You: I'd like to report a theft. My wallet was stolen on the metro about an hour ago.
Officer: Did you see who took it?
You: No. It was very crowded. I only noticed when I got off.
Officer: What was in it?
You: My ID card, two bank cards and about forty euros. I've already cancelled the cards.
Officer: Good. I'll give you a crime reference number for your insurance.""",
      [(N, "How do you start the report?",
        ["I'd like to report a theft.", "I am stolen.", "Someone stole, help."],
        "\"I'd like to report a ...\" is the usual phrase."),
       (RW, "Replace the awkward word: \"My wallet was robbed on the metro.\"",
        ["My wallet was stolen on the metro.", "My wallet was robbering on the metro.", "My wallet was thieved on the metro."],
        "Things are stolen; people and places are robbed."),
       (MC, "Why does the officer give you a reference number?",
        ["You need it for an insurance claim.", "It is your new bank card.", "It is the thief's number."],
        "Insurers usually ask for a police reference."),
       (CO, "Choose the partner: \"I've already ____ the cards.\" (stopped them working)",
        ["cancelled", "closed down", "deleted"],
        "You cancel (or block) bank cards.")],
      [("theft", "the crime of stealing"),
       ("crowded", "full of people")],
      ["i'd like to report", "i only noticed when", "crime reference number"],
      ("You", "Report to the police that your bike was stolen outside your flat.",
       "report", "I'd like to report a theft. My bike was stolen from outside my flat last night.")),

    S("lib-fire-alarm-at-work", "A fire alarm at work", "emergencies", "A2",
      "Follow and give simple safety instructions.",
      "The fire alarm goes off in your office. A new colleague does not know what to do.",
      """New colleague: What's that noise?
You: It's the fire alarm. We need to leave the building now.
New colleague: Should I take my laptop?
You: No, leave everything. Use the stairs, not the lift.
New colleague: Where do we go?
You: To the meeting point in the car park. Follow me.""",
      [(N, "How do you tell someone what to do?",
        ["We need to leave the building now.", "Maybe we can go outside later.", "The building is leaving."],
        "Clear, direct instructions are best in an emergency."),
       (MC, "Why do you use the stairs and not the lift in a fire?",
        ["The lift may stop working.", "The stairs are faster to clean.", "The lift is only for managers."],
        "Lifts are unsafe in a fire."),
       (CO, "Choose the partner: \"The fire alarm ____ off.\" (started ringing)",
        ["went", "came", "rang out"],
        "An alarm goes off when it starts making a noise."),
       (CC, "Your colleague asks where to go. Give a clear answer.",
        ["To the meeting point in the car park. Follow me.", "Somewhere outside, I don't know.", "Anywhere."],
        "Telling people exactly where to go keeps them safe.")],
      [("alarm", "a loud signal that warns of danger"),
       ("meeting point", "the place where people gather after leaving a building")],
      ["we need to leave", "leave everything", "follow me"],
      ("You", "The fire alarm rings in a hotel. Tell your friend what to do.",
       "leave", "That's the fire alarm. Leave your things and come with me, we need to use the stairs.")),

    S("lib-lost-child", "A lost child in a shopping centre", "emergencies", "B2",
      "Get help quickly and describe a person accurately.",
      "You are in a shopping centre with your six-year-old nephew. You turn around and he has gone.",
      """You: Excuse me, I need help. I've lost my nephew. He was right next to me a minute ago.
Security guard: Stay calm. What does he look like?
You: He's six, about this tall, with short curly hair. He's wearing a red jacket and blue trainers.
Security guard: What's his name?
You: Leo. He likes the toy shop on the second floor, so he might have gone there.
Security guard: I'll put out an announcement and send someone to the toy shop now.""",
      [(N, "How do you get attention quickly?",
        ["Excuse me, I need help. I've lost my nephew.", "Hello, could I perhaps ask something?", "Help, help, help."],
        "State the problem immediately."),
       (CC, "The guard asks what he looks like. Which answer is most useful?",
        ["He's six, about this tall, with short curly hair and a red jacket.", "He's normal.", "He's a child."],
        "Give age, height, hair and clothes."),
       (MC, "What does \"he might have gone there\" mean?",
        ["Perhaps he went there.", "He definitely went there.", "He must not go there."],
        "\"Might have + past participle\" shows a possibility in the past."),
       (CO, "Choose the partner: \"to ____ out an announcement\"",
        ["put", "give", "make"],
        "To put out an announcement is to broadcast it.")],
      [("nephew", "the son of your brother or sister"),
       ("trainers", "sports shoes")],
      ["i need help", "what does he look like", "he might have gone"],
      ("You", "Describe a friend you have lost at a concert to a security guard.",
       "wearing", "My friend is tall with long dark hair, and she's wearing a yellow T-shirt and jeans."),
      regional=[("american", "Americans say \"sneakers\" and \"mall\".")]),

    S("lib-power-cut-at-home", "A power cut at home", "emergencies", "B1",
      "Find out what is happening during a power cut and ask about safety.",
      "There is a power cut in your building at night. You knock on your neighbour's door to find out more.",
      """You: Hi, sorry to disturb you. Has your power gone off too?
Neighbour: Yes, the whole street is out. I've just called the electricity company.
You: Did they say how long it would take?
Neighbour: They're hoping to restore it within two hours.
You: OK. Do you have a torch I could borrow? Mine needs new batteries.
Neighbour: Sure, take this one. Keep the fridge closed so the food stays cold.""",
      [(N, "How do you ask if the neighbour has the same problem?",
        ["Has your power gone off too?", "Is your power gone?", "Power off you too?"],
        "\"Has your power gone off?\" is natural."),
       (MC, "What does \"the whole street is out\" mean?",
        ["Every building in the street has no electricity.", "Everyone is outside.", "The street is closed."],
        "\"Out\" here means without power."),
       (CO, "Choose the partner: \"to ____ the power\" (bring it back)",
        ["restore", "return back", "repair"],
        "Companies restore power or service."),
       (CC, "Ask to borrow a light. Which sentence is best?",
        ["Do you have a torch I could borrow?", "Give me light.", "Torch please now."],
        "A polite borrowing request.")],
      [("power cut", "a period when there is no electricity"),
       ("torch", "a small portable electric light")],
      ["sorry to disturb you", "has your power gone off", "restore it"],
      ("You", "The water in your flat has stopped. Ask your neighbour if they have the same problem.",
       "too", "Hi, sorry to disturb you. Has your water stopped too?"),
      regional=[("american", "Americans say \"power outage\" and \"flashlight\".")]),

    # ---------------------------------------------------------------- banking and services
    S("lib-opening-a-bank-account", "Opening a bank account", "services", "B1",
      "Ask about account options and the documents you need.",
      "You have moved to a new country for work and want to open a bank account.",
      """Bank clerk: Good morning. How can I help?
You: I'd like to open a current account. I've just moved here for work.
Clerk: Of course. Do you have proof of address and some ID?
You: I have my passport and my rental contract. Is that enough?
Clerk: Yes, that's fine. Are there any fees you'd like to ask about?
You: Is there a monthly fee for the basic account?
Clerk: No, the basic account is free.""",
      [(N, "How do you say what you want?",
        ["I'd like to open a current account.", "I want to make a bank.", "Open me account."],
        "\"I'd like to open an account\" is the standard phrase."),
       (MC, "What is \"proof of address\"?",
        ["A document that shows where you live.", "A map of the bank.", "Your email address."],
        "Banks ask for a bill or contract with your address."),
       (CC, "Ask about costs. Which question is best?",
        ["Is there a monthly fee for the basic account?", "How much money do you want from me?", "Is it expensive or what?"],
        "A specific question about fees is clear."),
       (CO, "Choose the partner: \"a current ____\"",
        ["account", "count", "bank"],
        "A current account (US: checking account) is for everyday money.")],
      [("current account", "a bank account for everyday payments"),
       ("fee", "money you pay for a service")],
      ["i'd like to open", "proof of address", "monthly fee"],
      ("You", "Ask a bank clerk what documents you need to open an account.",
       "documents", "Hello, I'd like to open an account. What documents do I need to bring?"),
      regional=[("american", "Americans say \"checking account\" instead of \"current account\".")]),

    S("lib-card-blocked", "A blocked bank card", "services", "B1",
      "Explain a problem with your card and ask the bank to fix it.",
      "Your card has been declined in a shop. You call your bank.",
      """You: Hello. My card was just declined, but I have money in my account.
Agent: I'm sorry about that. For security, could you confirm your date of birth?
You: Yes, it's the fourteenth of May, 1992.
Agent: Thank you. I can see we blocked your card because of an unusual payment abroad.
You: Ah, that was me. I booked a hotel online yesterday.
Agent: I'll unblock it now. You should be able to use it in a few minutes.""",
      [(N, "How do you explain the problem?",
        ["My card was just declined, but I have money in my account.", "My card is refusing.", "Card no work."],
        "\"Declined\" is the word for a refused card payment."),
       (MC, "Why did the bank block the card?",
        ["It saw an unusual payment abroad.", "It was stolen.", "The card was too old."],
        "Banks block cards when they see unusual activity."),
       (CC, "The payment was yours. Explain.",
        ["Ah, that was me. I booked a hotel online.", "Not me, maybe a ghost.", "I don't know anything."],
        "Confirming the payment helps the bank unblock your card."),
       (CO, "Choose the partner: \"to ____ your date of birth\"",
        ["confirm", "approve", "agree"],
        "Banks ask you to confirm details for security.")],
      [("declined", "refused"),
       ("abroad", "in another country")],
      ["my card was just declined", "for security", "unblock it"],
      ("You", "Call your bank because you think someone has used your card without permission.",
       "i'd like to report", "Hello, I'd like to report some payments on my card that I didn't make.")),

    S("lib-at-the-post-office", "Sending a parcel abroad", "services", "A2",
      "Send a parcel and choose a delivery option.",
      "You want to send a birthday present to your brother in another country.",
      """Clerk: Hello. What can I do for you?
You: I'd like to send this parcel to Canada, please.
Clerk: What's inside?
You: A book and a scarf. It's a present.
Clerk: Would you like standard or tracked delivery?
You: How long does standard take?
Clerk: About ten working days. Tracked is five days and costs eight euros more.
You: I'll go for tracked, please.""",
      [(N, "How do you say what you want?",
        ["I'd like to send this parcel to Canada.", "I send parcel Canada.", "Parcel go Canada."],
        "\"I'd like to send ... to ...\" is natural."),
       (MC, "What does \"tracked delivery\" mean?",
        ["You can follow where the parcel is online.", "It goes by train.", "It is delivered to a track."],
        "Tracked delivery gives you a tracking number."),
       (MC, "What are \"working days\"?",
        ["Days that are not weekends or holidays.", "Days when you work.", "Long days."],
        "Working days are usually Monday to Friday, excluding holidays."),
       (CO, "Choose the partner: \"I'll go ____ tracked.\" (choose)",
        ["for", "to", "with on"],
        "To go for something means to choose it.")],
      [("parcel", "a package sent by post"),
       ("scarf", "a long piece of cloth worn around the neck")],
      ["i'd like to send", "tracked delivery", "i'll go for"],
      ("You", "Ask how much it costs to send a letter to Spain.",
       "how much", "How much does it cost to send a letter to Spain?"),
      regional=[("american", "Americans say \"package\" more often than \"parcel\".")]),

    S("lib-hairdresser", "At the hairdresser's", "services", "A2",
      "Explain how you want your hair cut.",
      "You go to a hairdresser's for a haircut. You want a small change, not a completely new style.",
      """Hairdresser: What would you like today?
You: Just a trim, please. About two centimetres off the length.
Hairdresser: Would you like a fringe?
You: No, thanks. Could you keep it the same at the front?
Hairdresser: Sure. How about the sides?
You: A little shorter, but not too short.""",
      [(MC, "What is a \"trim\"?",
        ["A small cut to tidy your hair.", "A very short haircut.", "Colouring your hair."],
        "A trim removes only a little hair."),
       (N, "How do you explain you don't want a big change?",
        ["Just a trim, please.", "Cut everything.", "Make it different totally."],
        "\"Just a trim\" means only a small cut."),
       (CC, "The hairdresser asks about the sides. Give a clear answer.",
        ["A little shorter, but not too short.", "Do it.", "Sides yes."],
        "Clear limits help the hairdresser."),
       (CO, "Choose the partner: \"two centimetres ____ the length\"",
        ["off", "from out", "down"],
        "\"Take something off\" means remove an amount.")],
      [("hairdresser", "a person who cuts and styles hair"),
       ("fringe", "short hair cut across the forehead")],
      ["just a trim", "keep it the same", "not too short"],
      ("You", "Tell the hairdresser you want your hair a bit shorter at the back.",
       "a bit shorter", "Could you make it a bit shorter at the back, please?"),
      regional=[("american", "Americans say \"bangs\" instead of \"fringe\".")]),

    S("lib-disputing-a-charge", "Disputing a charge on a bill", "services", "C1",
      "Challenge a charge firmly, using facts, and escalate if needed.",
      "Your mobile phone bill includes a charge for international calls you did not make. The first agent could not help, so you call again.",
      """You: Hello. I've already called about this once, so I'd like to resolve it today if possible.
Agent: I'll do my best. What's the issue?
You: My bill includes forty-five pounds for international calls on the 3rd, but I was asleep at home and my phone was off.
Agent: I can see the charge. Unfortunately, our system shows the calls as valid.
You: I understand, but I'd like to dispute it formally. Could you escalate this to a supervisor?
Agent: Of course. I'll open a formal complaint and the charge will be on hold while it's investigated.""",
      [(N, "How do you show this is your second call?",
        ["I've already called about this once, so I'd like to resolve it today.", "I'm angry, again.", "You people never fix anything."],
        "Stating the history calmly adds urgency without rudeness."),
       (MC, "What does \"dispute it formally\" mean?",
        ["Officially say that the charge is wrong.", "Pay it immediately.", "Argue loudly on the phone."],
        "A formal dispute is an official complaint about a charge."),
       (CC, "The agent can't help. Ask for the next level.",
        ["Could you escalate this to a supervisor?", "Give me your boss now.", "Get someone better."],
        "To escalate means pass a problem to someone more senior."),
       (MC, "What does \"on hold\" mean here?",
        ["Paused, not active for now.", "Waiting on the telephone.", "Cancelled forever."],
        "A charge on hold is temporarily stopped.")],
      [("supervisor", "a person who manages other workers"),
       ("investigated", "examined carefully to find the truth")],
      ["resolve it today", "dispute it formally", "escalate this"],
      ("You", "A shop refuses to refund you for a faulty product. Ask politely to speak to someone more senior.",
       "escalate", "I understand you can't do it, but could you escalate this to a manager, please?")),

    # ---------------------------------------------------------------- online communication
    S("lib-group-chat-etiquette", "A message to a group chat", "online", "A2",
      "Write a short, clear message to a group and reply to others.",
      "You are in a group chat with parents from your child's class. You want to ask about a school trip.",
      """You (message): Hi everyone! Does anyone know what time the bus leaves for the zoo trip on Friday?
Parent 1 (message): Hi! It leaves at 8.30, but the kids should be at school by 8.15.
You (message): Thanks! Do they need to bring lunch?
Parent 2 (message): Yes, a packed lunch and a water bottle.
You (message): Perfect, thanks so much.""",
      [(N, "How do you start a question to a group?",
        ["Hi everyone! Does anyone know what time the bus leaves?", "Bus time?", "Tell me the bus time."],
        "\"Does anyone know ...?\" asks the whole group politely."),
       (MC, "What is a \"packed lunch\"?",
        ["Food you bring from home.", "Lunch from a restaurant.", "A very big lunch."],
        "A packed lunch is food prepared at home to eat later."),
       (FI, "Which reply is the friendliest for a group chat?",
        ["Perfect, thanks so much.", "Received.", "Information noted."],
        "Short, warm replies suit group chats."),
       (CO, "Choose the partner: \"the kids should be at school ____ 8.15\"",
        ["by", "until", "since"],
        "\"By\" means not later than.")],
      [("trip", "a visit to a place and back"),
       ("zoo", "a park where wild animals are kept")],
      ["hi everyone", "does anyone know", "packed lunch"],
      ("You", "Write a message to a group of friends asking who is coming to a picnic on Sunday.",
       "does anyone", "Hi everyone! Who's coming to the picnic on Sunday? Does anyone want a lift?")),

    S("lib-video-call-etiquette", "Starting a video call", "online", "B1",
      "Manage the start of a video call and technical issues.",
      "You are joining a video call with colleagues from three countries. Someone's microphone is causing problems.",
      """You: Hi everyone, can you all see and hear me?
Kim: Yes, loud and clear.
You: Great. Before we start, could everyone mute their microphones when they're not speaking?
Raj: Sorry, I think there's an echo on my side.
You: No problem. Raj, could you try turning your camera off to save bandwidth?
Raj: Is that better?
You: Much better. Let's get started.""",
      [(MC, "What does \"loud and clear\" mean?",
        ["I can hear you very well.", "You are too loud.", "Your camera is clear."],
        "It means the sound is good."),
       (N, "How do you ask people to mute?",
        ["Could everyone mute their microphones when they're not speaking?", "Shut up, everybody.", "Microphone off now."],
        "A polite \"Could everyone ...?\" request."),
       (MC, "What is \"bandwidth\"?",
        ["The amount of data an internet connection can carry.", "The size of a screen.", "A music group."],
        "Low bandwidth can make video calls freeze."),
       (CO, "Choose the partner: \"Let's get ____.\"",
        ["started", "starting", "start"],
        "\"Let's get started\" means let's begin.")],
      [("microphone", "a device that records your voice"),
       ("echo", "a sound you hear again after it bounces back")],
      ["can you all see and hear me", "loud and clear", "let's get started"],
      ("You", "Start a video call and check that everyone can hear you.",
       "can you hear me", "Hi everyone, can you hear me OK? Let's get started.")),

    S("lib-online-review", "Writing a fair online review", "online", "B2",
      "Write a balanced review with specific details.",
      "You stayed at a guesthouse last week. The room was excellent, but breakfast was disappointing. You write a review.",
      """You (review): We stayed for three nights in May. The room was spotless and the bed was really comfortable.
You (review): The staff were friendly and gave us great tips for local restaurants.
You (review): The only downside was breakfast, which was quite limited for the price.
You (review): Overall, I'd recommend it, especially if you're planning to eat out.
Owner (reply): Thank you for your feedback. We're adding more options to our breakfast menu.""",
      [(N, "How do you mention a negative point fairly?",
        ["The only downside was breakfast, which was quite limited.", "Breakfast was the worst thing ever.", "Never go there."],
        "Specific, balanced criticism is more useful and fair."),
       (MC, "What does \"spotless\" mean?",
        ["Completely clean.", "Without lights.", "Full of spots."],
        "Spotless means perfectly clean."),
       (CC, "Finish the review with a recommendation.",
        ["Overall, I'd recommend it.", "In total, I recommend it to do.", "Finally recommend."],
        "\"Overall, I'd recommend it\" sums up your opinion."),
       (CO, "Choose the partner: \"to ____ out\" (have meals in restaurants)",
        ["eat", "dine on", "food"],
        "To eat out means to eat in a restaurant.")],
      [("guesthouse", "a small hotel, often in a private house"),
       ("downside", "a disadvantage")],
      ["the only downside", "overall, i'd recommend it", "eat out"],
      ("You", "Write two sentences of a review of a cafe: one positive point and one negative point.",
       "the only downside", "The coffee was excellent and the staff were friendly. The only downside was the noise at lunchtime.")),

    S("lib-replying-to-a-scam", "Spotting a suspicious message", "online", "B2",
      "Recognise a suspicious message and respond safely.",
      "You receive a text message that says it is from your bank and asks you to click a link. You call your sister, who works in IT.",
      """You: I've just had a text saying my bank account is locked and I need to click a link to unlock it.
Sister: Don't click it. That sounds like a scam.
You: How can you tell?
Sister: Banks don't ask you to log in through a text link. And they wouldn't threaten to close your account within an hour.
You: So what should I do?
Sister: Delete it, and if you're worried, call the number on the back of your card.""",
      [(MC, "What is a \"scam\"?",
        ["A dishonest trick to get money or information.", "A type of bank account.", "A security update."],
        "A scam tries to cheat people."),
       (N, "How do you ask how someone knows something?",
        ["How can you tell?", "How do you tell it?", "What you say to know?"],
        "\"How can you tell?\" asks what the signs are."),
       (CC, "Your sister gives advice. Which reply asks for the next step?",
        ["So what should I do?", "So what I must?", "And now how?"],
        "\"What should I do?\" asks for advice."),
       (CO, "Choose the partner: \"to ____ in\" (enter your account)",
        ["log", "sign up", "come"],
        "To log in is to enter your username and password.")],
      [("link", "a word or picture you click to go to a web page"),
       ("threaten", "to say that something bad will happen")],
      ["that sounds like a scam", "how can you tell", "what should i do"],
      ("You", "A friend tells you they won a prize in an email from a stranger. Warn them.",
       "sounds like a scam", "That sounds like a scam. Don't click anything, and don't give them your details.")),

    S("lib-online-forum-question", "Asking for help on a forum", "online", "B1",
      "Ask a clear question online with useful details.",
      "Your laptop has become very slow. You post a question on a technology help forum.",
      """You (post): Hi all. My laptop has become really slow over the last month. It takes about five minutes to start.
You (post): It's three years old and I haven't installed anything new. Any ideas what might be causing it?
User (reply): Have you checked how much free space is left on the hard drive?
You (post): Good question. It's almost full, actually.
User (reply): That could be it. Try deleting files you don't need and restart.""",
      [(N, "How do you ask for suggestions?",
        ["Any ideas what might be causing it?", "Fix it for me.", "Why slow?"],
        "\"Any ideas ...?\" invites suggestions."),
       (MC, "Why does the writer mention the laptop's age and new software?",
        ["To give useful details for the answer.", "To show off.", "To make the post long."],
        "Details help others find the cause."),
       (MC, "What does \"That could be it\" mean?",
        ["That might be the reason.", "That is definitely wrong.", "That is the end."],
        "\"That could be it\" suggests a likely cause."),
       (CO, "Choose the partner: \"free ____ on the hard drive\"",
        ["space", "place", "room"],
        "Computers have free space or storage.")],
      [("forum", "a website where people discuss a subject"),
       ("hard drive", "the part of a computer that stores files")],
      ["hi all", "any ideas", "that could be it"],
      ("You", "Ask an online forum for help because your phone battery runs out very quickly.",
       "any ideas", "Hi all, my phone battery runs out by lunchtime. Any ideas what might be causing it?")),

    # ---------------------------------------------------------------- meetings and presentations
    S("lib-chairing-a-meeting", "Chairing a short meeting", "meetings", "B2",
      "Open a meeting, keep to the agenda and close with actions.",
      "You are chairing a thirty-minute team meeting about an office move.",
      """You: Right, shall we get started? There are three items on the agenda.
You: First, the moving date. Eva, could you update us?
Eva: Yes, the move is confirmed for the 20th.
Leo: Sorry, could I just add something about parking?
You: Good point, Leo, but can we come back to that under item three?
You: To sum up, Eva will send the floor plan and Leo will check parking. Thanks, everyone.""",
      [(N, "How do you open the meeting?",
        ["Right, shall we get started?", "Meeting start now.", "Everybody quiet."],
        "\"Shall we get started?\" is friendly and natural."),
       (CC, "Someone raises a topic too early. Keep to the agenda politely.",
        ["Good point, but can we come back to that under item three?", "Not now.", "That's not important."],
        "Acknowledge the point and say when it will be discussed."),
       (MC, "What does \"To sum up\" introduce?",
        ["A short summary of the main points.", "A maths calculation.", "A new topic."],
        "\"To sum up\" introduces a summary."),
       (CO, "Choose the partner: \"items on the ____\"",
        ["agenda", "programme", "diary"],
        "A meeting's list of topics is the agenda.")],
      [("agenda", "a list of topics for a meeting"),
       ("floor plan", "a drawing of the layout of a building floor")],
      ["shall we get started", "come back to that", "to sum up"],
      ("You", "Close a meeting by summarising who will do what.",
       "to sum up", "To sum up, Ana will book the venue and I'll send the invitations by Friday.")),

    S("lib-presenting-a-chart", "Describing a chart in a presentation", "presentations", "B2",
      "Describe trends in data clearly and accurately.",
      "You are presenting your company's quarterly sales to the management team using a line chart.",
      """You: As you can see on this chart, sales rose steadily in the first quarter.
You: They peaked in April at around 1.2 million and then fell slightly in May.
Manager: What caused the drop?
You: Mainly a supply problem with one product. It has since been resolved.
You: Overall, sales are up twelve percent compared with the same period last year.""",
      [(N, "How do you direct the audience to the visual?",
        ["As you can see on this chart, ...", "Look the chart.", "Chart is here."],
        "This phrase is common in presentations."),
       (MC, "What does \"peaked\" mean?",
        ["Reached the highest point.", "Fell sharply.", "Stayed the same."],
        "A peak is the highest point."),
       (RW, "Replace the awkward word: \"Sales raised steadily in the first quarter.\"",
        ["Sales rose steadily in the first quarter.", "Sales risen steadily in the first quarter.", "Sales raising steadily in the first quarter."],
        "\"Rise\" (rose, risen) has no object; \"raise\" needs one."),
       (CO, "Choose the partner: \"compared ____ the same period last year\"",
        ["with", "than", "at"],
        "\"Compared with\" (or \"to\") introduces the comparison.")],
      [("quarter", "a period of three months"),
       ("steadily", "gradually and regularly")],
      ["as you can see", "rose steadily", "compared with"],
      ("You", "Describe a simple trend: website visits went up in June and down in July.",
       "rose", "Website visits rose sharply in June and then fell slightly in July.")),

    S("lib-handling-questions", "Handling difficult questions after a talk", "presentations", "C1",
      "Answer a challenging question honestly, including when you don't know.",
      "You have just presented a proposal to introduce a four-day working week. A senior manager asks a difficult question.",
      """Manager: How will we maintain customer service if everyone is off on Fridays?
You: That's a very fair question. In the pilot, teams split their days off, so the office is staffed five days a week.
Manager: And what about productivity? Do you have figures?
You: The early data shows no drop in output, but I'd be careful about drawing firm conclusions from three months.
Manager: What would you need to be sure?
You: Honestly, I don't have a definite answer yet. I'd suggest extending the pilot and I'll come back to you with a full analysis in June.""",
      [(N, "How do you acknowledge a difficult question?",
        ["That's a very fair question.", "That's a stupid question.", "I already said that."],
        "Acknowledging a question shows respect and gives you time to think."),
       (MC, "What does \"drawing firm conclusions\" mean?",
        ["Making definite decisions from evidence.", "Making a drawing.", "Ending the presentation."],
        "To draw a conclusion is to decide something based on evidence."),
       (CC, "You don't know the answer. Respond professionally.",
        ["Honestly, I don't have a definite answer yet. I'll come back to you with a full analysis.", "I know everything about it.", "Ask someone else."],
        "Being honest and offering a follow-up builds credibility."),
       (CO, "Choose the partner: \"to ____ the pilot\" (make it longer)",
        ["extend", "lengthen up", "widen"],
        "You extend a project or deadline.")],
      [("pilot", "a small test before a full launch"),
       ("productivity", "how much work is done in a period of time")],
      ["that's a very fair question", "drawing firm conclusions", "come back to you"],
      ("You", "After your talk, someone asks a question you can't answer. Respond honestly.",
       "come back to you", "That's a good question. I'm not sure, but I'll check and come back to you by email.")),

    S("lib-meeting-summary-email", "Sending meeting minutes", "meetings", "B2",
      "Write a short summary of decisions and actions after a meeting.",
      "You took notes in a client meeting and now send a short summary to everyone who attended.",
      """You (email): Hi all, thanks for your time today. Here's a quick summary of what we agreed.
You (email): 1. The launch date will move to 10 October.
You (email): 2. Maya will share the revised budget by Wednesday.
You (email): 3. We'll meet again on 2 October to review progress.
You (email): Please let me know if I've missed anything.
You (email): Best, Jonas
Maya (reply): Thanks, Jonas. All correct from my side.""",
      [(N, "How do you introduce the summary?",
        ["Here's a quick summary of what we agreed.", "Below is everything.", "Agreed things list."],
        "This sentence is clear and friendly."),
       (MC, "What does \"All correct from my side\" mean?",
        ["Everything is right as far as I'm concerned.", "My side of the room is correct.", "I disagree."],
        "\"From my side\" means from my point of view."),
       (CC, "Which closing sentence invites corrections?",
        ["Please let me know if I've missed anything.", "No questions please.", "This is final."],
        "It invites people to add or correct points."),
       (CO, "Choose the partner: \"Maya will ____ the revised budget.\"",
        ["share", "divide", "split"],
        "To share a document is to send it to others.")],
      [("summary", "a short description of the main points"),
       ("budget", "a plan of how much money will be spent")],
      ["here's a quick summary", "let me know if i've missed anything", "from my side"],
      ("You", "Write the first line of an email summarising a meeting with your team.",
       "summary", "Hi team, thanks for a productive meeting. Here's a short summary of the actions."),
      regional=[("british", "\"Minutes\" is the formal word for a written record of a meeting.")]),
    S("lib-opening-a-presentation", "Opening a presentation", "presentations", "B1",
      "Start a short presentation with a greeting, a purpose and an outline.",
      "You are giving a ten-minute presentation to your class about a project on local recycling.",
      """You: Good morning, everyone. Thank you for coming.
You: Today I'm going to talk about how our town could recycle more.
You: I've divided my talk into three parts: the current situation, the main problems and some possible solutions.
You: Please feel free to ask questions at the end.
Teacher: Thank you. Whenever you're ready.""",
      [(N, "How do you state the topic of your talk?",
        ["Today I'm going to talk about how our town could recycle more.", "Talk is recycling now.", "I speak recycle."],
        "\"Today I'm going to talk about ...\" is a clear way to introduce your topic."),
       (MC, "Why does the speaker give an outline?",
        ["So the audience knows how the talk is organised.", "To make the talk longer.", "To finish early."],
        "An outline helps listeners follow the structure."),
       (CC, "Tell the audience when to ask questions. Which sentence fits?",
        ["Please feel free to ask questions at the end.", "No questions, ever.", "Question me during, always."],
        "Inviting questions at a set time keeps the talk organised."),
       (CO, "Choose the partner: \"I've ____ my talk into three parts.\"",
        ["divided", "cut", "broken"],
        "You divide a talk into parts or sections.")],
      [("recycle", "to process used things so they can be used again"),
       ("solutions", "ways of solving problems")],
      ["thank you for coming", "today i'm going to talk about", "feel free to ask questions"],
      ("You", "Open a short presentation about your favourite city.",
       "i'm going to talk about", "Good afternoon, everyone. Today I'm going to talk about Lisbon, my favourite city.")),
]
