# NoCapCRM

A customer list for three-person businesses that live on WhatsApp. It answers one question every morning: **who do I message today?**

Connect the shop's WhatsApp Business number once and chats arrive by themselves, including replies typed on the phone. Nobody pastes anything.

There is no pipeline to set up. NoCapCRM reads what customers write in Hinglish, Hindi or English, works out what they want, and keeps the list by itself. Every automatic change is logged and has an Undo.

## Try it

```
pip install -r requirements.txt
DB_PATH=demo.db python -m app.demo
DB_PATH=demo.db uvicorn app.server:app
```

Open http://127.0.0.1:8000 and sign in with 9000000001 and PIN 111111. The people in the demo are invented, and their numbers can't be messaged. A new, empty shop also offers this sample from its first screen.

For real use, run `docker compose up` behind an HTTPS address. The first start prints a setup code in the log (or set `SETUP_CODE` in `.env`).

## What is in it

- **Today.** Everyone who needs you, grouped by what you must do: check your account, fix a problem, reply, follow up. One tap opens a ready reply.
- **Khata.** What each customer took and paid, part payments, advances and credit (udhaar). It shows who owes you and since when, with a polite reminder ready to send. A payment settles the oldest bill first. When the app can't tell what money was for, it asks: the full bill, part of it, or an advance.
- **People.** Search, or see only who owes you or who went quiet after you answered.
- **Shop.** Saved replies that fill in the name, amount and UPI ID; offers sent one person at a time; your team; privacy.

Money owed for over a week, regulars whose usual buying day has passed, and people who went quiet also appear in Today, at most three a day.

Offers open each chat from your own phone and you press send. A person gets at most one a week, a round has at most 30 people, and anyone who asked you to stop is left out. Nothing is ever sent in bulk by itself.

**Pencil and ink.** Whatever NoCapCRM guessed is in pencil. Tap it to confirm or fix it, and it turns to ink.

## Ways to get chats in

**Connect the number the shop already uses.** This is the way it is meant to work. See [Running it for many shops](#running-it-for-many-shops). It needs whoever runs the service to be approved by Meta first. Until then, or for a shop that doesn't want it:

1. **Paste or share one message.** The daily way. On Android, install the page to the home screen, then share a message or an exported chat straight to it.
2. **Import an exported chat** (`.txt` or `.zip`, Android or iPhone). Importing a longer export of the same chat adds only what is new and keeps your edits.
3. **Connect the WhatsApp Business Cloud API.** Messages arrive by themselves. Teammates can also text the business number: `due`, `find riya`, `note riya: wants blue`, `remind riya friday 4pm`, `paid riya 1500`.

NoCapCRM doesn't use unofficial WhatsApp libraries. They can get a business number banned.

### Connecting the Cloud API

In a Meta app with WhatsApp added, set the webhook to `https://your-address/webhook`, subscribe to `messages`, and fill `.env`: `WA_TOKEN`, `WA_PHONE_ID`, `WA_APP_SECRET`, `WA_VERIFY_TOKEN`.

- **Cost.** Since 1 October 2026 each number gets 1,000 free service messages a month; in India each one after that is ₹0.115 before tax. "Send on WhatsApp" sends from your own phone and is always free.
- **24 hours.** A direct reply is only allowed within 24 hours of the customer's last message.
- This way takes the number off the WhatsApp Business app. To keep the app, use the service below.
- Customers with a WhatsApp username may arrive without a phone number. They are stored by their business-scoped ID and joined to the phone record when WhatsApp shows both.

## Running it for many shops

`app.service` runs many shops on one server. Each shop presses **Connect WhatsApp**, finishes Meta's window, and keeps using WhatsApp Business on the phone with the same number.

**It can't go live until Meta approves you.** Whoever runs the service must be a Meta Tech Provider: a verified business, a Meta app with WhatsApp and Facebook Login for Business, and App Review granting advanced access to `whatsapp_business_messaging` and `whatsapp_business_management`. Meta also asks for a privacy policy and two screen recordings. Until then only numbers in your own business portfolio can connect. A single shop can't skip this by running the code itself. The connect page says so until you set `META_APPROVED=1`.

1. In the Meta app, create a Facebook Login for Business configuration of the WhatsApp Embedded Signup kind. Its ID is `META_CONFIG_ID`. Add your address to the allowed domains and turn on Login with the JavaScript SDK.
2. Set the webhook to `https://your-address/webhook` with your own `META_VERIFY_TOKEN`, and subscribe to `messages`, `account_update`, `history`, `smb_app_state_sync` and `smb_message_echoes`.
3. Fill the second half of `.env.example`. `python -m app.service` prints a new `TOKEN_KEY`.
4. `uvicorn app.service:app --factory --proxy-headers`, one process only, behind HTTPS. In Docker, use that as the command.

What happens after a shop connects:

- Names and up to 6 months of one-to-one chats arrive. Meta lets us ask once, within 24 hours; a restart or a bad connection in between is handled. If the owner declines, or the day is missed, the app says so and new messages still arrive.
- Old questions, and payments and complaints answered since, don't land on Today.
- A reply sent from the phone ticks the person off by itself. Replies from the WhatsApp app for Windows don't reach us; that is Meta's limit.
- "Not a customer" takes family and suppliers off every list. New messages from them are not kept. Old ones are hidden at once and deleted a day later, so a wrong tap can be undone. Your team's notes stay.
- If the token dies, or the phone isn't used for about 14 days, Today says so and offers to connect again.

How shops are kept apart: each has its own database file and its own copy of the app, so no query can reach another shop. The shared file holds only who may sign in where, which number belongs to whom, and webhooks waiting their turn. Tokens and waiting webhooks are encrypted with `TOKEN_KEY`. Facebook's script loads on the connect page only, where no customer is shown.

Keep a copy of `TOKEN_KEY` somewhere safe. With the wrong key the service refuses to start, and leaves the data alone. A webhook that fails 8 times, over about 5 hours, is kept encrypted and counted as `failed` in `/health`. Once the cause is fixed, `python -m app.service retry` (with the same `DATA_DIR`) puts it back in the queue. It is deleted after 7 days, like other message text, and the log says how many were.

## What it does with a message

| Customer says | NoCapCRM does |
|---|---|
| "theek hai pack kar do" | Moves them to Order |
| "payment kar diya 1450" | Notes that they say they paid ₹1,450 and asks you to check your account. Only a person can mark them Paid |
| "saree ki silai khul gayi" | Puts the problem near the top of Today |
| "diwali ke baad batati hu" | Sets a follow-up for the day after Diwali |
| "soch ke batata hu" | Asks you when to check back, because no date was given |
| "nahi chahiye" | Moves them to Not now, and shows it once so you can check |

Amounts and dates are read by rules, not AI. Festival dates cover 2027 and 2028 and are listed in `app/extract.py`.

## Privacy

- Imported chats are read and thrown away. What stays is the name, number, stage, amount, follow-up, and the last thing they asked.
- Text of live and pasted messages is wiped after 7 days, except the last thing each person asked (up to 140 characters), which the list needs. Notes, and messages whose label you corrected, stay. A switch on the Shop page keeps full chats instead.
- Khata entries stay until you delete the person.
- With a connected number, names from the phone book are held for one day so that past chats get the right name. People who never wrote are then forgotten.
- Closing a shop on the service deletes its database file and its token.
- Deleting a person removes everything about them from the database file. Copies you made yourself, such as a CSV or a server backup, are yours to clean.
- The model runs on your own server. Messages are not sent to any AI service.

## The model

A fine-tuned Hugging Face model reads each message as one of nine kinds. It runs on an ordinary CPU, with no GPU.

The labels of the real test messages come from one AI model, and no second person has checked them. Tested on what real people typed to the chatbots of two Indian shops ([HINT3](https://github.com/hellohaptik/HINT3), nearly all English as Indians write it):

| Messages it got right | Model now | Model before | TF-IDF, same training data |
|---|---|---|---|
| Real, never tuned on (192) | **89%** | 65% | 81% |
| Hindi and Hinglish among the first real set (36) | 81% | 50% | 89% |
| Hand-written Hinglish, English and Hindi (99) | 83% | 86% | 81% |

The first version had only been tested on hand-written messages, and real ones showed that it was too sure of itself. The new one learned from 290 other real messages. It acts by itself on 145 of the 192 and gets 9 of those wrong; before, it was 50 of 161. In the same set, 28 more messages were unclear even to a reader, and it still acted on 10 of them. Counting those as wrong too makes 19 wrong actions in 155. The rest wait for a person, marked as a guess. **Hinglish is still the weak spot:** 36 real messages are too few to say whether it beats the simpler method there. Every mistake is in [docs/model-report.md](docs/model-report.md). Messages are read one at a time, about 4 ms each, so the same message always gets the same answer.

Safeguards limit the harm of a mistake:

- A claim of payment never marks anyone Paid, and it only counts when the words say the payment is finished. On 30 fresh messages, 0 of 12 near-misses ("payment karne wala hu") were taken as paid, and all 8 real payments were noticed.
- Complaints get a second, keyword check. It still missed 4 of 10 hand-written ones, so read what customers write. A complaint the model confidently mistakes for something else drops off the list once you answer, even with just "ok".
- If a message couldn't be read and you only answered "ok", the person stays on the list.
- People read as "not interested" are shown once more for you to check.

If the model files are missing, keyword rules take over.

To retrain, download the four Hugging Face datasets below into one folder, then:

```
cd ml
python build_data.py --public DATA_FOLDER          # add --corrections corrections.tsv to learn from your own fixes
python train.py --base intfloat/multilingual-e5-small --out CHECKPOINT
python export.py CHECKPOINT ../model
python report.py
```

`/api/corrections.tsv` on your own server downloads the labels your team corrected.

| Data | Licence | Used for |
|---|---|---|
| Templates in `ml/build_data.py` and `ml/data/wider.txt` | this repo | most of the training set |
| Hari5115/hinglish-retail-intent-dataset | MIT | training |
| Sachin-099/hinglish-support-intents-india | CC BY 4.0 | training |
| not-abhii/dhai-hinglish-kirana-orders | Apache 2.0 | training |
| adityak2375/kirana-orders-code-mixed | MIT | training |
| HINT3, relabelled, in `ml/data/hint3/` | ODbL 1.0 | 927 messages for training, 110 for tuning, 580 for testing |
| `ml/data/eval_*.tsv` (199, 9 and 30 messages) | this repo | testing only |
| `ml/data/tuning_reviewer.tsv` (35 messages) | this repo | tuning, and the next training run |

The base model, `intfloat/multilingual-e5-small`, is MIT.

**Limits.** The real messages are first questions to two web shops, more than half of them about a product. They are not running WhatsApp chats, and only one mentions a payment. No public set of real Hinglish chats with small shops was found that may be used here, so consented chats from real shops are still what would help most.

## Not done

- No test against Meta's real servers. Connecting, history and echoes are tested against `tests/fake_whatsapp.py`, written from Meta's documentation as read on 29 December 2026. The first real number may show differences.
- The service is one process with SQLite files. It suits hundreds of small shops, not a large cluster; this has not been load-tested.
- Sharing from Android is tested at the server, not on a phone.
- No push notifications. The list is there when someone opens the app or texts `due`.

## The code

| Where | What |
|---|---|
| `app/crm.py` | storing messages, changing people, undo |
| `app/rules.py` | what a message means for a person |
| `app/today.py` | who is on the list and why, and the drafts |
| `app/khata.py`, `app/shop.py` | money, saved replies, offers |
| `app/extract.py` | amounts and dates |
| `app/service.py`, `app/numbers.py` | many shops, connecting numbers, webhooks |
| `app/history.py` | what past chats may change |
| `app/whatsapp.py`, `app/importer.py`, `app/commands.py` | the Cloud API, exported chats, texted commands |
| `web/js/` | one file per screen, no build step |

The look is a bahi-khata, the red cloth ledger Indian shops keep. The fonts, Yatra One and Mukta, are served from `web/fonts` under the SIL Open Font License; nothing is loaded from other sites.

## Tests

```
pip install -r requirements.txt -r requirements-dev.txt
playwright install chromium        # for the browser tests, which are skipped without it
python -m pytest
```

Set `CHROMIUM` to use a Chromium that is already installed. GitHub runs all of this on every push, and builds the Docker image.

## Licence

No licence has been chosen yet, so all rights are reserved. Work by others, and its licences, is listed in [THIRD_PARTY.md](THIRD_PARTY.md).
