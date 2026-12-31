import {api, day, MEANS, memberName, nameOf, quote, rupees, shop, time, undoable} from './api.js';
import {composer, moneySheet} from './composer.js';
import {$, closeSheet, field, fill, h, icon, openSheet, run, toast, values} from './dom.js';
import {at, openPerson, show} from './go.js';
import {pasteSheet} from './add.js';

const change = (c, body, text) => run(async () => {
  const r = await api('contacts/' + c.id, body, 'PATCH');
  await show();
  if (text) undoable(text, r, show);
});

/** Stages as knots on the binding thread. The last one, Not now, hangs apart. */
function thread(c) {
  const steps = Object.entries(shop.stages);
  const reached = steps.findIndex(([key]) => key === c.stage);
  return h('div.thread', {role: 'group', 'aria-label': 'Where things stand'}, steps.map(([key, title], i) =>
    h('button' + (key === 'lost' ? '.apart' : c.stage !== 'lost' && i <= reached ? '.done' : ''), {
      'aria-pressed': String(key === c.stage),
      onclick: key === c.stage ? null : key === 'paid' && (c.claimed || c.amount || c.due > 0) ? () => moneySheet(c) : change(c, {stage: key, was: {stage: c.stage}}, 'Moved to ' + title),
    }, title)));
}

function khata(c) {
  if (!c.entries.length && !c.amount) return h('div.row', {}, h('button', {onclick: () => moneySheet(c)}, 'Money came'), h('button', {onclick: () => moneySheet(c, 'gave')}, 'Given on credit'));
  return [
    h('table.khata', {},
      h('thead', {}, h('tr', {}, h('th', {}, 'Date'), h('th', {}, 'For'), h('th', {}, 'Took'), h('th', {}, 'Paid'))),
      h('tbody', {},
        c.entries.slice(-8).map((e) => h('tr', {}, h('td', {}, day(e.ts)), h('td', {}, e.note || ''), h('td', {}, e.kind === 'sale' ? rupees(e.amount) : ''), h('td', {}, e.kind === 'payment' ? rupees(e.amount) : ''))),
        c.amount && h('tr.pencil', {}, h('td', {}, 'Now'), h('td', {}, 'This order'), h('td', {}, rupees(c.amount)), h('td', {}, ''))),
      c.entries.length > 0 && h('tfoot', {}, h('tr', {}, h('th', {colspan: 2}, c.due > 0 ? 'Still to come' : c.due < 0 ? 'Paid in advance' : 'All settled'), h('td', {colspan: 2}, c.due ? rupees(Math.abs(c.due)) : '')))),
    h('div.row', {}, h('button', {onclick: () => moneySheet(c)}, 'Money came'), h('button', {onclick: () => moneySheet(c, 'gave')}, 'Given on credit')),
  ];
}

function bubble(m) {
  const facts = [time(m.ts), memberName(m.member_id), m.status === 'failed' && 'Not delivered'].filter(Boolean).join(', ');
  // Pencil is a guess by NoCapCRM. Ink is confirmed by a person.
  const reading = m.direction === 'in' && h('button.guess' + (m.corrected ? '.ink' : '.pencil'), {onclick: () => meaning(m)}, icon(m.corrected ? 'check' : 'pencil'), m.label ? MEANS[m.label] : 'Not sure');
  return h('li.' + m.direction, {}, h('p', {}, m.body), h('small', {}, facts), reading);
}

function meaning(m) {
  const say = (label) => run(async () => { await api(`messages/${m.id}/label`, {label}); closeSheet(); await show(); toast('Written in ink. Thank you'); });
  openSheet('What did they mean?', h('blockquote', {}, m.body),
    m.label && !m.corrected && h('div.row', {}, h('button.main', {onclick: say(m.label)}, `Yes: ${MEANS[m.label].toLowerCase()}`)),
    h('div.choices', {}, shop.labels.filter((l) => l !== m.label).map((l) => h('button', {onclick: say(l)}, MEANS[l]))));
}

function remind(c) {
  const set = (words) => run(async () => {
    const r = await api('contacts/' + c.id, {remind_text: words}, 'PATCH');
    closeSheet();
    await show();
    undoable('Reminder set', r, show);
  });
  openSheet('Remind me about them', h('div.choices', {}, ['Tomorrow', 'Parso', 'Next week', 'Next month'].map((w) => h('button', {onclick: set(w)}, w))),
    h('form', {onsubmit: (e) => set(values(e.target).when)(e)}, field('Or say it your way', {name: 'when', required: true, placeholder: 'friday 4pm, 5 tarikh, diwali ke baad', autocomplete: 'off'}), h('div.row', {}, h('button.main', {}, 'Set'))));
}

function edit(c) {
  const save = run(async (e) => {
    const v = values(e.target);
    const now = {name: v.name, phone: v.phone.replace(/\D/g, '') || null, amount: v.amount === '' ? null : Number(v.amount), owner_id: Number(v.owner) || null, stop: !v.offers};
    const body = {was: {}};
    for (const key in now) if (now[key] !== (key === 'stop' ? Boolean(c.stop) : c[key])) { body[key] = now[key]; body.was[key] = c[key]; }
    await api('contacts/' + c.id, body, 'PATCH');
    closeSheet();
    await show();
  });
  const remove = () => openSheet(`Delete ${nameOf(c)}?`, h('p', {}, "Their messages, notes, khata and reminders go too. This can't be undone."),
    h('div.row', {}, h('button.danger', {onclick: run(async () => { await api('contacts/' + c.id, null, 'DELETE'); closeSheet(); await openPerson(null); toast('Deleted'); })}, 'Delete for good'), h('button', {onclick: closeSheet}, 'Keep')));
  openSheet('Edit', h('form', {onsubmit: save},
    field('Name', {name: 'name', value: c.name, required: true, maxlength: 120}), field('Phone number', {name: 'phone', type: 'tel', value: c.phone ? '+' + c.phone : ''}),
    field('Value of the order you are discussing, in rupees', {name: 'amount', type: 'number', min: 0, step: 1, value: c.amount ?? ''}),
    h('label', {}, 'Who looks after them', h('select', {name: 'owner'}, h('option', {value: ''}, 'Anyone'), shop.members.map((m) => h('option', {value: m.id, selected: m.id === c.owner_id}, m.name)))),
    h('label.pick', {}, h('input', {type: 'checkbox', name: 'offers', checked: !c.stop}), 'Fine to send them offers and nudges'),
    h('div.row', {}, h('button.main', {}, 'Save'), h('button.danger', {type: 'button', onclick: remove}, 'Delete this person'), !c.ignored && h('button', {type: 'button', onclick: run(async () => { closeSheet(); await change(c, {ignored: true}, 'Not a customer')(); })}, 'Not a customer'))));
}

export async function person(page, live) {
  const c = await api('contacts/' + at.person);
  if (!live()) return;
  const older = Math.max(0, c.messages.length - 8);
  const last = c.messages.findLast((m) => m.direction === 'in');
  const facts = [c.phone ? '+' + c.phone : 'No phone number yet', shop.members.length > 1 && memberName(c.owner_id), c.stop && 'No offers'].filter(Boolean).join(', ');
  fill(page,
    h('header.cover', {},
      h('div.top', {}, h('button.back', {onclick: () => openPerson(null)}, icon('back'), 'Back'), h('button', {onclick: () => pasteSheet('', c)}, 'Paste a message'), h('button', {onclick: () => edit(c)}, 'Edit')),
      h('h1', {}, nameOf(c)), h('p', {}, facts), thread(c)),
    h('div.page', {},
      c.says_paid && h('div.notice', {}, h('p', {}, h('b', {}, `They say they paid${c.claimed || c.amount ? ' ' + rupees(c.claimed || c.amount) : ''}. `), 'Look in your bank or UPI app. A screenshot is not proof.'),
        h('div.row', {}, h('button.main', {onclick: () => moneySheet(c)}, 'Money came'), h('button', {onclick: change(c, {says_paid: false}, 'Kept as not paid')}, 'Not yet'))),
      c.problem && h('div.notice.bad', {}, h('p', {}, h('b', {}, 'They have a problem. '), 'It stays on your list until you mark it solved.'), h('button', {onclick: change(c, {problem: false}, 'Marked solved')}, 'Solved')),
      c.ignored && h('div.notice', {}, h('p', {}, 'Not a customer. They stay off your lists, and what they write isn’t kept. Their old messages are deleted after a day; until then, “They are a customer” brings them back.'), h('button', {onclick: change(c, {ignored: false}, 'Back on your lists')}, 'They are a customer')),
      h('section', {}, h('h2', {}, 'Messages'),
        c.ask && !(last && last.body.startsWith(c.ask.slice(0, 60))) && h('p', {}, 'Last asked: ', quote(c.ask)),
        c.hidden > 0 && h('p.small', {}, `${c.hidden} older ${c.hidden === 1 ? 'message was' : 'messages were'} read but not kept.`),
        older > 0 && h('button', {onclick: (e) => { $('.msgs', page).prepend(...c.messages.slice(0, older).map(bubble)); e.currentTarget.remove(); }}, `Show ${older} earlier`),
        h('ol.msgs', {}, c.messages.slice(older).map(bubble)),
        c.messages.some((m) => m.direction === 'in' && !m.corrected) && h('p.small', {}, 'Pencil is NoCapCRM’s guess. Tap it to confirm or fix.')),
      h('section.write', {}, c.why && h('p.why', {}, c.why, c.needs_reply && h('button.link', {onclick: change(c, {needs_reply: false}, 'No reply needed')}, 'No reply needed')),
        composer(c, {start: c.why && !c.says_paid ? c.draft : ''}),
        shop.linked && !c.ignored && h('p.small', {}, 'Family or a supplier? ', h('button.link', {onclick: change(c, {ignored: true}, 'Not a customer')}, 'Not a customer'))),
      h('div.follow', {}, h('span', {}, icon('clock'), c.remind_at ? `Follow up ${time(c.remind_at)}` : 'No follow-up set'),
        c.remind_at && h('button.link', {onclick: change(c, {remind_at: null}, 'Follow-up removed')}, 'Remove'), h('button', {onclick: () => remind(c)}, c.remind_at ? 'Change' : 'Remind me')),
      h('section', {}, h('h2', {}, 'Khata'), khata(c)),
      c.events.length > 0 && h('details', {}, h('summary', {}, 'What changed'), h('ul.changes', {}, c.events.map((e) => h('li', {}, h('span', {}, e.what, h('small', {}, `${time(e.ts)}, ${memberName(e.member_id) || 'by itself'}`)),
        h('button.link', {onclick: run(async () => { await api(`events/${e.id}/undo`, {}); await show(); })}, 'Undo')))))));
}
