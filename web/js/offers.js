import {api, nameOf, shop} from './api.js';
import {openWhatsApp} from './composer.js';
import {$, closeSheet, fill, h, openSheet, run, toast} from './dom.js';
import {show} from './go.js';

export function newOffer(groups) {
  const usable = groups.filter((g) => g.people.length);
  if (!usable.length) return openSheet('Nobody to send to yet', h('p', {}, 'People appear here once they have a phone number and have asked for something or bought from you. Anyone who asked you to stop is left out.'));
  let group = usable[0];
  const chips = h('div.saved'), list = h('div.tick');
  const box = h('textarea', {rows: 4, required: true, maxlength: 1000, placeholder: 'Hi {name}, new stock is here. Shall I send photos?', 'aria-label': 'Offer'});
  function draw() {
    fill(chips, usable.map((g) => h('button.chip', {type: 'button', 'aria-pressed': String(g === group), onclick: () => { group = g; draw(); }}, `${g.title} (${g.people.length})`)));
    fill(list, group.people.map((p) => h('label.pick', {}, h('input', {type: 'checkbox', value: p.id, checked: true}), nameOf(p))));
  }
  draw();
  const start = run(async () => {
    const people = [...list.querySelectorAll('input:checked')].map((i) => Number(i.value));
    if (!people.length) throw Error('Pick at least one person');
    if (box.value.includes('{amount}')) throw Error('An offer can’t use {amount}. Type the price instead');
    if (box.value.includes('{upi}') && !shop.upi) throw Error('Add your UPI ID in Shop first');
    if (box.value.includes('{shop}') && !shop.business) throw Error('Add your shop name in Shop first');
    const r = await api('rounds', {text: box.value.trim(), people});
    await runOffer(r.id);
  });
  openSheet('Write an offer', h('form', {onsubmit: start}, h('label', {}, 'Message. {name} becomes each person’s name', box), chips, list, h('div.row', {}, h('button.main', {}, 'Start'))));
}

/** One person at a time: open the chat, send, next. */
export async function runOffer(id) {
  const r = await api('rounds/' + id);
  const todo = r.people.filter((p) => p.state === 'todo');
  const done = r.people.length - todo.length;
  if (!todo.length) { closeSheet(); await show(); return toast(`Done. ${r.people.filter((p) => p.state === 'sent').length} sent`); }
  const p = todo[0];
  const mark = (state) => run(async () => {
    try {
      await api(`rounds/${id}/${p.id}`, {state});
    } finally {
      await runOffer(id); // also after a refusal, so a stale card never stays open
    }
  });
  openSheet(nameOf(p), h('progress', {max: r.people.length, value: done, 'aria-label': `${done} of ${r.people.length} done`}), h('blockquote', {}, p.text),
    h('div.row', {}, h('button.main', {id: 'go', onclick: run(async () => { await openWhatsApp(() => api(`contacts/${p.id}/open`, {text: p.text})); $('#sent').hidden = false; $('#go').className = ''; })}, 'Send on WhatsApp'),
      h('button.main', {id: 'sent', hidden: true, onclick: mark('sent')}, 'Sent, next'), h('button', {onclick: mark('skipped')}, 'Skip')));
}
