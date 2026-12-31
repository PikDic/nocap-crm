import {api, nameOf, quote, shop} from './api.js';
import {$, closeSheet, field, h, openSheet, run, toast, values} from './dom.js';
import {openPerson} from './go.js';

export function add() {
  const file = h('input', {type: 'file', accept: '.txt,.zip,text/plain,application/zip', hidden: true, onchange: run(async () => {
    if (!file.files[0]) return;
    const form = new FormData();
    form.append('file', file.files[0]);
    chooseMe(await api('import', form));
  })});
  const byName = run(async (e) => {
    const v = values(e.target);
    const r = await api('contacts', {name: v.name, phone: v.phone || null});
    closeSheet();
    await openPerson(r.id);
    if (r.existed) toast('You already have this person.');
  });
  openSheet('Add', file,
    h('button.main.wide', {onclick: run(() => pasteSheet(''))}, 'Paste one message'),
    h('h3', {}, 'Or a whole WhatsApp chat'),
    h('p', {}, 'Open their chat, tap the menu, then ', h('b', {}, 'Export chat'), ' and ', h('b', {}, 'Without media'), '. Save the file and pick it here.'),
    h('button', {onclick: () => file.click()}, 'Pick the chat file'),
    h('h3', {}, 'Or just a name'),
    h('form', {onsubmit: byName}, field('Name', {name: 'name', required: true, maxlength: 120}), field('Phone number', {name: 'phone', type: 'tel'}), h('div.row', {}, h('button', {}, 'Save'))));
}

/** One copied or shared message: whose is it? */
export async function pasteSheet(text, current) {
  const people = await api('contacts?q=').catch(() => []);
  const fresh = h('div', {}, field('Their name', {name: 'name', maxlength: 120}), field('Phone number (optional)', {name: 'phone', type: 'tel'}));
  const toggle = () => { fresh.hidden = who.value !== ''; $('input', fresh).required = who.value === ''; };
  const who = h('select', {name: 'who', onchange: toggle}, h('option', {value: ''}, 'Someone new'), people.map((c) => h('option', {value: c.id}, nameOf(c))));
  const box = h('textarea', {name: 'text', rows: 3, required: true, maxlength: 4000});
  box.value = text;
  if (current) who.value = String(current.id);
  toggle();
  const save = run(async (e) => {
    const v = values(e.target);
    const known = Number(v.who) || null;
    const r = await api('paste', {text: v.text, contact_id: known, name: known ? '' : v.name, phone: known ? null : v.phone || null});
    closeSheet();
    await openPerson(r.id);
  });
  openSheet('What did they write?', h('form', {onsubmit: save}, h('label', {}, 'Message', box), h('label', {}, 'Who wrote it?', who), fresh, h('div.row', {}, h('button.main', {}, 'Add'))));
}

/** After a chat file is read: which sender are you? */
export function chooseMe(chat) {
  const other = chat.senders.find((s) => s !== chat.me) || '';
  const title = chat.title || other || 'WhatsApp chat';
  const hasNumber = /^[+\d\s()-]{8,}$/.test(title);
  const option = (value, label, checked) => h('label.pick', {}, h('input', {type: 'radio', name: 'me', value, required: true, checked}), label);
  openSheet(title, h('form', {onsubmit: run((e) => finish(chat, new FormData(e.target)))},
    h('p', {}, `${chat.count} messages. Which one is you?`),
    chat.senders.map((s) => option(s, s, s === chat.me)),
    chat.senders.length === 1 && option('-', "Neither, I haven't replied yet", !chat.me),
    !hasNumber && field('Their phone number (optional, lets you reply from here)', {name: 'phone', type: 'tel'}),
    h('p.small', {}, shop.keep_text ? 'Your team chose to keep the full chat text.' : 'Only what they want, the amount and the follow-up are saved. The chat text is not.'),
    h('div.row', {}, h('button.main', {}, 'Add this person'))));
}

async function finish(chat, form) {
  const r = await api('import/' + chat.token, form);
  if (!r.ask) {
    closeSheet();
    await openPerson(r.id);
    return toast(r.added ? 'Chat added' : 'Nothing new in this chat');
  }
  const same = (value) => run(async () => { form.set('same', value); await finish(chat, form); });
  openSheet(`Same ${r.ask[0].name}?`, h('p', {}, 'You already have someone with this name. Is this chat with the same person?'),
    h('div.choices', {}, r.ask.map((c) => h('button', {onclick: same(c.id)}, 'Yes: ', [c.phone && '+' + c.phone, shop.stages[c.stage], c.ask && quote(c.ask)].filter(Boolean).join(', '))), h('button.main', {onclick: same('new')}, 'No, someone else')));
}
