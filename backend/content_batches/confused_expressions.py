"""Easily confused words, part 7: similar expressions (drafts for review)."""
from content_batches.library import C, I

E = "expression"

CONFUSED_EXPRESSIONS = [
    C("lib-used-to-vs-be-used-to", "B1", [
        I("used to", E, "something that happened regularly or was true in the past, but not now", "used to + infinitive",
          "I used to live; did you use to", ["I used to play the piano as a child.", "There used to be a cinema here."]),
        I("be used to", E, "be familiar with something, so it is not strange or difficult", "be used to + noun or -ing; \"get used to\" = become familiar",
          "I'm used to working late", ["I am used to getting up early.", "After five winters here, we are used to the cold."])],
      "Used to + verb talks about past habits that have stopped. Be used to + noun or -ing means you are familiar with something now. Get used to means you are becoming familiar with it.",
      [("I'm used to play football every Saturday when I was young.", "I used to play football every Saturday when I was young."), ("I used to driving on the left now.", "I'm used to driving on the left now.")],
      [("“When I was a child, I ____ hate vegetables.”", ["used to", "was used to"], "A past state that has stopped uses used to + infinitive."),
       ("“Don't worry about the noise. We're ____ it.”", ["used to", "use to"], "Familiar with something: be used to + noun or pronoun."),
       ("“My grandmother ____ walking two miles to school every day, so she never complained.”", ["was used to", "used to"], "Followed by an -ing form and meaning familiar with, this is be used to (was used to).")]),

    C("lib-on-time-vs-in-time", "B1", [
        I("on time", E, "at the planned time; punctual", "about a schedule",
          "arrive / start on time", ["The train arrived on time.", "Please be on time for the meeting."]),
        I("in time", E, "early enough (for something or to do something)", "in time for + noun; in time to + verb",
          "just in time; in time for dinner", ["We got home in time for dinner.", "He arrived just in time to catch the train."])],
      "On time means at the scheduled time, not late. In time means early enough, often just before it was too late. \"The film started on time\" / \"We arrived in time to see the start\".",
      [("We arrived on time to see the beginning.", "We arrived in time to see the beginning."), ("The bus is never in time. It's always late.", "The bus is never on time. It's always late.")],
      [("“The meeting started exactly ____ at ten.”", ["on time", "in time"], "At the planned time is on time."),
       ("“Will the parcel arrive ____ for her birthday?”", ["in time", "on time"], "Early enough for an event is \"in time for\"."),
       ("“The ambulance came just ____ to save him.”", ["in time", "on time"], "Early enough, just before it was too late, is \"just in time\".")]),

    C("lib-at-the-end-vs-in-the-end", "B1", [
        I("at the end", E, "at the final point of something", "at the end of + noun",
          "at the end of the film / month", ["Pay at the end of the month.", "Turn left at the end of the street."]),
        I("in the end", E, "finally, after a long time or many changes", "usually alone, at the start or end of a clause",
          "in the end, we ...", ["In the end, we decided to stay at home.", "It all worked out in the end."])],
      "At the end (of something) refers to the final point of a period, place or event. In the end means finally, after a process or discussion. \"At the end of the film, they married\" / \"We argued for an hour, but in the end we agreed\".",
      [("In the end of the road there is a park.", "At the end of the road there is a park."), ("We discussed it for hours and at the end we chose the blue one.", "We discussed it for hours and in the end we chose the blue one.")],
      [("“The answers are ____ of the book.”", ["at the end", "in the end"], "The final point of something, followed by \"of\", is at the end."),
       ("“We looked at many flats, but ____ we bought a house.”", ["in the end", "at the end"], "Finally, after a process, is in the end."),
       ("“Write your name ____ of the form.”", ["at the end", "in the end"], "The final part of a form, with \"of\", is at the end.")]),

    C("lib-take-part-vs-take-place", "B1", [
        I("take part", E, "join in an activity", "a person takes part in something",
          "take part in a race / discussion", ["Twenty teams took part in the competition.", "Everyone should take part in the discussion."]),
        I("take place", E, "happen (especially a planned event)", "an event takes place; no object",
          "the meeting takes place", ["The wedding will take place in June.", "The concert takes place every summer."])],
      "People take part in events. Events take place (happen). \"The race took place on Sunday; 500 runners took part in it.\"",
      [("The festival takes part in August.", "The festival takes place in August."), ("I'd like to take place in the race.", "I'd like to take part in the race.")],
      [("“The Olympic Games ____ every four years.”", ["take place", "take part"], "An event happening is take place."),
       ("“How many students will ____ in the debate?”", ["take part", "take place"], "People joining an activity take part."),
       ("“Where will the meeting ____?”", ["take place", "take part"], "Asking where an event happens uses take place.")]),

    C("lib-in-case-vs-if", "B2", [
        I("in case", E, "as a precaution, because something might happen", "the action happens anyway, before the possible event",
          "take an umbrella in case it rains", ["Take an umbrella in case it rains.", "I'll write down the number in case I forget."]),
        I("if", "conjunction", "on condition that", "the action happens only when the condition is true",
          "if it rains, we'll ...", ["If it rains, we'll stay inside.", "Call me if you need help."])],
      "In case means you do something now as a precaution. If means something happens only when the condition is true. \"I'll take a coat in case it gets cold\" (I take it anyway). \"I'll put on a coat if it gets cold\" (only when it is cold).",
      [("I'll take an umbrella if it rains later, just to be safe.", "I'll take an umbrella in case it rains later, just to be safe."), ("In case you see Anna, say hello.", "If you see Anna, say hello.")],
      [("“I'll take my phone charger ____ the battery runs out.”", ["in case", "if"], "A precaution taken now is in case."),
       ("“____ you finish early, you can go home.”", ["If", "In case"], "Only when the condition is true: If."),
       ("“Save a copy of the file ____ the computer crashes.”", ["in case", "if"], "Saving now, as a precaution, is in case.")]),

    C("lib-at-last-vs-at-least", "B1", [
        I("at last", E, "finally, after a long wait", "shows relief",
          "at last!", ["At last, the rain has stopped.", "You're here at last!"]),
        I("at least", E, "not less than; anyway (something positive)", "a minimum, or a positive point in a bad situation",
          "at least ten; at least nobody was hurt", ["It will cost at least £50.", "The car is damaged, but at least nobody was hurt."])],
      "At last means finally, with relief, after waiting. At least means a minimum (\"at least an hour\") or introduces a positive point (\"at least it's sunny\"). They differ by only two letters.",
      [("The trip will take at last three hours.", "The trip will take at least three hours."), ("At least! The bus is here.", "At last! The bus is here.")],
      [("“You should drink ____ two litres of water a day.”", ["at least", "at last"], "A minimum amount is at least."),
       ("“After ten years, she ____ found her brother.”", ["at last", "at least"], "Finally, after a long wait, is at last."),
       ("“We lost the match, but ____ we scored a goal.”", ["at least", "at last"], "A positive point in a bad situation is at least.")]),

    C("lib-look-after-vs-look-for", "A2", [
        I("look after", "phrasal verb", "take care of", "look after + person / thing",
          "look after children / a pet", ["Can you look after my cat this weekend?", "Nurses look after patients."]),
        I("look for", "phrasal verb", "try to find", "look for + something lost or wanted",
          "look for keys / a job", ["I'm looking for my glasses.", "She's looking for a new job."])],
      "Look after means take care of. Look for means try to find. \"I'm looking for my dog\" (it's lost). \"I'm looking after my dog\" (I'm caring for it).",
      [("Who will look for the baby while you're at work?", "Who will look after the baby while you're at work?"), ("I'm looking after my phone. Have you seen it?", "I'm looking for my phone. Have you seen it?")],
      [("“Could you ____ my plants while I'm on holiday?”", ["look after", "look for"], "Taking care of something is look after."),
       ("“I've been ____ my passport all morning.”", ["looking for", "looking after"], "Trying to find something is look for."),
       ("“My parents ____ my children on Fridays.”", ["look after", "look for"], "Taking care of people is look after.")]),

    C("lib-give-up-vs-give-in", "B2", [
        I("give up", "phrasal verb", "stop doing or trying; stop a habit", "give up + noun / -ing",
          "give up smoking; don't give up", ["He gave up smoking last year.", "Don't give up, you're nearly there!"]),
        I("give in", "phrasal verb", "agree to something you did not want, after pressure; surrender", "often give in to someone",
          "give in to demands / pressure", ["The children asked for ice cream until their dad gave in.", "The government refused to give in to the protesters."])],
      "Give up means stop doing or trying something. Give in means finally accept what someone else wants after pressure. They overlap when a person stops resisting (\"I give up\" / \"I give in\" can both mean you admit defeat).",
      [("I've given in chocolate for a month.", "I've given up chocolate for a month."), ("He finally gave up to his children's demands.", "He finally gave in to his children's demands.")],
      [("“She's trying to ____ coffee.”", ["give up", "give in"], "Stopping a habit is give up."),
       ("“The workers went on strike until the company ____ to their demands.”", ["gave in", "gave up"], "Accepting demands after pressure is \"give in to\"."),
       ("“It's difficult, but don't ____ learning. You're making progress.”", ["give up", "give in"], "Stopping trying is give up, followed by -ing.")]),

    C("lib-mustnt-vs-dont-have-to", "B1", [
        I("mustn't", E, "it is not allowed; it is important not to", "prohibition",
          "you mustn't smoke here", ["You mustn't touch the paintings.", "We mustn't forget her birthday."]),
        I("don't have to", E, "it is not necessary (but you can if you want)", "no obligation",
          "you don't have to come", ["You don't have to bring anything.", "It's Saturday, so I don't have to work."])],
      "Mustn't means don't do it (it is forbidden or a bad idea). Don't have to means it is not necessary. \"You mustn't park here\" (not allowed). \"You don't have to pay\" (it's free). In positive sentences, \"must\" and \"have to\" are much closer in meaning.",
      [("You don't have to use your phone during the exam. It's against the rules.", "You mustn't use your phone during the exam. It's against the rules."), ("You mustn't wear a tie. It's a casual party.", "You don't have to wear a tie. It's a casual party.")],
      [("“The museum is free. You ____ pay.”", ["don't have to", "mustn't"], "It is not necessary, so don't have to."),
       ("“You ____ swim here. The water is dangerous.”", ["mustn't", "don't have to"], "It is forbidden, so mustn't."),
       ("“We ____ get up early tomorrow. It's a holiday.”", ["don't have to", "mustn't"], "There is no obligation, so don't have to.")],
      regional=[("american", "\"Mustn't\" is rare in American English; Americans usually say \"can't\" or \"must not\".")],
      title="“Mustn't” or “don't have to”?"),

    C("lib-would-rather-vs-had-better", "B2", [
        I("would rather", E, "would prefer", "would rather + infinitive without to; short form 'd rather",
          "I'd rather stay; I'd rather not", ["I would rather stay at home tonight.", "I would rather not talk about it."]),
        I("had better", E, "it is a good idea to (or something bad may happen)", "had better + infinitive without to; short form 'd better",
          "you'd better hurry", ["You had better take a coat. It's cold.", "We had better leave now or we'll miss the train."])],
      "Would rather expresses preference. Had better gives advice or a warning, often about the present or near future. Both have the short form 'd, so listen for \"rather\" or \"better\".",
      [("It's late. You'd rather go now, or you'll miss the last bus.", "It's late. You'd better go now, or you'll miss the last bus."), ("I'd better have tea than coffee.", "I'd rather have tea than coffee.")],
      [("“\"Coffee or tea?\" \"I'd ____ have tea, please.\"”", ["rather", "better"], "A preference is would rather."),
       ("“You'd ____ hurry, or you'll be late.”", ["better", "rather"], "Advice with a warning is had better."),
       ("“I'd ____ walk than wait for the bus.”", ["rather", "better"], "A preference between two options is would rather ... than.")]),

    C("lib-for-example-vs-such-as", "B1", [
        I("for example", E, "used to give an example, often in a new sentence or clause", "between commas, or at the start of a sentence",
          "For example, ...", ["Some fruits are high in vitamin C. For example, oranges and kiwis.", "Many cities, for example Paris, are expensive."]),
        I("such as", E, "used to introduce examples directly after a noun", "noun + such as + examples; no comma needed before the examples",
          "sports such as tennis", ["I like sports such as tennis and golf.", "Avoid sugary drinks such as cola."])],
      "Such as introduces examples directly after a noun (\"cities such as Rome\"). For example can start a sentence or clause and can introduce a whole sentence. \"For example\" can often replace \"such as\" with commas, but \"such as\" cannot start a sentence that gives a full example.",
      [("There are many things you can do to save money. Such as, you can cook at home.", "There are many things you can do to save money. For example, you can cook at home."), ("I enjoy activities for example hiking and swimming.", "I enjoy activities such as hiking and swimming.")],
      [("“There are many ways to relax. ____, you could try yoga.”", ["For example", "Such as"], "Starting a sentence that gives a full example uses For example."),
       ("“I love Italian dishes ____ pasta and pizza.”", ["such as", "for example"], "Examples straight after a noun, with no commas, use such as."),
       ("“Some animals sleep through the winter. ____, bears do this.”", ["For example", "Such as"], "A new sentence giving an example starts with For example; such as cannot start a sentence like this.")]),

    C("lib-be-about-to-vs-be-going-to", "B2", [
        I("be about to", E, "going to happen very soon, in the next moment", "be about to + infinitive; usually no time expression",
          "the film is about to start", ["Hurry! The train is about to leave.", "I was about to call you."]),
        I("be going to", E, "a plan or intention; a prediction from present evidence", "be going to + infinitive; can have time expressions",
          "I'm going to travel next year", ["We are going to visit my aunt next week.", "Look at those clouds. It is going to rain."])],
      "Be about to means very soon, in the next moment, and is not used with time expressions like \"tomorrow\". Be going to shows plans or predictions and can be used with any future time.",
      [("I'm about to visit Peru next summer.", "I'm going to visit Peru next summer."), ("The film is about to start tomorrow at eight.", "The film is going to start tomorrow at eight.")],
      [("“I'm ____ leave for the airport tomorrow morning.”", ["going to", "about to"], "A plan with a time expression (tomorrow morning) uses be going to; be about to is not used with a future time."),
       ("“Next year I'm ____ study medicine.”", ["going to", "about to"], "A plan with a future time (next year) uses be going to; be about to cannot take a time expression."),
       ("“We're ____ have a baby in June.”", ["going to", "about to"], "A future time (in June) rules out be about to.")]),

    C("lib-so-vs-such", "B1", [
        I("so", "adverb", "to such a great degree", "so + adjective / adverb; so many / much + noun",
          "so tired; so quickly", ["I'm so tired.", "She speaks so quickly."]),
        I("such", "determiner", "used to emphasise a noun", "such (a / an) + adjective + noun",
          "such a nice day; such good food", ["It was such a nice day.", "They're such kind people."])],
      "Use so before an adjective without a noun (\"so hot\"). Use such before a noun phrase (\"such a hot day\", \"such hot weather\"). Both can be followed by \"that\": \"It was so hot that ...\" / \"It was such a hot day that ...\".",
      [("It was so a beautiful day.", "It was such a beautiful day."), ("The film was such boring.", "The film was so boring.")],
      [("“She's ____ a good teacher.”", ["such", "so"], "Before a / an + adjective + noun, use such."),
       ("“Why are you ____ angry?”", ["so", "such"], "Before an adjective alone, use so."),
       ("“We had ____ fun that we stayed until midnight.”", ["such", "so"], "Before an uncountable noun (fun), use such.")]),

    C("lib-on-the-other-hand-vs-on-the-contrary", "C1", [
        I("on the other hand", E, "used to introduce a different, contrasting point", "compares two sides of a situation; often after \"on the one hand\"",
          "On the one hand ..., on the other hand ...", ["The job pays well. On the other hand, the hours are long.", "On the other hand, the city is very safe."]),
        I("on the contrary", E, "used to say that the opposite of what was said is true", "rejects a previous statement",
          "\"Was it boring?\" \"On the contrary, ...\"", ["\"Was the film boring?\" \"On the contrary, it was fascinating.\"", "He isn't lazy. On the contrary, he works very hard."])],
      "On the other hand adds a contrasting point; both points can be true. On the contrary says the previous idea is wrong and the opposite is true. Learners often use \"on the contrary\" where \"on the other hand\" is needed.",
      [("The flat is small. On the contrary, it's very cheap.", "The flat is small. On the other hand, it's very cheap."), ("\"You must be tired.\" \"On the other hand, I feel great!\"", "\"You must be tired.\" \"On the contrary, I feel great!\"")],
      [("“Living in the city is exciting. ____, it can be expensive.”", ["On the other hand", "On the contrary"], "Both points are true, so On the other hand."),
       ("“\"I thought you hated sport.\" \"____, I love it!\"”", ["On the contrary", "On the other hand"], "Saying the opposite of the previous idea is On the contrary."),
       ("“Cars are convenient. ____, they cause pollution.”", ["On the other hand", "On the contrary"], "A second, contrasting point that is also true uses On the other hand.")]),
]
