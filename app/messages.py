"""Everything the server says, in six languages: hi, en, te, mr, gu, bn.

Each entry has a `display` form (shown on screen) and a `speak` form (read aloud).
- Hindi: display is Hinglish in Roman script (how workers text each other on WhatsApp),
  speech is Devanagari, because Hindi voices pronounce Devanagari correctly and mangle Roman.
  Written as a tuple: (roman, devanagari).
- Every other language: one string in its own script, used for both.

A template value can itself be a (display, speak) tuple; `say()` picks the right half.
"""
from datetime import date, timedelta

from .money import indian_group
from .timeutil import short_date

LANGS = ("hi", "en", "te", "mr", "gu", "bn")
DEFAULT_LANG = "hi"

# How a contractor's name is said politely in each language: "Sharma ji", "Sharma garu", ...
HONORIFIC = {
    "hi": ("ji", "जी"), "en": ("", ""), "te": ("గారు", "గారు"), "mr": ("जी", "जी"),
    "gu": ("જી", "જી"), "bn": ("বাবু", "বাবু"),
}

M = {
    "unclear_audio": {
        "hi": ("Awaaz saaf nahi aayi, thoda paas aakar dobara boliye.", "आवाज़ साफ़ नहीं आई, थोड़ा पास आकर दोबारा बोलिए।"),
        "en": "Couldn't hear clearly. Please come a little closer and speak again.",
        "te": "స్పష్టంగా వినిపించలేదు. కొంచెం దగ్గరగా వచ్చి మళ్ళీ చెప్పండి.",
        "mr": "आवाज स्पष्ट आला नाही. जरा जवळ येऊन पुन्हा बोला.",
        "gu": "અવાજ સ્પષ્ટ ન આવ્યો. થોડા નજીક આવીને ફરી બોલો.",
        "bn": "আওয়াজ পরিষ্কার আসেনি। একটু কাছে এসে আবার বলুন।",
    },
    "ask_intent": {
        "hi": ("Kaam likhna hai ya paisa mila?", "काम लिखना है या पैसा मिला?"),
        "en": "Do you want to record work, or did you get paid?",
        "te": "పని రాయాలా, లేక డబ్బులు వచ్చాయా?",
        "mr": "काम लिहायचं आहे की पैसे मिळाले?",
        "gu": "કામ લખવું છે કે પૈસા મળ્યા?",
        "bn": "কাজ লিখবেন, নাকি টাকা পেয়েছেন?",
    },
    "ask_contractor_work": {
        "hi": ("Kiski site pe kaam kiya?", "किसकी साइट पे काम किया?"),
        "en": "Whose site did you work at?",
        "te": "ఎవరి సైట్‌లో పని చేశారు?",
        "mr": "कोणाच्या साईटवर काम केलं?",
        "gu": "કોની સાઇટ પર કામ કર્યું?",
        "bn": "কার সাইটে কাজ করেছেন?",
    },
    "ask_contractor_payment": {
        "hi": ("Kisne paise diye?", "किसने पैसे दिए?"),
        "en": "Who paid you?",
        "te": "ఎవరు డబ్బులు ఇచ్చారు?",
        "mr": "कोणी पैसे दिले?",
        "gu": "કોણે પૈસા આપ્યા?",
        "bn": "কে টাকা দিয়েছেন?",
    },
    "ask_wage": {
        "hi": ("Kitne rupaye tay hue the?", "कितने रुपये तय हुए थे?"),
        "en": "How much was agreed for the work?",
        "te": "ఎంత కూలి మాట్లాడుకున్నారు?",
        "mr": "किती रुपये ठरले होते?",
        "gu": "કેટલા રૂપિયા નક્કી થયા હતા?",
        "bn": "কত টাকা ঠিক হয়েছিল?",
    },
    "ask_hours": {
        "hi": ("Kitne ghante kaam kiya? Ya pura din, aadha din?", "कितने घंटे काम किया? या पूरा दिन, आधा दिन?"),
        "en": "How many hours did you work? Or full day, half day?",
        "te": "ఎన్ని గంటలు పని చేశారు? లేక పూర్తి రోజు, సగం రోజు?",
        "mr": "किती तास काम केलं? की पूर्ण दिवस, अर्धा दिवस?",
        "gu": "કેટલા કલાક કામ કર્યું? કે આખો દિવસ, અડધો દિવસ?",
        "bn": "কত ঘণ্টা কাজ করেছেন? নাকি সারা দিন, আধা দিন?",
    },
    "ask_amount": {
        "hi": ("Kitne rupaye mile?", "कितने रुपये मिले?"),
        "en": "How much did you get?",
        "te": "ఎన్ని రూపాయలు వచ్చాయి?",
        "mr": "किती रुपये मिळाले?",
        "gu": "કેટલા રૂપિયા મળ્યા?",
        "bn": "কত টাকা পেয়েছেন?",
    },
    "ask_advance": {
        "hi": ("Kitna advance mila? Nahi mila toh 'zero' boliye.", "कितना एडवांस मिला? नहीं मिला तो ज़ीरो बोलिए।"),
        "en": "How much advance did you get? Say 'zero' if none.",
        "te": "ఎంత అడ్వాన్స్ వచ్చింది? రాకపోతే 'జీరో' అనండి.",
        "mr": "किती ॲडव्हान्स मिळाला? नसेल तर 'झिरो' म्हणा.",
        "gu": "કેટલો એડવાન્સ મળ્યો? ન મળ્યો હોય તો 'ઝીરો' બોલો.",
        "bn": "কত অ্যাডভান্স পেয়েছেন? না পেলে 'জিরো' বলুন।",
    },
    "ask_date": {
        "hi": ("Kis din ka hai? Aaj, kal ya parson?", "किस दिन का है? आज, कल या परसों?"),
        "en": "Which day? Today, yesterday or the day before?",
        "te": "ఏ రోజు? ఈ రోజు, నిన్న లేక మొన్న?",
        "mr": "कोणत्या दिवसाचं? आज, काल की परवा?",
        "gu": "કયા દિવસનું? આજે, ગઈકાલે કે પરમદિવસે?",
        "bn": "কোন দিনের? আজ, গতকাল নাকি পরশু?",
    },
    "ask_which_field": {
        "hi": ("Kya galat hai, naam ya paise? Ya ghante, advance, din?", "क्या ग़लत है, नाम या पैसे? या घंटे, एडवांस, दिन?"),
        "en": "What's wrong, the name or the money? Or hours, advance, day?",
        "te": "ఏది తప్పు, పేరా డబ్బులా? లేక గంటలు, అడ్వాన్స్, రోజు?",
        "mr": "काय चुकलं, नाव की पैसे? की तास, ॲडव्हान्स, दिवस?",
        "gu": "શું ખોટું છે, નામ કે પૈસા? કે કલાક, એડવાન્સ, દિવસ?",
        "bn": "কী ভুল, নাম না টাকা? নাকি ঘণ্টা, অ্যাডভান্স, দিন?",
    },
    "ask_yes_no": {
        "hi": ("Haan ya nahi boliye.", "हाँ या नहीं बोलिए।"),
        "en": "Please say yes or no.",
        "te": "అవును లేదా కాదు అనండి.",
        "mr": "हो किंवा नाही म्हणा.",
        "gu": "હા કે ના બોલો.",
        "bn": "হ্যাঁ বা না বলুন।",
    },
    "try_typing": {
        "hi": ("Samajh nahi aaya. Neeche likh bhi sakte hain.", "समझ नहीं आया। नीचे लिख भी सकते हैं।"),
        "en": "Didn't understand. You can also type below.",
        "te": "అర్థం కాలేదు. కింద టైప్ కూడా చేయొచ్చు.",
        "mr": "समजलं नाही. खाली लिहूही शकता.",
        "gu": "સમજાયું નહીં. નીચે લખી પણ શકો છો.",
        "bn": "বুঝতে পারিনি। নিচে লিখতেও পারেন।",
    },
    "suspicious_money": {
        "hi": ("Aapne {amount} rupaye bola, sahi hai?", "आपने {amount} रुपये बोला, सही है?"),
        "en": "You said {amount} rupees, is that right?",
        "te": "మీరు {amount} రూపాయలు అన్నారు, సరైనదేనా?",
        "mr": "तुम्ही {amount} रुपये म्हणालात, बरोबर आहे का?",
        "gu": "તમે {amount} રૂપિયા કહ્યું, સાચું છે?",
        "bn": "আপনি {amount} টাকা বললেন, ঠিক তো?",
    },
    "suspicious_hours": {
        "hi": ("Aapne {hours} ghante bola, sahi hai?", "आपने {hours} घंटे बोला, सही है?"),
        "en": "You said {hours} hours, is that right?",
        "te": "మీరు {hours} గంటలు అన్నారు, సరైనదేనా?",
        "mr": "तुम्ही {hours} तास म्हणालात, बरोबर आहे का?",
        "gu": "તમે {hours} કલાક કહ્યું, સાચું છે?",
        "bn": "আপনি {hours} ঘণ্টা বললেন, ঠিক তো?",
    },
    "multi_day": {
        "hi": ("Har din ka alag likhenge. Ek din ka kaam boliye.", "हर दिन का अलग लिखेंगे। एक दिन का काम बोलिए।"),
        "en": "We record each day separately. Please tell me one day's work.",
        "te": "ప్రతి రోజు విడిగా రాస్తాం. ఒక రోజు పని చెప్పండి.",
        "mr": "प्रत्येक दिवस वेगळा लिहू. एका दिवसाचं काम सांगा.",
        "gu": "દરેક દિવસ અલગ લખીશું. એક દિવસનું કામ બોલો.",
        "bn": "প্রতিদিন আলাদা লিখব। এক দিনের কাজ বলুন।",
    },
    "future_date": {
        "hi": ("Aage ki tarikh ka kaam nahi likh sakte. Kis din ka kaam tha?",
               "आगे की तारीख़ का काम नहीं लिख सकते। किस दिन का काम था?"),
        "en": "Can't record work for a future date. Which day was the work?",
        "te": "ముందు తేదీకి పని రాయలేం. ఏ రోజు పని చేశారు?",
        "mr": "पुढच्या तारखेचं काम लिहू शकत नाही. कोणत्या दिवशी काम होतं?",
        "gu": "આગળની તારીખનું કામ લખી શકાય નહીં. કયા દિવસે કામ હતું?",
        "bn": "ভবিষ্যতের তারিখের কাজ লেখা যায় না। কোন দিন কাজ ছিল?",
    },
    "too_old": {
        "hi": ("Itni purani tarikh nahi likh sakte. Kis din ka kaam tha?",
               "इतनी पुरानी तारीख़ नहीं लिख सकते। किस दिन का काम था?"),
        "en": "That date is too old to record. Which day was the work?",
        "te": "అంత పాత తేదీ రాయలేం. ఏ రోజు పని చేశారు?",
        "mr": "इतकी जुनी तारीख लिहू शकत नाही. कोणत्या दिवशी काम होतं?",
        "gu": "આટલી જૂની તારીખ લખી શકાય નહીં. કયા દિવસે કામ હતું?",
        "bn": "এত পুরোনো তারিখ লেখা যায় না। কোন দিন কাজ ছিল?",
    },
    "cancelled": {
        "hi": ("Theek hai, kuch nahi likha.", "ठीक है, कुछ नहीं लिखा।"),
        "en": "Okay, nothing was recorded.",
        "te": "సరే, ఏమీ రాయలేదు.",
        "mr": "ठीक आहे, काहीही लिहिलं नाही.",
        "gu": "ઠીક છે, કંઈ લખ્યું નથી.",
        "bn": "ঠিক আছে, কিছু লেখা হয়নি।",
    },
    "saved": {
        "hi": ("Likh liya.", "लिख लिया।"),
        "en": "Saved.",
        "te": "రాసుకున్నాం.",
        "mr": "लिहून घेतलं.",
        "gu": "લખી લીધું.",
        "bn": "লিখে নিলাম।",
    },
    "ask_phone": {
        "hi": ("{name} ka number boliye.", "{name} का नंबर बोलिए।"),
        "en": "Please say {name}'s phone number.",
        "te": "{name}, ఫోన్ నంబర్ చెప్పండి.",
        "mr": "{name} यांचा नंबर सांगा.",
        "gu": "{name}નો નંબર બોલો.",
        "bn": "{name}র নম্বর বলুন।",
    },
    "bad_phone": {
        "hi": ("Number samajh nahi aaya. 10 ank boliye ya likhiye.", "नंबर समझ नहीं आया। दस अंक बोलिए या लिखिए।"),
        "en": "Couldn't get the number. Say or type 10 digits.",
        "te": "నంబర్ అర్థం కాలేదు. 10 అంకెలు చెప్పండి లేదా టైప్ చేయండి.",
        "mr": "नंबर समजला नाही. 10 अंक बोला किंवा लिहा.",
        "gu": "નંબર સમજાયો નહીં. 10 આંકડા બોલો કે લખો.",
        "bn": "নম্বর বুঝতে পারিনি। 10টি সংখ্যা বলুন বা লিখুন।",
    },
    "not_found": {
        "hi": ("{name} naam ka koi hisaab nahi mila.", "{name} नाम का कोई हिसाब नहीं मिला।"),
        "en": "No account found for {name}.",
        "te": "{name} పేరుతో లెక్క ఏదీ లేదు.",
        "mr": "{name} नावाचा कोणताही हिशोब सापडला नाही.",
        "gu": "{name} નામનો કોઈ હિસાબ મળ્યો નથી.",
        "bn": "{name} নামে কোনো হিসাব পাওয়া যায়নি।",
    },
    "no_dues": {
        "hi": ("Kisi ka paisa baaki nahi hai.", "किसी का पैसा बाकी नहीं है।"),
        "en": "Nobody owes you money right now.",
        "te": "ఎవరి దగ్గరా డబ్బులు బాకీ లేవు.",
        "mr": "कोणाकडेही पैसे बाकी नाहीत.",
        "gu": "કોઈની પાસે પૈસા બાકી નથી.",
        "bn": "কারও কাছে টাকা বাকি নেই।",
    },
    "no_entries": {
        "hi": ("Abhi koi hisaab nahi hai.", "अभी कोई हिसाब नहीं है।"),
        "en": "No records yet.",
        "te": "ఇంకా లెక్కలు ఏవీ లేవు.",
        "mr": "अजून कोणताही हिशोब नाही.",
        "gu": "હજી કોઈ હિસાબ નથી.",
        "bn": "এখনও কোনো হিসাব নেই।",
    },
    "new_name": {
        "hi": ("Naya naam.", "नया नाम।"),
        "en": "New name.",
        "te": "కొత్త పేరు.",
        "mr": "नवीन नाव.",
        "gu": "નવું નામ.",
        "bn": "নতুন নাম।",
    },
    "duplicate_day": {
        "hi": ("{name} ka {day} ka kaam pehle se likha hai. Phir bhi dobara likhna hai?",
               "{name} का {day} का काम पहले से लिखा है। फिर भी दोबारा लिखना है?"),
        "en": "{name}'s work for {day} is already recorded. Record it again anyway?",
        "te": "{name} దగ్గర {day} పని ఇప్పటికే రాసి ఉంది. అయినా మళ్ళీ రాయాలా?",
        "mr": "{name} यांचं {day} चं काम आधीच लिहिलं आहे. तरीही पुन्हा लिहायचं का?",
        "gu": "{name}નું {day}નું કામ પહેલેથી લખેલું છે. છતાં ફરી લખવું છે?",
        "bn": "{name}র {day}-এর কাজ আগেই লেখা আছে। তবুও আবার লিখবেন?",
    },
    # ---- read-back
    "readback_work": {
        "hi": ("{name}{site}, {day} {work}, {wage} rupaye tay, {adv}. Sahi hai?",
               "{name}{site}, {day} {work}, {wage} रुपये तय, {adv}। सही है?"),
        "en": "{name}{site}, {day}: {work}, {wage} rupees agreed, {adv}. Is that right?",
        "te": "{name}{site}, {day} {work}, {wage} రూపాయలు కూలి, {adv}. సరైనదేనా?",
        "mr": "{name}{site}, {day} {work}, {wage} रुपये ठरले, {adv}. बरोबर आहे का?",
        "gu": "{name}{site}, {day} {work}, {wage} રૂપિયા નક્કી, {adv}. સાચું છે?",
        "bn": "{name}{site}, {day} {work}, {wage} টাকা ঠিক, {adv}। ঠিক আছে?",
    },
    "below_min": {
        "hi": ("Dhyan dijiye: is kaam ki sarkari nyuntam mazdoori {min} rupaye hai. Yeh {short} rupaye kam hai.",
               "ध्यान दीजिए: इस काम की सरकारी न्यूनतम मज़दूरी {min} रुपये है। यह {short} रुपये कम है।"),
        "en": "Please note: the legal minimum wage for this work is {min} rupees. This is {short} rupees less.",
        "te": "గమనించండి: ఈ పనికి ప్రభుత్వ కనీస కూలి {min} రూపాయలు. ఇది {short} రూపాయలు తక్కువ.",
        "mr": "लक्षात घ्या: या कामाची सरकारी किमान मजुरी {min} रुपये आहे. ही {short} रुपये कमी आहे.",
        "gu": "ધ્યાન આપો: આ કામનું સરકારી લઘુતમ વેતન {min} રૂપિયા છે. આ {short} રૂપિયા ઓછું છે.",
        "bn": "খেয়াল করুন: এই কাজের সরকারি ন্যূনতম মজুরি {min} টাকা। এটা {short} টাকা কম।",
    },
    "readback_payment": {
        "hi": ("{name} ne {day} {amount} rupaye diye. Sahi hai?", "{name} ने {day} {amount} रुपये दिए। सही है?"),
        "en": "{name} paid {amount} rupees {day}. Is that right?",
        "te": "{name} {day} {amount} రూపాయలు ఇచ్చారు. సరైనదేనా?",
        "mr": "{name} यांनी {day} {amount} रुपये दिले. बरोबर आहे का?",
        "gu": "{name}એ {day} {amount} રૂપિયા આપ્યા. સાચું છે?",
        "bn": "{name} {day} {amount} টাকা দিয়েছেন। ঠিক আছে?",
    },
    "site": {
        "hi": (", {site} site", ", {site} साइट"), "en": ", {site} site", "te": ", {site} సైట్",
        "mr": ", {site} साईट", "gu": ", {site} સાઇટ", "bn": ", {site} সাইট",
    },
    "adv_yes": {
        "hi": ("{amount} advance", "{amount} एडवांस"), "en": "{amount} advance", "te": "{amount} అడ్వాన్స్",
        "mr": "{amount} ॲडव्हान्स", "gu": "{amount} એડવાન્સ", "bn": "{amount} অ্যাডভান্স",
    },
    "adv_no": {
        "hi": ("advance nahi", "एडवांस नहीं"), "en": "no advance", "te": "అడ్వాన్స్ లేదు",
        "mr": "ॲडव्हान्स नाही", "gu": "એડવાન્સ નહીં", "bn": "অ্যাডভান্স নেই",
    },
    "today": {"hi": ("aaj", "आज"), "en": "today", "te": "ఈ రోజు", "mr": "आज", "gu": "આજે", "bn": "আজ"},
    "yesterday": {"hi": ("kal", "कल"), "en": "yesterday", "te": "నిన్న", "mr": "काल", "gu": "ગઈકાલે", "bn": "গতকাল"},
    "day_before": {"hi": ("parson", "परसों"), "en": "the day before yesterday", "te": "మొన్న", "mr": "परवा",
                   "gu": "પરમદિવસે", "bn": "পরশু"},
    "hours": {"hi": ("{h} ghante", "{h} घंटे"), "en": "{h} hours", "te": "{h} గంటలు", "mr": "{h} तास",
              "gu": "{h} કલાક", "bn": "{h} ঘণ্টা"},
    "full_day": {"hi": ("pura din", "पूरा दिन"), "en": "full day", "te": "పూర్తి రోజు", "mr": "पूर्ण दिवस",
                 "gu": "આખો દિવસ", "bn": "সারা দিন"},
    "half_day": {"hi": ("aadha din", "आधा दिन"), "en": "half day", "te": "సగం రోజు", "mr": "अर्धा दिवस",
                 "gu": "અડધો દિવસ", "bn": "আধা দিন"},
    # ---- answers to voice questions
    "bal_due": {
        "hi": ("{name} ka {amount} baaki hai.", "{name} का {amount} बाकी है।"),
        "en": "{name} owes you {amount}.",
        "te": "{name} ఇంకా {amount} ఇవ్వాలి.",
        "mr": "{name} यांच्याकडून {amount} येणे बाकी आहे.",
        "gu": "{name} પાસેથી {amount} લેવાના બાકી છે.",
        "bn": "{name}র কাছে {amount} বাকি আছে।",
    },
    "bal_over": {
        "hi": ("{name} ne {amount} zyada diye hain.", "{name} ने {amount} ज़्यादा दिए हैं।"),
        "en": "{name} has paid you {amount} extra.",
        "te": "{name} {amount} ఎక్కువ ఇచ్చారు.",
        "mr": "{name} यांनी {amount} जास्त दिले आहेत.",
        "gu": "{name}એ {amount} વધારે આપ્યા છે.",
        "bn": "{name} {amount} বেশি দিয়েছেন।",
    },
    "bal_even": {
        "hi": ("{name} ka hisaab barabar hai.", "{name} का हिसाब बराबर है।"),
        "en": "Your account with {name} is settled.",
        "te": "{name}: లెక్క సరిపోయింది.",
        "mr": "{name} यांच्याशी हिशोब बरोबर आहे.",
        "gu": "{name} સાથે હિસાબ સરભર છે.",
        "bn": "{name}র সঙ্গে হিসাব মিটে গেছে।",
    },
    "p_confirmed": {"hi": ("{n} din confirmed", "{n} दिन पक्के"), "en": "{n} day(s) confirmed",
                    "te": "{n} రోజులు ఖాయం", "mr": "{n} दिवस पक्के", "gu": "{n} દિવસ પાકા", "bn": "{n} দিন পাকা"},
    "p_waiting": {"hi": ("{n} din ka jawab nahi aaya", "{n} दिन का जवाब नहीं आया"), "en": "{n} day(s) awaiting reply",
                  "te": "{n} రోజులకు జవాబు రాలేదు", "mr": "{n} दिवसांचं उत्तर आलं नाही",
                  "gu": "{n} દિવસનો જવાબ નથી આવ્યો", "bn": "{n} দিনের উত্তর আসেনি"},
    "p_disputed": {"hi": ("{n} entry pe jhagda hai", "{n} एंट्री पे झगड़ा है"), "en": "{n} entry(ies) disputed",
                   "te": "{n} ఎంట్రీలపై వివాదం ఉంది", "mr": "{n} नोंदींवर वाद आहे", "gu": "{n} એન્ટ્રી પર વિવાદ છે",
                   "bn": "{n}টি এন্ট্রিতে বিবাদ আছে"},
    "this_week": {"hi": ("Is hafte", "इस हफ़्ते"), "en": "This week", "te": "ఈ వారం", "mr": "या आठवड्यात",
                  "gu": "આ અઠવાડિયે", "bn": "এই সপ্তাহে"},
    "last_week": {"hi": ("Pichhle hafte", "पिछले हफ़्ते"), "en": "Last week", "te": "గత వారం", "mr": "मागच्या आठवड्यात",
                  "gu": "ગયા અઠવાડિયે", "bn": "গত সপ্তাহে"},
    "week_none": {"hi": ("{label} koi kaam nahi likha.", "{label} कोई काम नहीं लिखा।"), "en": "{label}: no work recorded.",
                  "te": "{label} ఏ పనీ రాయలేదు.", "mr": "{label} कोणतंही काम लिहिलं नाही.",
                  "gu": "{label} કોઈ કામ લખ્યું નથી.", "bn": "{label} কোনো কাজ লেখা হয়নি।"},
    "week_total": {"hi": ("{label} {n} din kaam kiya: {list}.", "{label} {n} दिन काम किया: {list}।"),
                   "en": "{label} you worked {n} day(s): {list}.", "te": "{label} {n} రోజులు పని చేశారు: {list}.",
                   "mr": "{label} {n} दिवस काम केलं: {list}.", "gu": "{label} {n} દિવસ કામ કર્યું: {list}.",
                   "bn": "{label} {n} দিন কাজ করেছেন: {list}।"},
    "dues_total": {"hi": ("{list}. Kul {total} baaki.", "{list}। कुल {total} बाकी।"), "en": "{list}. Total due {total}.",
                   "te": "{list}. మొత్తం {total} రావాలి.", "mr": "{list}. एकूण {total} बाकी.",
                   "gu": "{list}. કુલ {total} બાકી.", "bn": "{list}। মোট {total} বাকি।"},
    "hisaab_one": {"hi": ("{name} ka hisaab taiyaar hai.", "{name} का हिसाब तैयार है।"), "en": "{name}'s account is ready.",
                   "te": "{name}: లెక్క సిద్ధంగా ఉంది.", "mr": "{name} यांचा हिशोब तयार आहे.",
                   "gu": "{name}નો હિસાબ તૈયાર છે.", "bn": "{name}র হিসাব তৈরি।"},
    "hisaab_pick": {"hi": ("Kiska hisaab? Neeche chuniye.", "किसका हिसाब? नीचे चुनिए।"), "en": "Whose account? Choose below.",
                    "te": "ఎవరి లెక్క? కింద ఎంచుకోండి.", "mr": "कोणाचा हिशोब? खाली निवडा.",
                    "gu": "કોનો હિસાબ? નીચે પસંદ કરો.", "bn": "কার হিসাব? নিচে বেছে নিন।"},
    # ---- server errors shown to the worker
    "stt_off": {"hi": ("Speech key not set (STT_API_KEY). Phone ki apni awaaz pehchaan ya typing chalegi.",
                       "आवाज़ वाली चाबी नहीं लगी है। नीचे लिखिए।"),
                "en": "Speech key not set (STT_API_KEY). Use the phone's own speech recognition or type.",
                "te": "Speech key not set (STT_API_KEY). ఫోన్ సొంత వాయిస్ గుర్తింపు లేదా టైపింగ్ వాడండి.",
                "mr": "Speech key not set (STT_API_KEY). फोनची स्वतःची आवाज ओळख किंवा टाइपिंग वापरा.",
                "gu": "Speech key not set (STT_API_KEY). ફોનની પોતાની અવાજ ઓળખ કે ટાઇપિંગ વાપરો.",
                "bn": "Speech key not set (STT_API_KEY). ফোনের নিজস্ব ভয়েস চেনা বা টাইপিং ব্যবহার করুন।"},
    "rate_limited": {"hi": ("Thoda ruk kar dobara koshish kijiye.", "थोड़ा रुककर दोबारा कोशिश कीजिए।"),
                     "en": "Please wait a little and try again.", "te": "కొంచెం ఆగి మళ్ళీ ప్రయత్నించండి.",
                     "mr": "जरा थांबून पुन्हा प्रयत्न करा.", "gu": "થોડું રોકાઈને ફરી પ્રયત્ન કરો.",
                     "bn": "একটু থেমে আবার চেষ্টা করুন।"},
    # ---- WhatsApp message to the contractor (contractor's language; Hindi in Devanagari)
    "wa_head": {"hi": "नमस्ते {name}, मैं {worker}। मज़दूरी डायरी में मैंने लिखा है:",
                "en": "Hello {name}, this is {worker}. I have recorded in Mazdoori Diary:",
                "te": "నమస్తే {name}, నేను {worker}. మజ్దూరీ డైరీలో ఇలా రాశాను:",
                "mr": "नमस्कार {name}, मी {worker}. मजुरी डायरीत मी लिहिलं आहे:",
                "gu": "નમસ્તે {name}, હું {worker}. મજૂરી ડાયરીમાં મેં લખ્યું છે:",
                "bn": "নমস্কার {name}, আমি {worker}। মজুরি ডায়েরিতে আমি লিখেছি:"},
    "wa_fix": {"hi": "सुधार: ", "en": "Correction: ", "te": "సవరణ: ", "mr": "दुरुस्ती: ", "gu": "સુધારો: ",
               "bn": "সংশোধন: "},
    "wa_paid": {"hi": "{date}: आपने ₹{amount} दिए", "en": "{date}: you paid ₹{amount}",
                "te": "{date}: మీరు ₹{amount} ఇచ్చారు", "mr": "{date}: तुम्ही ₹{amount} दिले",
                "gu": "{date}: તમે ₹{amount} આપ્યા", "bn": "{date}: আপনি ₹{amount} দিয়েছেন"},
    "wa_work": {"hi": "{date}: {work}, ₹{wage} तय", "en": "{date}: {work}, ₹{wage} agreed",
                "te": "{date}: {work}, ₹{wage} కూలి", "mr": "{date}: {work}, ₹{wage} ठरले",
                "gu": "{date}: {work}, ₹{wage} નક્કી", "bn": "{date}: {work}, ₹{wage} ঠিক"},
    "wa_adv": {"hi": ", ₹{amount} एडवांस", "en": ", ₹{amount} advance", "te": ", ₹{amount} అడ్వాన్స్",
               "mr": ", ₹{amount} ॲडव्हान्स", "gu": ", ₹{amount} એડવાન્સ", "bn": ", ₹{amount} অ্যাডভান্স"},
    "wa_noadv": {"hi": ", एडवांस नहीं", "en": ", no advance", "te": ", అడ్వాన్స్ లేదు", "mr": ", ॲडव्हान्स नाही",
                 "gu": ", એડવાન્સ નહીં", "bn": ", অ্যাডভান্স নেই"},
    "wa_site": {"hi": " ({site} साइट)", "en": " ({site} site)", "te": " ({site} సైట్)", "mr": " ({site} साईट)",
                "gu": " ({site} સાઇટ)", "bn": " ({site} সাইট)"},
    "wa_cta": {"hi": "सही है तो 'हाँ' दबाइए, ग़लत है तो सही बताइए:",
               "en": "If this is right, tap 'Yes'. If not, tell us what is correct:",
               "te": "సరైనదైతే 'అవును' నొక్కండి, తప్పైతే సరైనది చెప్పండి:",
               "mr": "बरोबर असेल तर 'हो' दाबा, चुकीचं असेल तर बरोबर काय ते सांगा:",
               "gu": "સાચું હોય તો 'હા' દબાવો, ખોટું હોય તો સાચું શું છે તે જણાવો:",
               "bn": "ঠিক হলে 'হ্যাঁ' টিপুন, ভুল হলে ঠিকটা জানান:"},
    "wa_payroll": {"hi": "आपके सभी मज़दूरों का हफ़्ते का हिसाब एक जगह:",
                   "en": "Weekly account of all your workers in one place:",
                   "te": "మీ కార్మికులందరి వారపు లెక్క ఒకే చోట:",
                   "mr": "तुमच्या सर्व मजुरांचा आठवड्याचा हिशोब एकाच ठिकाणी:",
                   "gu": "તમારા બધા મજૂરોનો અઠવાડિયાનો હિસાબ એક જગ્યાએ:",
                   "bn": "আপনার সব শ্রমিকের সাপ্তাহিক হিসাব এক জায়গায়:"},
    "rem_head": {"hi": "नमस्ते {name}, मैं {worker}। ये {n} एंट्री आपके जवाब का इंतज़ार कर रही हैं:",
                 "en": "Hello {name}, this is {worker}. These {n} entries are waiting for your reply:",
                 "te": "నమస్తే {name}, నేను {worker}. ఈ {n} ఎంట్రీలు మీ జవాబు కోసం ఎదురుచూస్తున్నాయి:",
                 "mr": "नमस्कार {name}, मी {worker}. या {n} नोंदी तुमच्या उत्तराची वाट पाहत आहेत:",
                 "gu": "નમસ્તે {name}, હું {worker}. આ {n} એન્ટ્રી તમારા જવાબની રાહ જુએ છે:",
                 "bn": "নমস্কার {name}, আমি {worker}। এই {n}টি এন্ট্রি আপনার উত্তরের অপেক্ষায়:"},
    "rem_cta": {"hi": "एक ही पेज पर देखकर हाँ/ग़लत बताइए:", "en": "See them on one page and reply Yes/Wrong:",
                "te": "ఒకే పేజీలో చూసి అవును/తప్పు చెప్పండి:", "mr": "एकाच पानावर पाहून हो/चूक सांगा:",
                "gu": "એક જ પેજ પર જોઈને હા/ખોટું જણાવો:", "bn": "এক পাতায় দেখে হ্যাঁ/ভুল জানান:"},
}

# LedgerError codes that have a translated sentence
ERROR_KEYS = {
    "future_date": "future_date", "too_old": "too_old", "bad_phone": "bad_phone", "bad_date": "ask_date",
    "hours_required": "ask_hours", "bad_hours": "ask_hours", "wage_required": "ask_wage",
    "amount_required": "ask_amount", "contractor_required": "ask_contractor_work", "stt_off": "stt_off",
    "rate_limited": "rate_limited",
}


def norm_lang(lang) -> str:
    lang = (lang or "").strip().lower()[:5].split("-")[0]
    return lang if lang in LANGS else DEFAULT_LANG


def _pair(entry, lang):
    v = entry.get(lang, entry.get(DEFAULT_LANG))
    return v if isinstance(v, tuple) else (v, v)


def _pick(v, i):
    return v[i] if isinstance(v, tuple) else v


def say(key: str, lang: str = DEFAULT_LANG, **kw) -> dict:
    """{'say': text for the screen, 'speak': text for the voice}"""
    lang = norm_lang(lang)
    disp, spk = _pair(M[key], lang)
    return {"say": disp.format(**{k: _pick(v, 0) for k, v in kw.items()}),
            "speak": spk.format(**{k: _pick(v, 1) for k, v in kw.items()})}


def text(key: str, lang: str = DEFAULT_LANG, **kw) -> str:
    """Only the written form (used for WhatsApp and error messages)."""
    return say(key, lang, **kw)["say"]


def join(*parts: dict) -> dict:
    return {"say": " ".join(p["say"] for p in parts if p and p["say"]),
            "speak": " ".join(p["speak"] for p in parts if p and p["speak"])}


def rupees(n) -> str:
    return indian_group(int(round(n)))


def money(paise: int) -> str:
    """Rupees with paise only when there are any: 51350 -> "513.50", 60000 -> "600"."""
    p = int(round(paise))
    r, ps = divmod(abs(p), 100)
    out = indian_group(r) + (f".{ps:02d}" if ps else "")
    return ("-" if p < 0 else "") + out


def hours_text(h) -> str:
    return str(int(h)) if float(h).is_integer() else f"{h:g}"


def name_with_honorific(name: str, lang: str = DEFAULT_LANG) -> tuple[str, str]:
    """('Sharma ji', 'Sharma जी') for Hindi, ('Sharma గారు', ...) for Telugu, ('Sharma', ...) for English."""
    d, s = HONORIFIC[norm_lang(lang)]
    return (f"{name} {d}".strip(), f"{name} {s}".strip())


def date_words(iso: str, today: date, lang: str = DEFAULT_LANG) -> tuple[str, str]:
    d = date.fromisoformat(iso)
    if d == today:
        p = _pair(M["today"], norm_lang(lang))
    elif d == today - timedelta(days=1):
        p = _pair(M["yesterday"], norm_lang(lang))
    elif d == today - timedelta(days=2):
        p = _pair(M["day_before"], norm_lang(lang))
    else:
        s = short_date(d)
        p = (s, s)
    return p


def work_words(hours, day_part, lang: str = DEFAULT_LANG) -> tuple[str, str]:
    lang = norm_lang(lang)
    if hours:
        d, s = _pair(M["hours"], lang)
        h = hours_text(hours)
        return d.format(h=h), s.format(h=h)
    return _pair(M["half_day" if day_part == "half" else "full_day"], lang)


def readback_work(d: dict, today: date, is_new: bool, lang: str = DEFAULT_LANG) -> dict:
    adv = d.get("advance") or 0
    out = say("readback_work", lang,
              name=name_with_honorific(d["contractor"], lang),
              site=_as_pair(say("site", lang, site=d["site"])) if d.get("site") else "",
              day=date_words(d["date"], today, lang),
              work=work_words(d.get("hours"), d.get("day_part"), lang),
              wage=rupees(d["wage"]),
              adv=_as_pair(say("adv_yes", lang, amount=rupees(adv))) if adv else _pair(M["adv_no"], norm_lang(lang)))
    return join(say("new_name", lang), out) if is_new else out


def readback_payment(d: dict, today: date, is_new: bool, lang: str = DEFAULT_LANG) -> dict:
    out = say("readback_payment", lang, name=name_with_honorific(d["contractor"], lang),
              day=date_words(d["date"], today, lang), amount=rupees(d["amount"]))
    return join(say("new_name", lang), out) if is_new else out


def _as_pair(s: dict) -> tuple[str, str]:
    return s["say"], s["speak"]


def sentence_end(lang: str) -> tuple[str, str]:
    lang = norm_lang(lang)
    if lang == "hi":
        return ".", "।"
    if lang == "bn":
        return "।", "।"
    return ".", "."
