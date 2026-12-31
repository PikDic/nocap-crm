# Messages from HINT3

Text from [HINT3](https://github.com/hellohaptik/HINT3) v2 (Arora, Jain, Chaturvedi and Modi, "HINT3: Raising the bar for Intent Detection in the Wild", 2020): messages sent to the live chatbots of two Indian shops, SOFMattress and Curekart. Haptik replaced names, numbers and other personal details with made-up ones.

- `test.tsv` (360), `fresh.tsv` (220, the set nothing was tuned on), `train.tsv` (290) and `dev.tsv` (110): first messages from real people, relabelled by hand for NoCapCRM. `unclear` means the message alone doesn't say what the person wants. In `test.tsv` and `fresh.tsv` the second column holds other labels that would also be fair.
- `experts.tsv` (637): written by Haptik's staff to sound like customers. Their intents are mapped to NoCapCRM's labels.

**Changed from HINT3:** new labels, repeated messages removed, and a selection taken. Haptik had already swapped personal details for made-up ones, but some looked real, so NoCapCRM replaced them again: e-mail addresses are now at example.com, phone numbers are 9000000001, and people's names, order numbers and one street-level address are invented. The shipped model was trained just before this last change, on the same messages with the earlier placeholders.

The labels were given by one AI model reading the messages, before it saw any classifier's answer. No second person has checked them.

Licence of this folder: [Open Database License 1.0](http://opendatacommons.org/licenses/odbl/1.0/), contents under the Database Contents License, the same as HINT3.
