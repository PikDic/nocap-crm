"""Build the training set: public Hinglish datasets (remapped) + generated small-business chat.

The hand-written evaluation set (data/eval_handwritten.tsv) is never read for training; any
training row whose normalised text equals an evaluation row is dropped.
"""

import argparse, json, random, re, sys
from pathlib import Path
import pandas as pd

HERE = Path(__file__).parent
LABELS = ["enquiry", "price", "order", "payment", "status", "problem", "later", "not_interested", "chat"]

ITEMS = """kurti|saree|suit|lehenga|blouse|dupatta|sherwani|jeans|t-shirt|school uniform|sandals|sports shoes|handbag|wallet
|birthday cake|cupcakes|brownie box|cookies|gulab jamun|mithai box|namkeen|paneer|dahi|atta 10kg|basmati rice|pickle jar|masala combo|tiffin|thali|biryani|veg momos
|sofa cover|curtains|mattress|dining table|study table|wardrobe|office chair|LED bulb|ceiling fan|geyser|inverter|mixer grinder|water filter|mobile cover|charger|laptop battery|earphones|printer ink
|gift hamper|photo frame|rakhi set|candles|silver ring|necklace|earrings|bangles|face cream|hair oil|soap set|plants|flower bouquet|notebooks|toys|cycle|helmet|tiles|cement|paint|plywood
|साड़ी|कुर्ता|केक|मिठाई|पंखा|जूते|चूड़ियाँ|सोफा|घड़ी|बैग""".replace("\n", "").split("|")
SERVICES = """AC service|AC repair|plumbing|electrician work|deep cleaning|pest control|house painting|carpenter work|haircut|facial|mehendi|makeup|hair spa|tuition|spoken English class|guitar class|yoga class|gym membership|dance class
|website design|logo design|GST filing|ITR filing|photography|pre-wedding shoot|catering|tent decoration|balloon decoration|car wash|bike service|laptop repair|phone screen repair|tailoring|alteration|driving class|dog grooming|physiotherapy|packers and movers
|एसी सर्विस|सफाई|ट्यूशन|मेहंदी|पेंटिंग""".replace("\n", "").split("|")
AREAS = "Andheri Koramangala Indiranagar Dwarka Noida Pune Thane Jaipur Lucknow Salt-Lake Whitefield Hadapsar Rohini Surat Indore Nagpur Kochi Mohali".split()
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday kal parso tomorrow today aaj weekend tonight".split()
TIMES = ["10 baje", "4 pm", "5:30", "shaam ko", "subah", "evening", "11am", "dopahar me", "after 6", "morning"]
COLORS = "red blue black white green pink maroon yellow golden grey navy beige laal neela kaala safed".split()
SIZES = "S M L XL XXL 32 34 38 40 6 8 10 small large medium".split()
APPS = "gpay phonepe paytm upi bhim neft imps bank cash google-pay card".split()
FEST = "Holi Diwali Eid Rakhi Navratri Christmas Onam Pongal shaadi exams vacation".split()
WHO = "husband wife mummy papa partner boss bhai family sister team".split()

T = {
    "enquiry": """{i} available hai?|{i} milega kya|do you have {i}|Do you sell {i}?|{i} me {c} colour hai kya|is {i} available in {c}|{i} ka size {z} hai kya|got {i} in size {z}?|{i} dikhao na|{i} ki photo bhejiye|send me pics of {i}|please share {i} details|{i} ke baare me batao
|aap {s} karte ho?|do you do {s}|need info about {s}|{s} ke liye kaise contact kare|{s} karwana tha, details bata do|I am looking for {s} in {a}|{a} me {s} karte ho kya|do you provide {s} at home|{s} ke liye {d} ko time milega?|are you free on {d} for {s}|{s} me kya kya include hota hai|what all is covered in {s}|{s} me kitna time lagta hai|how long does {s} take
|{a} me delivery hai kya|do you deliver to {a}|home delivery karte ho|shop kahan hai aapki|where is your shop located|location bhejo|send your address please|aapki dukaan kab tak khuli hai|what are your timings|{d} ko open ho?|are you open on {d}|catalogue bhejo|share your menu|menu card bhej dijiye|new collection aaya kya|website hai aapki?|any other colour options|dusra design dikhao|or koi design hai|kaunsa better rahega|which brand is this|kaunsi company ka hai|original hai ya copy|quality kaisi hai|is it good quality|fabric kaunsa hai|warranty milti hai kya|guarantee hai isme|minimum order kitna hai|bulk order lete ho kya|customise kar dete ho|can you customise {i}|is this still there|abhi stock hai|cash on delivery hoga kya|can I pay on delivery|batch kab start hoga|{s} ki demo class hai kya|trial mil sakta hai|instagram pe dekha tha aapka {i}|got your number from a friend, need {i}|ye {i} washable hai|veg hai ya non veg
|क्या {i} मिलेगा|{i} उपलब्ध है क्या|{i} की फोटो भेजिए|क्या आप {s} करते हैं|{a} में डिलीवरी होती है क्या|दुकान कितने बजे खुलती है|आपका पता क्या है|{i} में और रंग हैं|{s} के बारे में बताइए|क्या यह शुद्ध है|नया माल आया क्या""",
    "price": """{i} kitne ka hai|{i} price?|price of {i}|how much is the {i}|{i} ka rate batao|{i} ka daam kya hai|cost of {s}?|{s} ka kitna lete ho|{s} charges please|what do you charge for {s}|{s} ke kitne paise lagenge|rate?|rates please|price batana|cost??|kitna hua|kitne ka padega|how much total|total amount batao|{n} {i} ka kitna|what is the price for {n} {i}|{n} pieces lene pe kya rate|bulk discount on {n} {i}?|discount do na|koi discount hai|any discount|can you give some discount|thoda aur kam karo|kuch to kam karo bhaiya|best price bolo|final price kya loge|fix rate hai kya|{r} me doge?|{r} done karo na|I can pay {r} max|{r} se zyada nahi dunga|{r} zyada hai|too costly|expensive hai yaar|itna mehenga kyu|rate zyada bata rahe ho|online pe {r} ka hai|others are charging {r}|market me sasta mil raha hai|send quotation for {s}|quote bhejo {n} {i} ka|please share estimate|quotation chahiye GST ke saath|is GST extra|delivery charges kitne hai|shipping free hai kya|making charge kitna|advance kitna lagega|how much advance|EMI option hai|fees kitni hai {s} ki|{s} fee structure please|package kya hai {s} ka|starting price kya hai|price list bhejo|rate card send karo|offer chal raha hai kya|{f} offer hai koi|coupon hai koi|combo price kya hai|do ka kya lagaoge
|{i} कितने का है|{i} का दाम बताइए|{s} का कितना लगेगा|रेट बताओ|कितने पैसे लगेंगे|थोड़ा कम कीजिए|बहुत महंगा है|डिस्काउंट मिलेगा क्या|कीमत क्या है|{n} पीस का क्या रेट है|डिलीवरी चार्ज कितना है|फीस कितनी है""",
    "order": """I want to order {i}|I want {n} {i}|{n} {i} chahiye|{n} {i} bhej do|{n} {i} pack kar dena|please send {n} {i}|{i} ka order likh lo|ok I will take {i}|{c} wala de do|{c} one please, confirm|size {z} pack karo|{i} book kar do|book {s} for {d}|{s} {d} {t} ka book karo|{d} {t} confirm hai|please confirm {d} {t}|{d} ko bhej dena {i}|{d} {t} aa jao {s} ke liye|send your guy on {d}|{s} start kar do|please go ahead with {s}|ok final|deal done|done, order kar do|confirm hai mera|haan bhej do|haan bana do|ok bana dijiye|theek hai kar do|ok proceed|yes go ahead|yes please book|le lungi, rakh dena|I'll take it|I will buy it|we want to confirm the order|mujhe lena hai ye|ye wala final|yahi chahiye pack karo|same as last order please|pichla wala repeat kar do|repeat my order|add {n} {i} also|ek {i} aur add kar do|account number bhejo|send payment link|payment link bhej do, le raha hu|QR bhejo|kis number pe gpay karu|where should I pay|upi number do|COD me bhej do|address likh lo: {a}|my address is house {n}, {a}|deliver to {a} please|is address pe bhej dena, sector {n} {a}|name {n2}, {a}, pin 4110{n}|slot book kar do {d} {t}|admission karwana hai, form bhejo|register me for {s}|{s} join karna hai {d} se|{i} reserve kar do mere liye|keep one {i} for me|{d} ko lene aaunga, ready rakhna|I'll pick it up {d}
|{n} {i} भेज दीजिए|मुझे {i} चाहिए, पैक कर दो|{i} ऑर्डर करना है|{d} के लिए बुक कर दीजिए|ठीक है फाइनल कर दो|हाँ भेज दो|यही वाला दे दीजिए|पक्का है, बना दो|{s} बुक करनी है|पता लिख लीजिए, {a}""",
    "payment": """payment kar diya|payment ho gaya|payment done bhaiya|done payment of {r}|paid {r}|{r} paid|{r} bhej diya|{r} transfer kar diye|{r} {p} kar diya|{p} kar diya hai|{p} done|{p} se bhej diya|sent {r} via {p}|I have paid {r}|I've transferred {r} to your account|money sent|amount sent please check|paise mil gaye kya, maine bheje the|paisa aa gaya kya aapke paas|please confirm payment received|received my payment?|payment check kar lo|advance de diya|advance {r} paid|advance bhej diya {p} pe|baki {r} bhi bhej diya|remaining amount paid|balance clear kar diya|full payment done|half payment done, rest on delivery|half amount bhej diya|{s} ki fees pay kar di|fees bhar di hai|this month's fees paid|bill pay kar diya|invoice paid|transaction id {u}|UTR no {u}|ref {u}|txn {u} dekh lo|payment screenshot|ye raha payment ka screenshot|sending payment proof|payment successful aa raha hai|cash de diya aapke ladke ko|{p} transfer complete|bank transfer ho gaya|paise daal diye|account me daal diye {r}|{r} credited hoga check karo|{r} rupees bhej diye dekho|mere bhai ne payment kar di|cheque de diya
|पेमेंट कर दिया|{r} भेज दिए हैं|पैसे भेज दिए|पेमेंट हो गया देख लीजिए|{p} कर दिया|एडवांस दे दिया है|बाकी पैसे भी भेज दिए|पैसे मिल गए क्या""",
    "status": """order kab aayega|mera {i} kab aayega|when will I get my {i}|where is my {i}|{i} ready hai?|{i} ready ho gaya kya|is my {i} ready|{i} ban gaya kya|{i} bhej diya kya|did you ship the {i}|has my {i} been shipped|dispatch hua kya|dispatch kab hoga|tracking id bhejo|tracking link share karo|parcel kahan tak pahucha|courier wala kab aayega|delivery boy kahan hai|delivery kab hogi meri|kitne baje tak aa jayega order|{d} tak mil jayega na mera order|will it reach by {d}|order status please|status update do|koi update?|any update|what's the status of {s}|{s} wala kab aayega|{s} team kab tak aayegi|when is your person coming|aap log kab aa rahe ho|kitna time aur|aur kitna time lagega ready hone me|how much more time|nikal gaye kya aap|reached where?|kaam kab khatam hoga|kaam kaha tak pahucha|work kitna baki hai|{s} ka kaam complete hua?|report ready hai?|repair ho gaya kya|kab lene aau|can I collect it today|pickup ke liye aa jau?|abhi tak dispatch nahi hua kya|order confirm hua tha, kab milega|{d} bola tha, aaya nahi abhi tak, kab aayega|expected delivery date kya hai|delivery date batao|order packed?|mera order lag gaya na
|मेरा ऑर्डर कब आएगा|{i} तैयार है क्या|मेरा {i} कब मिलेगा|पार्सल कहाँ पहुँचा|कब तक पहुँचेगा|काम हो गया क्या|कितना समय और लगेगा|आप कब आ रहे हैं|डिलीवरी आज होगी क्या""",
    "problem": """{i} kharab nikla|{i} damaged mila|{i} is defective|the {i} is damaged|{i} toot gaya ek din me|{i} not working|{i} chal nahi raha|wrong {i} received|galat {i} aaya hai|maine {c} manga tha, dusra colour aaya|I asked for {c} but got {c2}|size {z} bola tha galat size aaya|size chhota hai, exchange karna hai|{i} return karna hai|I want to return the {i}|exchange kar do {i}|please replace the {i}|refund chahiye|refund kab doge|please refund my {r}|mera paisa wapas karo|{i} ka refund nahi aaya|quality bahut ghatiya hai|very bad quality|worst service|bekar service hai aapki|not happy with {s}|{s} theek se nahi kiya|{s} ke baad bhi problem same hai|problem is still there after {s}|phir se kharab ho gaya|again same issue|aapka aadmi aaya hi nahi|nobody came for {s}|no one is answering my calls|phone kyu nahi uthate|koi reply nahi karta|you people never reply|bahut late kar diya aapne|too late, very unprofessional|delivery boy ne badtameezi ki|staff was rude|order cancel karna hai|cancel my order|please cancel {i}|booking cancel kar do|{i} missing hai order me|half items missing|{n} ki jagah kam piece aaye|zyada paise le liye aapne|you charged me extra|extra {r} kyu liye|payment do baar kat gaya|paise kat gaye order nahi hua|payment failed but money deducted|bill galat hai|smell aa rahi hai {i} se|{i} expired tha|khana kharab tha|colour nikal gaya wash me|{i} ki silai udhad gayi|fitting sahi nahi hai|fake product diya hai|complaint karni hai|I will post a bad review|dhokha kiya aapne|leak ho raha hai abhi bhi|photo me alag tha, real me alag
|{i} खराब निकला|गलत {i} भेज दिया|{i} वापस करना है|पैसे वापस चाहिए|बहुत खराब सर्विस है|{i} काम नहीं कर रहा|फिर से खराब हो गया|शिकायत करनी है|ऑर्डर कैंसिल कर दो|फोन क्यों नहीं उठाते""",
    "later": """baad me batata hu|baad me bataungi|I will tell you later|will get back to you|let me check and tell you|{w} se puch ke batati hu|{w} se baat karke batata hu|need to ask my {w}|will discuss with {w} and confirm|soch ke bataunga|sochna padega|thinking about it|give me some time|thoda time chahiye|{d} ko batata hu|will confirm {d}|{d} tak bata dunga|I'll let you know {d}|{d} call karna|call me on {d}|{d} ko message karna|ping me {d}|{f} ke baad lenge|{f} ke baad karwayenge|after {f} we will see|next week batate hai|next month|agle mahine lunga|agle hafte dekhte hai|maybe next month|{n} din baad bataunga|abhi nahi baad me|not now|not immediately, maybe later|abhi paise nahi hai, baad me|salary aane do phir lungi|salary ke baad|payday ke baad order karungi|abhi bahar hu, aake batata hu|out of station hu|busy right now, talk later|office me hu, baad me baat karta hu|driving, will text you later|I'll think and revert|will revert soon|decide karke batate hai|abhi decide nahi kiya|still deciding|dekh ke bataungi|dekhte hai|abhi just dekh rahi thi, baad me order karungi|checking with others also, will tell|dusri jagah bhi pata kar raha hu, batata hu|remind me {d}|yaad dila dena {d}|{t} baat karte hai|follow up {d}|hold karo abhi
|बाद में बताती हूँ|{d} को बताऊँगा|सोच कर बताता हूँ|घर पर पूछ कर बताऊँगी|अगले महीने देखेंगे|अभी नहीं, बाद में|{f} के बाद लेंगे|थोड़ा समय दीजिए|अगले हफ्ते फोन करना""",
    "not_interested": """nahi chahiye bhaiya|mujhe nahi chahiye {i}|{i} nahi lena|don't want {i}|I don't need {s} anymore|{s} ki zarurat nahi hai ab|no need now|not needed|zarurat nahi hai|abhi interest nahi hai|no longer interested|I am not interested in this|nahi thank you|no thank you|le liya kahin aur se|{i} le liya dusri dukaan se|already purchased {i}|bought it from amazon|online mangwa liya|{s} kisi aur se karwa liya|got {s} done already|found another person for {s}|went with someone else|hired someone else|hum ne dusra vendor final kar liya|mann nahi hai ab|irada badal gaya|changed my mind, won't be buying|plan change ho gaya, nahi chahiye|program cancel ho gaya hamara, nahi chahiye|function hi cancel ho gaya|nahi lena bhai itne me|itne me nahi chahiye, rehne do|budget nahi ban raha, chhod do|out of budget, leave it|too expensive, not taking|leave it|chhodo rehne do|jaane do|rehne dijiye|pasand nahi aaya, nahi lena|{w} ko pasand nahi aaya, nahi lenge|didn't like it, no thanks|message mat karo|don't text me|please stop messaging|stop|remove my number|mera number hata do|block kar dunga|kyu message kar rahe ho baar baar|spam mat karo|wrong number|wrong person, I didn't enquire|maine enquiry nahi ki thi|kaun ho aap, mujhe kuch nahi chahiye|ab nahi chahiye {i}|will not take it
|नहीं चाहिए|{i} नहीं लेना|मैंने दूसरी जगह से ले लिया|रहने दीजिए|मैसेज मत करो|अब ज़रूरत नहीं|इच्छा नहीं है|गलत नंबर""",
    "chat": """hi|hello|hii|hey|hello ji|hi sir|hello mam|namaste|namaste ji|good morning|good evening|good night|gm|ram ram|jai shree krishna|salaam|kaise ho aap|how are you|sab badhiya?|ok|okay|okk|k|okay ji|ok sir|ok thanks|thanks|thank you|thank you ji|thanks a lot bhaiya|dhanyawad|theek hai|thik h|haan ji|ji|ji haan|yes|no problem|koi baat nahi|great|nice|super|awesome|wah|bahut badhiya|👍|🙏|😊|❤️|😂|hmm|hmm ok|accha|achha ji|haha|lol|happy {f}|happy {f} ji|{f} ki shubhkamnaye|happy new year|same to you|aapko bhi|loved the {i}|{i} was very good, thank you|{i} bahut accha tha|{i} sabko pasand aaya|{s} was great, thanks|great work on {s}|mil gaya, thank you|received, thanks|order mil gaya bahut accha hai|call karo|call me please|phone karna|can we talk|free ho? call karu|on the way|aa raha hu|pahuch gaya|main bahar khada hu|I am outside|gate pe hu|2 min|wait|ruko|ek minute|kya chal raha hai|khana kha liya|weather accha hai aaj|match dekha?|kaun|who is this|photo mast hai|beautiful|will recommend you to friends|aapka kaam accha hai
|नमस्ते|धन्यवाद|ठीक है जी|हाँ|अच्छा|शुभ प्रभात|{f} की शुभकामनाएँ|बहुत अच्छा था {i}|कैसे हैं आप|पहुँच गया|फोन करना""",
}

# Second round, written after reading mistakes on the dev half only. Test-half mistakes were not used.
MORE = {
    "problem": """khana accha nahi tha|namak zyada tha sabzi me|roti kacchi thi|food was stale|it was cold when it came|pizza thanda aaya|taste bilkul accha nahi tha|size bada hai bahut|bahut tight hai|loose aa raha hai, theek kar do|shoulder se tight hai|length kam hai|it doesn't fit me|too small for me|ek cheez kam nikli|2 piece kam mile|{n} mangwaye the, kam aaye|parcel me ek item nahi tha|looks different from the picture|photo jaisa nahi hai|alag dikh raha hai photo se|shade match nahi kar raha|the {i} you sent has a stain|{i} pe daag hai|{i} me crack hai|button toota hua hai|screen pe scratch hai|repair ke baad bhi chal nahi raha|motor garam ho raha hai|paani tapak raha hai|light baar baar ja rahi hai|remote kaam nahi karta|packing khuli hui thi|seal tooti hui thi|bill me zyada laga diya|wrong amount in bill|aapne galat address pe bhej diya|haircut bigaad diya|color uneven hai|painting me patches dikh rahe hai|work is not proper, please redo|finishing theek nahi hai|dobara aana padega aapko|teacher regular nahi aate|bacche ko samajh nahi aa raha class me|you did not come on time|{d} ko aana tha, koi nahi aaya|इतना छोटा है, पहन नहीं सकते|स्वाद अच्छा नहीं था|रंग उतर गया|एक पीस कम है""",
    "later": """bachche ki chhutti ke baad join karenge|results ke baad admission lenge|{f} ke baad start karenge|{f} ke baad order karenge|from next month I will join|agle mahine se start karenge|ghar shift hone ke baad karwayenge|jab zarurat hogi tab bataungi|zarurat padi to call karungi|will contact you when needed|need some time to decide|abhi final nahi hai|date fix nahi hui abhi, batati hu|venue final hone do phir batate hai|ek baar dekh ke batata hu|pehle ghar walo ko dikha du|showing it to my family, will tell you|{d} ko shop pe aake dekhungi|abhi hold pe rakho|let's talk after {f}|paise aate hi order karungi""",
    "payment": """aadha bhej diya baki {d} ko dunga|{r} abhi bheja hai, baaki delivery pe|first instalment paid|kist jama kar di|sent it by {p}, confirm once received|did the transfer, let me know when it reflects|{p} kiya hai, aaya kya|deposit kar diya bank me|rent transferred|maine {r} dal diye hai, baki baad me|token amount bhej diya|booking amount paid {r}""",
    "order": """{n} more please|{n} aur chahiye same wala|need {n} more of the {i}|same item phir se bhejo {n}|you can come and start the work|aap aa sakte ho {d}, kaam shuru karo|ok come {d}|kal se aa jao kaam pe|we are ready, please begin|{n} box bhejna office pe|usual order bhej dena|mahine ka ration bhej do|ek tiffin {d} se chalu kar do|cake pe naam likhna {n2}|likh lo {n} {i}|yes that one is fine, send|perfect, send it""",
    "price": """tax alag se hai kya|GST laga ke kitna|inclusive of tax?|kharcha kitna aayega|poore kaam ka kharcha batao|{s} ka estimate de do|rough estimate chahiye|kitna budget lagega {s} me|material ke saath kitna, bina material kitna|labour charge kya hai|per square feet rate|per plate kitna|per hour charges|per kg kya bhav hai|bhav kya chal raha hai|hisaab bata do""",
    "enquiry": """banne me kitne din lagte hai|kitne din pehle order dena padta hai|how many days do you need to make {i}|{i} kitne din me ban jata hai|kya kya milta hai aapke yahan|what do you have for kids|gents ke liye kuch hai|parking hai kya wahan|kya online class bhi hoti hai|experience kitna hai aapko|pehle kaam ke photos dikhao|reviews hai aapke?|sample dekh sakte hai kya|ladies staff hai kya|{s} ke liye kya document chahiye|spare part milta hai kya iska""",
    "status": """aapka aadmi nikla kya|kitne baje pahuchoge|aaj hi milega na|abhi tak kaam shuru hua kya|dry clean ho gaya kya|photos ready ho gaye?|album kab milega|invoice kab bhejoge|bill bhej do mere last order ka|report kab tak aayegi|certificate aa gaya kya|part aa gaya kya jo mangwaya tha""",
    "not_interested": """hume mil gaya koi aur|got it locally|kaam ho gaya hamara already|kisi rishtedar se le liya|ab koi zarurat nahi, thank you|we are not going ahead|drop kar diya plan|hum nahi kar rahe ab|please remove me from your list|promotional message mat bhejo""",
    "chat": """movie dekhi kya|aaj bahut garmi hai|baarish ho rahi hai yahan|kaisa chal raha hai kaam|ghar me sab theek?|bacche kaise hai|match kaun jeeta|chai peene aao kabhi|traffic me fasa hu|aap to busy rehte ho|good to know|perfect thanks|noted|sure|no worries|done ji|haan dekha maine|hello?|suno|bolo|ok 👍""",
}
for _k, _v in MORE.items():
    T[_k] += "|" + _v
PRE = [
    "",
    "",
    "",
    "",
    "",
    "",
    "hi ",
    "hello, ",
    "bhaiya ",
    "sir ",
    "mam ",
    "didi ",
    "bhai ",
    "namaste, ",
    "hey ",
    "actually ",
    "good morning, ",
    "ji ",
    "suno ",
    "madam ji ",
]
POST = [
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    " please",
    " plz",
    " bhaiya",
    " ji",
    "??",
    "!",
    " 🙏",
    ".",
    " sir",
    " na",
    " yaar",
    " asap",
    " 😊",
]
SP = [
    ("kya", "kia"),
    ("hai", "h"),
    ("hai", "hain"),
    ("nahi", "nhi"),
    ("nahi", "nai"),
    ("please", "pls"),
    ("please", "plz"),
    ("you", "u"),
    ("your", "ur"),
    ("are", "r"),
    ("me", "mein"),
    ("me", "mai"),
    ("bhej", "bej"),
    ("kar", "kr"),
    ("karo", "kro"),
    ("raha", "rha"),
    ("chahiye", "chaiye"),
    ("chahiye", "chahie"),
    ("kitna", "ktna"),
    ("kitne", "kitney"),
    ("aap", "ap"),
    ("mujhe", "mjhe"),
    ("hu", "hoon"),
    ("hu", "hun"),
    ("diya", "dia"),
    ("batao", "btao"),
    ("accha", "acha"),
    ("theek", "thik"),
    ("thanks", "thnx"),
    ("tomorrow", "tmrw"),
    ("payment", "pymt"),
    ("ho", "hoe"),
    ("ka", "k"),
    ("baad", "bad"),
    ("message", "msg"),
    ("abhi", "abi"),
]


def fill(t, R):
    n = R.choice([1, 2, 3, 4, 5, 6, 8, 10, 12, 20, 25, 50, 100, "ek", "do", "teen"])
    r = R.choice([150, 250, 300, 450, 500, 700, 800, 999, 1000, 1500, 1800, 2200, 3000, 4500, 6000, 8500, 12000, 25000])
    r = R.choice([str(r), f"₹{r}", f"Rs {r}", f"{r}/-", f"{r:,}", f"{r} rs", f"{r / 1000:g}k" if r >= 1000 else str(r)])
    c, c2 = R.sample(COLORS, 2)
    for k, v in dict(
        i=R.choice(ITEMS),
        s=R.choice(SERVICES),
        a=R.choice(AREAS),
        d=R.choice(DAYS),
        t=R.choice(TIMES),
        c=c,
        c2=c2,
        z=R.choice(SIZES),
        p=R.choice(APPS),
        f=R.choice(FEST),
        w=R.choice(WHO),
        n=str(n),
        n2=R.choice(["Neha", "Imran", "Suresh", "Anita", "Joseph"]),
        r=r,
        u=str(R.randrange(10**11, 10**12)),
    ).items():
        t = t.replace("{" + k + "}", v)
    return t


def noise(t, R):
    w = t.split(" ")
    for a, b in R.sample(SP, 14):
        if R.random() < 0.45:
            w = [b if x == a else x for x in w]
    t = " ".join(w)
    if R.random() < 0.12 and len(t) > 8:  # a dropped or doubled letter
        k = R.randrange(1, len(t) - 1)
        t = t[:k] + (t[k + 1 :] if R.random() < 0.5 else t[k] + t[k:])
    x = R.random()
    return t.lower() if x < 0.45 else t.upper() if x < 0.48 else t[:1].upper() + t[1:] if x < 0.7 else t


def norm(t):
    return re.sub(r"[\W_]+", " ", t.lower()).strip()


def generated(per_label, R):
    rows = []
    for lab, block in T.items():
        temps = [x for x in block.replace("\n", "").split("|") if x]
        for k in range(per_label):
            t = fill(temps[k % len(temps)], R)
            if lab != "chat" or R.random() < 0.3:
                t = R.choice(PRE) + t + R.choice(POST)
            rows.append((lab, noise(t, R), "generated"))
        # greeting glued to a real ask, and two-part messages with the same meaning
        for _ in range(per_label // 6):
            a, b = R.sample(temps, 2)
            rows.append((lab, noise(fill(a, R) + R.choice([". ", ", ", " "]) + fill(b, R), R), "generated"))
    return rows


def wider(per_block, R):
    """The second set of templates (data/wider.txt), after real messages showed what the first set missed."""
    rows = []
    for line in (HERE / "data/wider.txt").read_text().splitlines():
        lab, _, block = line.partition(": ")
        if not block or line.startswith("#"):
            continue
        temps = block.split("|")
        for k in range(per_block):
            t = fill(temps[k % len(temps)], R)
            if R.random() < 0.25 and lab not in ("chat", "unclear"):
                t = R.choice(PRE) + t + R.choice(POST)
            rows.append((lab, noise(t, R), "wider"))
    return rows


def hint3(R):
    """Real first messages to two Indian shops, with copies in worse spelling, and what Haptik's staff wrote."""
    read = lambda f: [l.split("\t") for l in (HERE / "data/hint3" / f).read_text().splitlines()]
    rows = [(l, t, "real") for l, t in read("train.tsv")]
    rows += [(l, noise(t, R), "real") for l, t in read("train.tsv") for _ in range(5)]
    return rows + [(l, noise(t, R), "experts") for l, t in read("experts.tsv") for _ in range(2)]


RETAIL = dict(
    product_availability="enquiry",
    product_information="enquiry",
    discount_query="price",
    track_order="status",
    damaged_item="problem",
    wrong_item="problem",
    return_request="problem",
    exchange_product="problem",
    refund_status="problem",
    payment_issue="problem",
    cancel_order="problem",
    delivery_complaint="problem",
)
SUPPORT = {0: "problem", 1: "problem", 2: "status", 3: "problem", 4: "problem", 9: "chat"}


def public(root, R, cap=450):
    rows = []
    d = pd.read_parquet(root / "hinglish-retail-intent-dataset/train.parquet")
    rows += [(RETAIL[l], t, "retail") for t, l in zip(d.text, d.label) if l in RETAIL]
    d = pd.read_parquet(root / "hinglish-support-intents-india/train.parquet")
    rows += [(SUPPORT[l], t, "support") for t, l in zip(d.text, d.intent) if l in SUPPORT]
    out = []
    for lab in LABELS:
        x = [r for r in rows if r[0] == lab]
        R.shuffle(x)
        out += x[:cap]
    d = pd.read_parquet(root / "dhai/train.parquet")
    out += [("order", t, "dhai") for t in d.order.sample(250, random_state=7)]
    k = [json.loads(l)["prompt"] for l in (root / "kirana/train.jsonl").read_text().splitlines()]
    return out + [("order", t, "kirana") for t in R.sample(k, 120)]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--public", type=Path, required=True)
    ap.add_argument("--per-label", type=int, default=1300)
    ap.add_argument("--per-block", type=int, default=400)
    ap.add_argument("--corrections", type=Path, help="corrections.tsv exported from the app")
    a = ap.parse_args()
    R = random.Random(7)
    ev = {
        norm(l.split("\t")[1])
        for f in ("eval_handwritten.tsv", "eval_reviewer.tsv", "eval_safeguards.tsv")
        for l in (HERE / "data" / f).read_text().splitlines()
    }
    ev |= {
        norm(l.split("\t")[-1])
        for f in ("test.tsv", "dev.tsv", "fresh.tsv")
        for l in (HERE / "data/hint3" / f).read_text().splitlines()
    }
    rows = generated(a.per_label, R) + public(a.public, R) + wider(a.per_block, R) + hint3(R)
    # A reviewer's messages, for the next training run. The shipped model has not seen them.
    rows += [
        (*l.split("\t"), "reviewer")
        for l in (HERE / "data/tuning_reviewer.tsv").read_text().splitlines()
        if not l.startswith("not_payment")
    ] * 3
    if a.corrections:
        rows += [(*l.split("\t")[:2], "correction") for l in a.corrections.read_text().splitlines() if l] * 5
    seen, out, dropped = set(), [], 0
    for lab, t, src in rows:
        t = re.sub(r"\s+", " ", t).strip()
        k = (norm(t) or t) if src != "correction" else object()
        if k in ev:
            dropped += 1
            continue
        if k in seen:
            continue
        seen.add(k)
        out.append((lab, t, src))
    R.shuffle(out)
    pd.DataFrame(out, columns=["label", "text", "source"]).to_csv(HERE / "data/train.tsv", sep="\t", index=False)
    print(len(out), "rows; dropped as identical to evaluation:", dropped)
    print(pd.Series([r[0] for r in out]).value_counts().to_dict())
