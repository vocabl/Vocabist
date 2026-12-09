"""Real-world English, part 1: everyday life, shopping, restaurants, travel, hotels (25 drafts)."""
from content_batches.library import S

N, CC, RW, CE, FI, CO, MC = ("natural_expression", "complete_conversation", "replace_word", "correct_expression",
                             "formal_informal", "collocation", "meaning_in_context")

RWE_EVERYDAY = [
    # ---------------------------------------------------------------- everyday
    S("lib-chatting-with-a-neighbour", "Chatting with a neighbour", "everyday", "A2",
      "Make friendly small talk and end the conversation politely.",
      "You meet your neighbour in the corridor of your building on a Saturday morning. You do not know each other well, but you want to be friendly.",
      """Neighbour: Morning! Lovely day, isn't it?
You: It really is. Are you off somewhere nice?
Neighbour: Just to the market. I try to get there before it gets busy.
You: Good idea. I should do the same sometime.
Neighbour: Well, I'd better get going. Have a good weekend!
You: You too. See you around.""",
      [(N, "Your neighbour says, \"Lovely day, isn't it?\" What is the most natural reply?",
        ["It really is.", "Yes, the weather is correct.", "I confirm it is lovely."],
        "Small talk about the weather expects a short, friendly agreement."),
       (MC, "What does \"I'd better get going\" mean here?",
        ["I should leave now.", "I want to walk faster.", "I am getting better at going."],
        "\"I'd better get going\" is a polite way to end a conversation because you need to leave."),
       (CC, "Your neighbour says, \"Have a good weekend!\" Complete the conversation.",
        ["You too. See you around.", "Thank you for the information.", "Yes, I will have it."],
        "\"You too\" returns the good wish; \"See you around\" is a friendly goodbye."),
       (FI, "Which goodbye is the most informal?",
        ["See you around.", "I look forward to our next meeting.", "Kind regards."],
        "\"See you around\" is relaxed and spoken; the others suit formal speech or emails.")],
      [("market", "a place where people buy and sell food and other goods"),
       ("busy", "full of people")],
      ["lovely day", "i'd better get going", "see you around"],
      ("You", "Your neighbour asks if you have plans for the weekend. Reply in one or two sentences and say you'd better get going.",
       "get going", "Not much, just some shopping. Anyway, I'd better get going. Have a good weekend!")),

    S("lib-borrowing-a-phone-charger", "Borrowing a phone charger", "everyday", "A2",
      "Ask a friend to lend you something and promise to return it.",
      "You are at a friend's flat and your phone battery is almost empty. You need to call a taxi later, so you ask to borrow a charger.",
      """You: Sorry to bother you, but do you have a phone charger I could borrow?
Friend: Sure. What kind of phone is it?
You: It's the same as yours, I think. My battery is almost dead.
Friend: Here you go. The socket is next to the sofa.
You: Thanks, you're a lifesaver. I'll give it back before I leave.""",
      [(N, "Which is the most natural way to ask?",
        ["Do you have a charger I could borrow?", "Give me your charger.", "I demand a charger."],
        "\"Do you have ... I could borrow?\" is polite and normal between friends."),
       (MC, "What does \"my battery is almost dead\" mean?",
        ["My phone has very little power left.", "My phone is broken forever.", "My phone is very old."],
        "A \"dead\" battery has no power; \"almost dead\" means nearly empty."),
       (RW, "Replace the awkward word: \"I'll return back it before I leave.\"",
        ["I'll give it back before I leave.", "I'll return back it before I leave.", "I'll back it before I leave."],
        "\"Return\" already means \"give back\", so \"return back\" repeats itself. \"Give it back\" is natural."),
       (FI, "Your friend helped you a lot. Which thanks is friendly and informal?",
        ["Thanks, you're a lifesaver.", "I am grateful for your assistance.", "Your help is acknowledged."],
        "\"You're a lifesaver\" is a warm, informal way to say someone helped you a lot.")],
      [("charger", "a device that puts power into a battery"),
       ("socket", "the place in a wall where you connect electrical equipment")],
      ["sorry to bother you", "here you go", "you're a lifesaver"],
      ("You", "Ask a classmate to lend you a pen for a moment. Start with \"Sorry to bother you\".",
       "sorry to bother you", "Sorry to bother you, but could I borrow a pen for a moment? I'll give it back after class.")),

    S("lib-inviting-a-friend-for-coffee", "Inviting a friend for coffee", "everyday", "A2",
      "Invite someone, suggest a time and agree on a plan.",
      "You want to see an old friend you have not met for a few months. You send a voice message and then talk on the phone to agree on a time.",
      """You: Hi! Are you free for a coffee this week?
Friend: I'd love to. How about Thursday after work?
You: Thursday works for me. Shall we say half past five?
Friend: Perfect. The cafe near the station?
You: Great. See you there!""",
      [(N, "Which is the most natural invitation?",
        ["Are you free for a coffee this week?", "Are you empty for a coffee this week?", "Do you have free coffee this week?"],
        "\"Are you free?\" asks if someone has time. \"Empty\" is not used for people."),
       (CC, "Your friend suggests Thursday. You agree. What do you say?",
        ["Thursday works for me.", "Thursday is functioning.", "Thursday is working me."],
        "\"That works for me\" is a common way to accept a suggested time."),
       (MC, "What does \"Shall we say half past five?\" mean?",
        ["Let's meet at 5:30.", "Let's talk for five minutes.", "Let's meet at 6:30."],
        "\"Shall we say ...?\" suggests a time; \"half past five\" is 5:30."),
       (CO, "Choose the natural word partner: \"I'd ____ to.\"",
        ["love", "like very", "enjoy"],
        "\"I'd love to\" is the usual way to accept an invitation warmly.")],
      [("station", "a place where trains or buses stop for passengers"),
       ("cafe", "a small restaurant that serves drinks and light meals")],
      ["are you free", "how about", "works for me"],
      ("Friend", "Your friend suggests meeting on Saturday at noon, but you are busy. Suggest another time politely.",
       "how about", "Sorry, I can't on Saturday. How about Sunday morning instead?")),

    S("lib-returning-a-favour", "Thanking someone for a favour", "everyday", "B1",
      "Thank someone properly and offer to help them in return.",
      "Your colleague fed your cat while you were away for a week. You see them for the first time since you came back and want to thank them properly.",
      """You: Thanks so much for looking after my cat last week. I really appreciate it.
Colleague: No problem at all. She was very well behaved.
You: I brought you some chocolates from my trip. If you ever need a favour, just let me know.
Colleague: That's really kind of you. I might take you up on that when I go away in May.""",
      [(N, "Which sentence thanks someone most naturally for a big favour?",
        ["I really appreciate it.", "I appreciate it very much strongly.", "It is appreciated by me."],
        "\"I really appreciate it\" is warm and natural; the others sound strange."),
       (MC, "What does \"I might take you up on that\" mean?",
        ["I may accept your offer later.", "I will lift you up.", "I will refuse your offer."],
        "To take someone up on an offer is to accept it."),
       (CE, "Fix the expression: \"If you ever need a favour, say me.\"",
        ["If you ever need a favour, just let me know.", "If you ever need a favour, tell to me.", "If you ever need a favour, say to me it."],
        "\"Say\" does not take a person as object; \"let me know\" is the natural phrase."),
       (CO, "Choose the natural partner: \"to ____ someone a favour\"",
        ["do", "make", "give"],
        "In English you \"do someone a favour\".")],
      [("appreciate", "to be grateful for something"),
       ("well behaved", "behaving in a calm, polite or correct way")],
      ["i really appreciate it", "let me know", "take you up on that"],
      ("You", "A neighbour carried your shopping upstairs. Thank them and offer to help in return.",
       "let me know", "Thank you so much, I really appreciate it. If I can ever help you, just let me know.")),

    S("lib-making-plans-in-a-group-chat", "Making weekend plans with friends", "everyday", "B2",
      "Agree on a plan in a group when people want different things.",
      "Four friends are trying to decide what to do on Saturday. Some want to stay in the city, others want to go hiking. You try to find a compromise.",
      """Sam: I'm up for anything, but I'd rather not spend the whole day indoors.
Priya: Hiking sounds great, but I can't be out too late.
You: How about this: a short walk in the hills in the morning and a film in the evening?
Sam: That sounds like a fair compromise.
Priya: I'm in, as long as we're back by six.
You: Great, I'll check the train times and let everyone know.""",
      [(MC, "What does \"I'm up for anything\" mean?",
        ["I'm happy to do any activity.", "I'm awake for everything.", "I want to climb something."],
        "\"Be up for something\" means to be willing and keen to do it."),
       (N, "You want to suggest a plan that suits everyone. What do you say?",
        ["How about this: a walk in the morning and a film in the evening?", "You must do a walk and a film.", "The plan is decided by me."],
        "\"How about ...?\" offers an idea without forcing it on the group."),
       (CC, "Priya agrees but adds a condition. Which reply fits?",
        ["I'm in, as long as we're back by six.", "I'm in, unless we're back by six.", "I'm inside, as long as six."],
        "\"As long as\" introduces a condition: she agrees if they return by six."),
       (RW, "Replace the awkward word: \"That sounds like a just compromise.\"",
        ["That sounds like a fair compromise.", "That sounds like a right compromise.", "That sounds like a correct compromise."],
        "\"A fair compromise\" is the usual collocation.")],
      [("compromise", "an agreement where each side accepts part of what it wanted"),
       ("indoors", "inside a building")],
      ["i'm up for anything", "how about this", "as long as"],
      ("You", "One friend wants to go to the beach and another wants to stay home. Suggest a compromise.",
       "as long as", "How about the beach in the afternoon? We can be home early, as long as we leave by two.")),

    # ---------------------------------------------------------------- shopping
    S("lib-asking-for-a-size", "Asking for another size", "shopping", "A1",
      "Ask a shop assistant for a different size and say if something fits.",
      "You are in a clothes shop. You like a jacket, but it is too small. You ask a shop assistant for help.",
      """Assistant: Hi there. Do you need any help?
You: Yes, please. Do you have this jacket in a larger size?
Assistant: Let me check. Here you are, this is a medium.
You: Thanks. Can I try it on?
Assistant: Of course. The changing rooms are over there.
You: It fits perfectly. I'll take it.""",
      [(N, "How do you ask for a bigger jacket?",
        ["Do you have this in a larger size?", "Is there a more big jacket?", "Give me the jacket bigger."],
        "\"Do you have this in a larger size?\" is the standard polite question in shops."),
       (CC, "You want to see if the jacket is right for you. What do you ask?",
        ["Can I try it on?", "Can I try it in?", "Can I test it?"],
        "You \"try on\" clothes to see if they fit."),
       (MC, "What does \"I'll take it\" mean in a shop?",
        ["I will buy it.", "I will steal it.", "I will carry it home for you."],
        "In a shop, \"I'll take it\" means you decide to buy the item."),
       (CO, "Choose the right partner: \"The changing ____ are over there.\"",
        ["rooms", "places", "houses"],
        "\"Changing rooms\" are where you try on clothes (US also \"fitting rooms\").")],
      [("jacket", "a short coat"),
       ("medium", "the middle size, between small and large")],
      ["do you have this", "try it on", "i'll take it"],
      ("You", "The shoes you like are too big. Ask the assistant for a smaller size.",
       "smaller size", "Excuse me, do you have these shoes in a smaller size?"),
      regional=[("american", "Americans usually say \"fitting rooms\"; \"changing rooms\" is common in British English.")]),

    S("lib-returning-faulty-headphones", "Returning faulty headphones", "shopping", "B1",
      "Explain a problem with a product and ask for a refund or replacement.",
      "Last week you bought wireless headphones. Now the left side does not work. You go back to the shop with the receipt.",
      """Assistant: Good afternoon. How can I help?
You: I bought these headphones last week, but the left side has stopped working.
Assistant: I'm sorry to hear that. Do you have the receipt?
You: Yes, here it is. I'd like a refund, if possible.
Assistant: We can offer a replacement or a refund. Which would you prefer?
You: A replacement is fine, as long as it's the same model.""",
      [(N, "How do you describe the problem politely?",
        ["The left side has stopped working.", "Your headphones are rubbish.", "The left side is dead forever, fix it."],
        "Describe the fault clearly and calmly; this gets better help."),
       (MC, "What is a \"replacement\" here?",
        ["A new pair of the same headphones.", "Your money back.", "A repair that takes a week."],
        "A replacement is a new item instead of the faulty one; a refund is money back."),
       (CE, "Fix the expression: \"I want my money back now.\"",
        ["I'd like a refund, if possible.", "Money back, now.", "Return my money immediately to me."],
        "\"I'd like a refund, if possible\" is firm but polite."),
       (CO, "Choose the natural partner: \"Do you have the ____?\" (proof that you paid)",
        ["receipt", "recipe", "receiver"],
        "A receipt is the paper or email that proves you paid. A recipe is for cooking.")],
      [("receipt", "a paper or email that proves you paid"),
       ("refund", "money that is paid back to you"),
       ("replacement", "a new thing that takes the place of a faulty one")],
      ["has stopped working", "i'd like a refund", "which would you prefer"],
      ("You", "Your new kettle leaks. Explain the problem and ask for a replacement.",
       "replacement", "I bought this kettle on Monday, but it leaks. Could I have a replacement, please?")),

    S("lib-at-the-supermarket-checkout", "At the supermarket checkout", "shopping", "A2",
      "Answer common questions at a checkout and pay.",
      "You are paying for your shopping at a supermarket. The cashier asks a few quick questions.",
      """Cashier: Hi. Do you need a bag?
You: No thanks, I've brought my own.
Cashier: Do you have a loyalty card?
You: No, I don't.
Cashier: That's twenty-three fifty, please. Card or cash?
You: Card, please. Can I pay by phone?
Cashier: Yes, just tap it here.""",
      [(CC, "The cashier asks if you need a bag. You have one. What do you say?",
        ["No thanks, I've brought my own.", "No, I am bag.", "I don't need, thank."],
        "\"I've brought my own\" is the natural way to say you have your own bag."),
       (MC, "What does \"twenty-three fifty\" mean here?",
        ["23.50", "2,350", "73.50"],
        "Prices are often said as two numbers: twenty-three (pounds/euros/dollars) fifty (cents/pence)."),
       (N, "How do you ask to pay with your phone?",
        ["Can I pay by phone?", "Can I pay with calling?", "Is phone money possible?"],
        "\"Pay by card/phone\" is the usual phrase."),
       (MC, "What does \"just tap it here\" mean?",
        ["Hold your phone or card against the machine.", "Hit the machine hard.", "Type your PIN."],
        "\"Tap\" means touch the reader lightly with your card or phone.")],
      [("cashier", "a person who takes payments in a shop"),
       ("loyalty card", "a card that gives you points or discounts in one shop")],
      ["i've brought my own", "card or cash", "pay by phone"],
      ("You", "The cashier asks, \"Card or cash?\" Answer and ask if you can pay by card.",
       "pay by card", "Card, please. Can I pay by card here?")),

    S("lib-buying-a-gift", "Choosing a gift with help", "shopping", "B1",
      "Describe what you need and ask for recommendations within a budget.",
      "You need a birthday present for your aunt, who loves cooking. You have about forty pounds to spend and ask an assistant in a kitchen shop.",
      """You: I'm looking for a present for my aunt. She loves cooking.
Assistant: What's your budget?
You: About forty pounds.
Assistant: This set of knives is popular, or there's this cookbook by a well-known chef.
You: The cookbook sounds good. Could you gift-wrap it?
Assistant: Of course, that's free.""",
      [(N, "How do you start asking for help?",
        ["I'm looking for a present for my aunt.", "I search a present for aunt.", "Present for aunt, where?"],
        "\"I'm looking for ...\" is the standard opener in shops."),
       (MC, "What does \"What's your budget?\" mean?",
        ["How much do you want to spend?", "What is your job?", "How old is your aunt?"],
        "A budget is the amount of money you plan to spend."),
       (CO, "Choose the partner: \"Could you ____ it?\" (put paper around a present)",
        ["gift-wrap", "gift-close", "paper-cover"],
        "Shops \"gift-wrap\" presents."),
       (RW, "Replace the awkward word: \"This cookbook is from a famous chef.\" (more natural)",
        ["This cookbook is by a famous chef.", "This cookbook is of a famous chef.", "This cookbook is at a famous chef."],
        "We say a book is \"by\" its author.")],
      [("budget", "the amount of money you can spend"),
       ("cookbook", "a book of recipes")],
      ["i'm looking for", "what's your budget", "gift-wrap"],
      ("You", "You want a present for a friend who likes gardening. Tell the assistant what you're looking for and your budget.",
       "i'm looking for", "I'm looking for a present for a friend who loves gardening. My budget is about thirty euros.")),

    S("lib-haggling-at-a-market", "Negotiating a price at a market", "shopping", "B2",
      "Negotiate a price politely and know when to accept or walk away.",
      "At a weekend market where prices can be negotiated, you see a second-hand lamp. The seller asks for sixty, which seems high.",
      """Seller: That one's sixty. It's a genuine vintage piece.
You: It's lovely, but sixty is a bit more than I wanted to spend. Would you take forty?
Seller: Forty is too low. I could do fifty-five.
You: How about forty-five? I'll pay cash right now.
Seller: Let's meet in the middle at fifty.
You: Fifty it is. Thank you.""",
      [(N, "How do you suggest a lower price politely?",
        ["Would you take forty?", "Forty or I leave.", "Your price is a joke."],
        "\"Would you take ...?\" is a polite way to make an offer."),
       (MC, "What does \"Let's meet in the middle\" mean?",
        ["Let's agree on a price between our two offers.", "Let's meet in the centre of the market.", "Let's stop talking."],
        "Meeting in the middle means each side moves halfway."),
       (CC, "The seller offers fifty and you accept. What do you say?",
        ["Fifty it is.", "Fifty is it it.", "It is fifty, maybe never."],
        "\"Fifty it is\" is a short, natural way to accept a number."),
       (FI, "Which phrase is the most diplomatic?",
        ["It's a bit more than I wanted to spend.", "It's way too expensive.", "Nobody would pay that."],
        "\"A bit more than I wanted to spend\" refuses the price without criticising the seller.")],
      [("vintage", "old and of good quality"),
       ("genuine", "real, not a copy")],
      ["would you take", "meet in the middle", "fifty it is"],
      ("You", "A seller asks thirty for a bag. Offer twenty politely and give a reason.",
       "would you take", "It's really nice, but thirty is a bit much for me. Would you take twenty?"),
      regional=[("international", "Bargaining is normal at many markets but not in most shops with fixed prices.")]),

    # ---------------------------------------------------------------- dining
    S("lib-ordering-at-a-cafe", "Ordering at a cafe", "dining", "A1",
      "Order a drink and food and answer simple questions.",
      "You are at the counter of a busy cafe. You want a coffee and something to eat.",
      """Barista: Hi, what can I get you?
You: Can I have a large latte, please?
Barista: Sure. To have here or to take away?
You: To have here, please. And a cheese sandwich.
Barista: Anything else?
You: No, that's all, thanks.""",
      [(N, "How do you order politely?",
        ["Can I have a large latte, please?", "I want latte large.", "Bring latte."],
        "\"Can I have ..., please?\" is polite and very common."),
       (MC, "What does \"to take away\" mean?",
        ["You will leave and drink it somewhere else.", "You will give it back.", "You will drink it at the table."],
        "Take away means you take the food or drink out of the cafe."),
       (CC, "The barista asks, \"Anything else?\" You don't want more. Reply.",
        ["No, that's all, thanks.", "No, it's finish.", "Nothing more of it."],
        "\"That's all\" means you have finished ordering."),
       (CO, "Choose the partner: \"a ____ sandwich\"",
        ["cheese", "cheesy bread", "cheeses"],
        "Food nouns are often used like adjectives: a cheese sandwich, a chicken salad.")],
      [("latte", "coffee with a lot of hot milk"),
       ("counter", "the long table where you order and pay")],
      ["what can i get you", "to take away", "that's all"],
      ("You", "Order a tea and a piece of cake to have in the cafe.",
       "can i have", "Can I have a tea and a piece of cake, please? To have here."),
      regional=[("american", "Americans say \"to go\" instead of \"to take away\"."),
                ("british", "\"Takeaway\" is also the British word for food you buy to eat at home.")]),

    S("lib-booking-a-table", "Booking a table by phone", "dining", "A2",
      "Book a restaurant table and give the details they need.",
      "You call a restaurant to book a table for your family on Friday evening.",
      """Staff: Good evening, Bella Cucina. How can I help?
You: Hello. I'd like to book a table for four on Friday, please.
Staff: What time would you like?
You: Around seven thirty, if possible.
Staff: Seven thirty is fine. Can I take a name?
You: Yes, it's Kim. Could we have a table by the window?
Staff: I'll make a note of it.""",
      [(N, "How do you start the booking?",
        ["I'd like to book a table for four.", "I want four tables.", "Give us a table, four."],
        "\"I'd like to book a table for (number)\" is the standard phrase."),
       (MC, "What does \"Can I take a name?\" mean?",
        ["What name is the booking under?", "Can I steal your name?", "What is your nickname?"],
        "Staff ask for the name to put on the booking."),
       (CC, "You want a special seat. What do you ask?",
        ["Could we have a table by the window?", "Could we have the window?", "Window table give."],
        "\"Could we have a table by the window?\" is a polite request."),
       (CO, "Choose the partner: \"to ____ a table\" (reserve)",
        ["book", "buy", "take"],
        "You book (or reserve) a table.")],
      [("book", "to arrange to have something, such as a table or ticket"),
       ("window", "an opening in a wall with glass")],
      ["i'd like to book a table", "can i take a name", "if possible"],
      ("You", "Call a restaurant and book a table for two on Saturday at eight.",
       "book a table", "Hello, I'd like to book a table for two on Saturday at eight, please."),
      regional=[("american", "Americans also often say \"make a reservation\".")]),

    S("lib-dietary-needs", "Explaining a food allergy", "dining", "B1",
      "Explain a food allergy clearly and check that a dish is safe.",
      "You are at a restaurant with friends. You are allergic to nuts, and you want to make sure your meal is safe.",
      """Waiter: Are you ready to order?
You: Almost. Before I order, I have a nut allergy. Does the curry contain any nuts?
Waiter: I believe the sauce has cashews. Let me check with the kitchen.
You: Thanks. Is there anything on the menu that's completely nut-free?
Waiter: The grilled fish is, and the chef can prepare it separately.
You: Perfect, I'll have that, please.""",
      [(N, "How do you tell the waiter about your allergy?",
        ["I have a nut allergy.", "Nuts are against me.", "I am allergy of nuts."],
        "\"I have a (food) allergy\" or \"I'm allergic to (food)\" are both correct."),
       (MC, "What does \"nut-free\" mean?",
        ["It contains no nuts.", "The nuts are free of charge.", "It has extra nuts."],
        "The ending \"-free\" means without: sugar-free, gluten-free, nut-free."),
       (CE, "Fix the expression: \"Does the curry have nuts inside of it?\" (simpler and natural)",
        ["Does the curry contain any nuts?", "Is nuts in curry?", "The curry, nuts yes?"],
        "\"Does it contain any ...?\" is clear and natural for ingredients."),
       (CO, "Choose the partner: \"to ____ with the kitchen\"",
        ["check", "control", "verify about"],
        "Staff \"check with\" the kitchen to find out.")],
      [("allergy", "a medical condition that makes you ill when you eat or touch something"),
       ("contain", "to have something inside")],
      ["i have a nut allergy", "does the curry contain", "let me check"],
      ("You", "You cannot eat dairy products. Tell the waiter and ask about a dish.",
       "contain", "I can't eat dairy. Does the soup contain any milk or cream?")),

    S("lib-sending-food-back", "When the food is not right", "dining", "B2",
      "Complain about a dish politely and accept a solution.",
      "Your steak arrives well done, but you asked for it medium rare. You want to send it back without being rude.",
      """Waiter: How is everything?
You: The salad is lovely, thanks, but I'm afraid the steak isn't quite right. I asked for medium rare, and this is well done.
Waiter: I'm so sorry about that. I'll take it back to the kitchen straight away.
You: Thank you. No rush.
Waiter: The chef will cook a new one. Can I bring you anything while you wait?
You: Just some more water, please.""",
      [(N, "How do you start the complaint politely?",
        ["I'm afraid the steak isn't quite right.", "This steak is terrible.", "Your chef made a mistake again."],
        "\"I'm afraid ...\" and \"not quite right\" soften the complaint."),
       (MC, "What does \"well done\" mean for a steak?",
        ["Cooked all the way through.", "Very tasty.", "Cooked very little."],
        "Well done steak has no pink inside; medium rare is pink in the middle."),
       (CC, "The waiter apologises. What is a gracious reply?",
        ["Thank you. No rush.", "Finally.", "You should be sorry."],
        "\"No rush\" tells the waiter you are not angry."),
       (FI, "Which is the most diplomatic way to complain?",
        ["I asked for medium rare, and this is well done.", "You never listen.", "This is not what anyone would want."],
        "Stating the facts calmly is more effective than criticising people.")],
      [("medium rare", "cooked so that the inside is still pink"),
       ("straight away", "immediately")],
      ["i'm afraid", "isn't quite right", "no rush"],
      ("You", "Your soup is cold. Tell the waiter politely.",
       "i'm afraid", "Excuse me, I'm afraid my soup is a bit cold. Could you warm it up, please?"),
      regional=[("american", "Americans say \"right away\" more often than \"straight away\".")]),

    S("lib-splitting-the-bill", "Paying and splitting the bill", "dining", "B1",
      "Ask for the bill, split it and talk about the tip.",
      "You have finished dinner with three colleagues. Everyone wants to pay for what they ordered.",
      """You: Could we have the bill, please?
Waiter: Of course. Would you like to pay together or separately?
Colleague: Separately, if that's OK.
You: Is service included?
Waiter: No, it isn't, but it's up to you.
Colleague: Let's leave ten percent each.""",
      [(N, "How do you ask for the bill?",
        ["Could we have the bill, please?", "Bill now.", "How much I must?"],
        "\"Could we have the bill, please?\" is the standard request (US: \"the check\")."),
       (MC, "What does \"it's up to you\" mean here?",
        ["You decide whether to tip.", "The tip is compulsory.", "You must go upstairs."],
        "\"It's up to you\" means it is your choice."),
       (CC, "The waiter asks if you want to pay together. You want to pay separately. Reply.",
        ["Separately, if that's OK.", "Separated, please do.", "Alone money."],
        "\"Separately\" is the adverb used for paying individually."),
       (CO, "Choose the partner: \"to ____ a tip\"",
        ["leave", "put down money", "make"],
        "You \"leave a tip\" for the staff.")],
      [("bill", "the paper that shows how much you must pay"),
       ("separately", "one by one, not together")],
      ["could we have the bill", "is service included", "it's up to you"],
      ("You", "Ask the waiter for the bill and say you would like to pay by card.",
       "could we have the bill", "Could we have the bill, please? We'd like to pay by card."),
      regional=[("american", "Americans say \"the check\"; tips of 15 to 20 percent are expected in US restaurants."),
                ("british", "In the UK a service charge is sometimes added to the bill.")]),

    # ---------------------------------------------------------------- travel and airports
    S("lib-checking-in-for-a-flight", "Checking in for a flight", "travel", "A2",
      "Check in at an airport desk and answer the usual questions.",
      "You arrive at the airport two hours before your flight. You go to the check-in desk with one suitcase.",
      """Agent: Good morning. Can I see your passport, please?
You: Here you are.
Agent: Are you checking in any bags?
You: Just this one.
Agent: Did you pack it yourself?
You: Yes, I did.
Agent: Would you like a window or an aisle seat?
You: An aisle seat, please.""",
      [(CC, "The agent asks, \"Are you checking in any bags?\" You have one suitcase. Reply.",
        ["Just this one.", "Only one checking.", "Yes, I am bags."],
        "\"Just this one\" is short and natural."),
       (MC, "What is an \"aisle seat\"?",
        ["A seat next to the passage between rows.", "A seat by the window.", "A seat in first class."],
        "The aisle is the narrow passage between seats."),
       (N, "How do you give your passport?",
        ["Here you are.", "Take it, it's here.", "Passport is."],
        "\"Here you are\" is said when you hand something to someone."),
       (CO, "Choose the partner: \"to ____ a bag\" (put your things in it)",
        ["pack", "fill up", "make"],
        "You pack a bag or suitcase.")],
      [("passport", "an official document you need to travel to other countries"),
       ("aisle", "the passage between rows of seats")],
      ["can i see your passport", "here you are", "window or an aisle seat"],
      ("You", "Ask the agent if you can have a window seat.",
       "window seat", "Could I have a window seat, please?")),

    S("lib-lost-luggage", "Reporting lost luggage", "travel", "B1",
      "Report a missing suitcase and give a clear description.",
      "You have just landed, but your suitcase did not come out on the baggage belt. You go to the baggage services desk.",
      """You: Hi. My suitcase didn't come out on the belt. I was on the flight from Lisbon.
Agent: I'm sorry about that. Could you describe the bag?
You: It's a medium-sized blue suitcase with a black handle and my name on the label.
Agent: Thank you. Here's a reference number. We'll contact you as soon as we find it.
You: How long does it usually take?
Agent: Most bags arrive within forty-eight hours.""",
      [(N, "How do you explain the problem?",
        ["My suitcase didn't come out on the belt.", "My suitcase is losing.", "I lost my suitcase by myself."],
        "Say what happened simply: it didn't come out on the belt."),
       (MC, "Why does the agent give you a reference number?",
        ["So you can follow up on your case.", "So you can get a new flight.", "So you can pay a fee."],
        "A reference number identifies your report when you call or check online."),
       (CO, "Choose the partner: \"a ____ number\"",
        ["reference", "referring", "refer"],
        "A reference number identifies a case or booking."),
       (RW, "Replace the awkward word: \"It's a blue suitcase with a black grip.\" (more common word)",
        ["It's a blue suitcase with a black handle.", "It's a blue suitcase with a black hand.", "It's a blue suitcase with a black hold."],
        "The part you hold on a suitcase is usually called the handle.")],
      [("label", "a small piece of paper or card with information on it"),
       ("handle", "the part of an object you hold")],
      ["didn't come out", "could you describe", "as soon as"],
      ("You", "Describe your missing backpack to the agent.",
       "describe", "Let me describe it: it's a small black backpack with a red zip and my name on a tag.")),

    S("lib-a-missed-connection", "Missing a connecting flight", "travel", "B2",
      "Explain a missed connection and negotiate a new arrangement.",
      "Your first flight was delayed, so you missed your connecting flight. You speak to a transfer desk agent.",
      """You: Hi. My flight from Madrid was delayed and I've missed my connection to Toronto.
Agent: Let me have a look. The next available flight leaves at nine tomorrow morning.
You: Is there nothing sooner? I have an important meeting tomorrow afternoon.
Agent: There's one at six this evening, but it's fully booked. I can put you on the waiting list.
You: Please do. And if I have to stay overnight, is accommodation covered?
Agent: Yes, as the delay was on our side, we'll provide a hotel and meal vouchers.""",
      [(N, "How do you explain your situation?",
        ["My flight was delayed and I've missed my connection.", "I lost my flight because late.", "The connection missed me."],
        "\"I've missed my connection\" is the usual expression."),
       (MC, "What does \"fully booked\" mean?",
        ["There are no free seats.", "Everyone has paid in full.", "The flight is cancelled."],
        "Fully booked means all seats are taken."),
       (CC, "The agent offers the waiting list. You accept. What do you say?",
        ["Please do.", "Please make.", "Yes, do it it."],
        "\"Please do\" accepts an offer to do something."),
       (CO, "Choose the partner: \"meal ____\"",
        ["vouchers", "tickets of food", "coupons for meal"],
        "Airlines give \"meal vouchers\" that you can use to buy food.")],
      [("connection", "a flight you take after the first one to reach your destination"),
       ("accommodation", "a place to stay, such as a hotel room")],
      ["missed my connection", "is there nothing sooner", "please do"],
      ("You", "Your train was cancelled. Ask if there is an earlier option.",
       "nothing sooner", "My train was cancelled. Is there nothing sooner than the 8 p.m. one?")),

    S("lib-at-passport-control", "At passport control", "travel", "B1",
      "Answer border questions clearly and briefly.",
      "You arrive in a new country. A border officer asks you a few questions before stamping your passport.",
      """Officer: What's the purpose of your visit?
You: I'm here on holiday.
Officer: How long are you staying?
You: Ten days.
Officer: Where will you be staying?
You: At a hotel in the city centre. I have the booking here if you need it.
Officer: That's fine. Enjoy your stay.""",
      [(MC, "What does \"the purpose of your visit\" mean?",
        ["Why you are travelling here.", "How you travelled here.", "Who you are travelling with."],
        "The purpose is the reason for your trip: holiday, work, study."),
       (CC, "The officer asks how long you are staying. Reply.",
        ["Ten days.", "Since ten days.", "For ten days ago."],
        "A short answer is best: \"Ten days\" or \"For ten days\"."),
       (N, "Which answer is clear and appropriate?",
        ["I'm here on holiday.", "I come to do tourism activities.", "Holiday is my aim of travel."],
        "\"I'm here on holiday\" (US: \"on vacation\") is short and clear."),
       (FI, "The officer is formal. Which reply suits the situation best?",
        ["I have the booking here if you need it.", "Chill, I've got a hotel.", "Whatever, I'll find somewhere."],
        "At a border, polite and clear answers are best.")],
      [("purpose", "the reason why you do something"),
       ("booking", "an arrangement to have a room or seat")],
      ["purpose of your visit", "how long are you staying", "enjoy your stay"],
      ("You", "The officer asks why you are visiting. Say you are here for a conference for five days.",
       "here for", "I'm here for a conference. I'm staying for five days."),
      regional=[("american", "Americans say \"on vacation\"; British speakers say \"on holiday\".")]),

    S("lib-renting-a-car", "Renting a car", "travel", "B2",
      "Ask the right questions about insurance, fuel and return times.",
      "You are collecting a rental car at an airport desk. You want to avoid unexpected charges.",
      """Agent: Here are the keys. It's a compact car with a full tank.
You: Thanks. Should I return it with a full tank too?
Agent: Yes, otherwise there's a refuelling charge.
You: And what does the insurance cover?
Agent: Basic cover is included, but there's an excess of five hundred euros.
You: Is it possible to reduce the excess?
Agent: You can add full cover for twelve euros a day.""",
      [(MC, "What is the \"excess\" here?",
        ["The amount you pay yourself if there is damage.", "Extra petrol.", "An extra driver."],
        "In insurance, the excess (US: deductible) is the part of the cost you pay."),
       (N, "How do you ask about fuel?",
        ["Should I return it with a full tank?", "Must I fill the car with fuel full?", "Fuel back how?"],
        "\"Should I return it with a full tank?\" is clear and natural."),
       (CC, "You want lower risk. What do you ask?",
        ["Is it possible to reduce the excess?", "Can I make the excess more small?", "Excess down?"],
        "\"Is it possible to ...?\" is a polite way to ask."),
       (CO, "Choose the partner: \"full ____\" (complete insurance)",
        ["cover", "covering", "covered"],
        "\"Full cover\" means complete insurance protection.")],
      [("tank", "the container in a car that holds fuel"),
       ("insurance", "an agreement to pay for damage or loss")],
      ["full tank", "what does the insurance cover", "is it possible to"],
      ("You", "Ask the agent what time you must return the car and what happens if you are late.",
       "return", "What time do I need to return the car, and is there a charge if I'm a little late?"),
      regional=[("american", "Americans say \"gas\" and \"deductible\" instead of \"fuel/petrol\" and \"excess\".")]),

    # ---------------------------------------------------------------- hotels
    S("lib-checking-into-a-hotel", "Checking into a hotel", "hotels", "A2",
      "Check in, confirm your booking and ask about breakfast and Wi-Fi.",
      "You arrive at your hotel in the evening after a long journey.",
      """Receptionist: Good evening. Do you have a reservation?
You: Yes, it's under the name Garcia, for three nights.
Receptionist: Here it is. Can I see some ID, please?
You: Sure. What time is breakfast?
Receptionist: From seven to ten in the restaurant on the ground floor.
You: And is there Wi-Fi in the rooms?
Receptionist: Yes, the password is on your key card holder.""",
      [(CC, "The receptionist asks if you have a reservation. Reply.",
        ["Yes, it's under the name Garcia.", "Yes, my name is reserved.", "Reserved, Garcia, yes it."],
        "\"It's under the name ...\" tells them which booking to look for."),
       (N, "How do you ask about breakfast?",
        ["What time is breakfast?", "When does breakfast happen to me?", "Breakfast is when?"],
        "\"What time is breakfast?\" is simple and natural."),
       (MC, "Where is the \"ground floor\"?",
        ["The floor at street level.", "The floor under the street.", "The top floor."],
        "The ground floor is at street level (US: first floor)."),
       (CO, "Choose the partner: \"a key ____\"",
        ["card", "paper", "number"],
        "Many hotels use key cards instead of keys.")],
      [("reservation", "a booking for a room or table"),
       ("password", "a secret word you use to log in")],
      ["do you have a reservation", "under the name", "what time is breakfast"],
      ("You", "Tell the receptionist you have a booking for two nights under your name.",
       "under the name", "Hi, I have a booking for two nights under the name Chen."),
      regional=[("american", "In the US the ground floor is called the first floor.")]),

    S("lib-a-problem-with-the-room", "A problem with the room", "hotels", "B1",
      "Report a problem in your room and ask for a solution.",
      "You have just checked in, but the air conditioning in your room is not working and the room is very hot.",
      """You: Hello, this is room 312. I'm afraid the air conditioning isn't working.
Receptionist: I'm sorry to hear that. I'll send someone up to look at it.
You: Thank you. How long will it take?
Receptionist: About fifteen minutes. If it can't be fixed, we'll move you to another room.
You: That would be great. I'd prefer a quiet room if possible.""",
      [(N, "How do you report the problem by phone?",
        ["This is room 312. The air conditioning isn't working.", "Room 312 is broken.", "Your air is bad."],
        "Give your room number first, then the problem."),
       (MC, "What does \"I'll send someone up\" mean?",
        ["A staff member will come to your room.", "They will send you a message.", "They will go to the roof."],
        "\"Send someone up\" means a person will come up to your floor."),
       (CC, "They offer to move you. You agree. What do you say?",
        ["That would be great.", "That would being great.", "That is greatly."],
        "\"That would be great\" accepts an offer politely."),
       (CO, "Choose the partner: \"The air conditioning isn't ____.\"",
        ["working", "making", "doing"],
        "Machines are working or not working.")],
      [("air conditioning", "a system that keeps a room cool"),
       ("quiet", "with little noise")],
      ["i'm afraid", "send someone up", "that would be great"],
      ("You", "The shower in your room has no hot water. Call reception.",
       "isn't working", "Hello, this is room 208. I'm afraid the hot water isn't working in the shower.")),

    S("lib-late-checkout", "Asking for a late checkout", "hotels", "B1",
      "Ask for a late checkout and arrange to leave your luggage.",
      "Your flight leaves in the evening, so you would like to keep your room longer or leave your bags at the hotel.",
      """You: Good morning. Would it be possible to have a late checkout today?
Receptionist: Checkout is normally at eleven. I can give you until one o'clock at no extra charge.
You: That's very kind. After that, could I leave my luggage here until about five?
Receptionist: Of course. We'll keep it in the luggage room and give you a ticket.
You: Perfect, thank you so much.""",
      [(N, "How do you make the request politely?",
        ["Would it be possible to have a late checkout?", "I want to stay more.", "Give me later checkout."],
        "\"Would it be possible to ...?\" is very polite."),
       (MC, "What does \"at no extra charge\" mean?",
        ["You don't pay more.", "You pay a little more.", "The charge is double."],
        "No extra charge means it is free."),
       (CC, "You want to leave your bags. What do you ask?",
        ["Could I leave my luggage here until five?", "Could I forget my luggage here?", "Can my luggage stay me?"],
        "Hotels often keep guests' luggage after checkout."),
       (FI, "Which is the most polite?",
        ["That's very kind. Thank you so much.", "OK.", "Fine, whatever."],
        "Thanking staff warmly is natural when they help you.")],
      [("checkout", "the time you must leave your hotel room"),
       ("luggage", "the bags and cases you take when you travel")],
      ["would it be possible", "no extra charge", "leave my luggage"],
      ("You", "Ask if you can store your bags after checkout.",
       "leave my luggage", "Could I leave my luggage here after checkout? I'll collect it at four."),
      regional=[("american", "Americans often say \"baggage\" and \"check out\" (verb) / \"checkout\" (noun).")]),

    S("lib-complaining-about-noise", "Noise at night", "hotels", "B2",
      "Make a firm but polite complaint and ask for compensation.",
      "There was loud music from the bar under your room until two in the morning, and you could not sleep. You speak to the duty manager.",
      """You: I'd like to speak to the duty manager, please.
Manager: Speaking. How can I help?
You: There was loud music from the bar until two a.m. and I barely slept. I specifically asked for a quiet room.
Manager: I do apologise. There was a private event last night. That's not the experience we want for our guests.
You: I appreciate that. Is there anything you can do about tonight's stay?
Manager: I can move you to the top floor and take twenty percent off your bill.""",
      [(N, "How do you state the problem firmly but politely?",
        ["I barely slept. I specifically asked for a quiet room.", "Your hotel is a disaster.", "I will destroy your reviews."],
        "State facts and what you asked for; avoid threats."),
       (MC, "What does \"I barely slept\" mean?",
        ["I slept very little.", "I slept well.", "I slept without clothes."],
        "\"Barely\" means almost not."),
       (CC, "The manager apologises. What is a good next step?",
        ["Is there anything you can do about tonight's stay?", "Give me money now.", "Sorry is not enough, goodbye."],
        "Asking what they can do invites a solution."),
       (CO, "Choose the partner: \"to ____ twenty percent off the bill\"",
        ["take", "do", "make"],
        "You take a percentage off a price or bill.")],
      [("duty manager", "the manager in charge at that time"),
       ("private event", "a party or meeting for invited people only")],
      ["i'd like to speak to", "i barely slept", "is there anything you can do"],
      ("You", "Your hotel room was not cleaned today. Ask to speak to a manager and explain.",
       "i'd like to speak to", "I'd like to speak to the manager, please. My room wasn't cleaned today, and I'd like it done before this evening.")),

    S("lib-choosing-a-hotel-room", "Booking the right room by email", "hotels", "C1",
      "Write precise requirements and ask for written confirmation.",
      "You are organising a stay for an older relative who uses a walking stick. You call the hotel first and then confirm the details.",
      """You: I'm calling to check a few details before booking. My father has limited mobility.
Agent: Of course. We have accessible rooms on the ground floor with a walk-in shower.
You: That sounds ideal. Is the room close to the lift, in case he needs to go to the restaurant?
Agent: Yes, it's right next to it.
You: Great. Could you put that in writing when you confirm the booking? I'd like to be sure there's no mix-up.
Agent: Certainly, I'll include it in the confirmation email.""",
      [(MC, "What does \"limited mobility\" mean?",
        ["He finds it difficult to walk or move around.", "He has a limited phone plan.", "He cannot travel abroad."],
        "Mobility is the ability to move; limited mobility means it is restricted."),
       (N, "How do you ask for written proof of the arrangement?",
        ["Could you put that in writing when you confirm?", "Write me now proof.", "I need a paper, give."],
        "\"Put something in writing\" means confirm it in an email or letter."),
       (MC, "What is a \"mix-up\"?",
        ["A mistake or confusion.", "A special drink.", "A room upgrade."],
        "A mix-up is a mistake where things are confused."),
       (FI, "Which sentence is the most professional?",
        ["I'd like to be sure there's no mix-up.", "Don't mess this up.", "You lot always get it wrong."],
        "It explains your reason calmly without blaming anyone.")],
      [("accessible", "easy to use for people with disabilities"),
       ("lift", "a machine that carries people between floors")],
      ["limited mobility", "put that in writing", "mix-up"],
      ("You", "Ask the hotel to confirm a quiet room away from the lift in writing.",
       "in writing", "Could you confirm in writing that the room will be quiet and away from the lift?"),
      regional=[("american", "Americans say \"elevator\" instead of \"lift\".")]),
]
