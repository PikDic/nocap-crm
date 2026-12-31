# Model report

`intfloat/multilingual-e5-small`, fine-tuned, int8 ONNX: the exact file the app loads, with the safeguards in `app/rules.py`.

| Messages it got right | Always “enquiry” | Keyword rules | Model before | TF-IDF, same training data | Model now |
|---|---|---|---|---|---|
| **Real, never tuned on** (192) | 69% | 18% | 65% | 81% | 89% |
| Real, first set (308) | 66% | 16% | 68% | 87% | 90% |
| – of those, Hindi or Hinglish (36) | 75% | 14% | 50% | 89% | 81% |
| Hand-written (99) | 12% | 44% | 86% | 81% | 83% |

- **Real, never tuned on**: first messages from real people to the chatbots of two Indian shops (HINT3). Drawn and labelled after the training data was fixed. The safeguards were adjusted once after the first scoring, on other messages. Nearly all English as Indians write it. Two of them, “hi sir” and “return order”, also came up in the generated training data.
- **Real, first set**: same source. The author had read these before writing `data/wider.txt`, so part of the gain here, above all on the Hindi and Hinglish ones, may come from that.
- One AI model gave the real messages their labels, before it saw any classifier's answer. No second person has checked them.
- **Hand-written**: Hinglish, English and Hindi, by the author of the templates.
- Messages that nobody could place from the text alone are left out of the table. A second fair label also counts as right.
- More than half of these real messages are questions about a product, so “always enquiry” is the bar to beat. Only one says that a payment was made, and none says “later” or “not interested”. For those kinds there are only hand-written tests.

## Acting by itself

The app changes something only when the model is sure enough. On the real messages never tuned on:

- Model before (sure from 0.73): acted on 161 of 192 clear messages, 50 of them wrong. It also acted on 18 of 28 unclear ones. Counting those as wrong too, 68 of 179 actions were wrong.
- Model now (sure from 0.91): acted on 145 of 192 clear messages, 9 of them wrong. It also acted on 10 of 28 unclear ones. Counting those as wrong too, 19 of 155 actions were wrong.

## What it got wrong on the messages never tuned on

- “How sondo i refer to another per”: enquiry, read as price (0.95, acted on)
- “How do I place the order?”: order, read as status (0.63)
- “Give me in free please”: price, read as order (0.47)
- “When will the product be available”: enquiry, read as status (0.82)
- “Hi team,my order delivery was not succesful by the delivery partner can u please provide me with the delivery partner number ?”: problem, read as status (0.52)
- “Can we return”: enquiry, read as problem (0.91, acted on)
- “Order”: order, read as status (0.93, acted on)
- “I have spend 4095 previous and today 1349 but still you are showing that I have spend 4095 why?”: problem, read as price (0.52)
- “I'll tell everyone in my social site to not order on ur site”: problem, read as not_interested (0.69)
- “Ok I need delivery tomorrow”: status, read as order (0.96, acted on)
- “Went to purchase this product”: order, read as enquiry (0.73)
- “Exchange mattress”: problem, read as enquiry (0.95, acted on)
- “Photos”: enquiry, read as chat (0.60)
- “Ssup?”: chat, read as status (0.32)
- “What is Troycyl dose per tablet”: enquiry, read as price (0.96, acted on)
- “Is there any exchange”: enquiry, read as problem (0.91, acted on)
- “I want to place order for a product”: order, read as enquiry (0.62)
- “Is there anybody? I want to purchase this SOF ergo 4ftX6ft. Will you send to Nipani 591237 safely without damage?”: order, read as problem (0.91, acted on)
- “You delivered in kalyan sukha village bathinda”: enquiry, read as status (0.62)
- “Can you book this”: order, read as enquiry (0.93, acted on)
- “It's about quality of the product .I ordered musclebuild prime 80% protein .It doesn't mixes well even with a blender . Feels light than 70% musclebuild performance which I ordered last time. Kindly elaborate nd take necessary action.”: problem, read as enquiry (0.82)

## False payments and missed complaints (30 messages)

- Real payments noticed: 8 of 8. Missed: none
- Wrongly marked as paid: 0 of 12.
- Complaints flagged: 6 of 10. Missed: button gayab hai shirt ka; mithai basi thi; phone theek karwaya tha, phir band ho gaya; kaam adhura chhod ke chale gaye
