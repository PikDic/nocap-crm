import {api, day, loadShop, shop} from './api.js';
import {closeSheet, field, fill, h, openSheet, run, toast, values} from './dom.js';
import {show} from './go.js';
import {closeShop, lineSection} from './line.js';
import {newOffer, runOffer} from './offers.js';

const saveShop = run(async (e) => { const v = values(e.target); await api('settings', {business: v.business, upi: v.upi}); await show(); toast('Saved'); });

function replySheet(r = {title: '', body: ''}) {
  const box = h('textarea', {name: 'body', rows: 5, required: true, maxlength: 1000});
  box.value = r.body;
  const put = (word) => () => { box.setRangeText(word, box.selectionStart, box.selectionEnd, 'end'); box.focus(); };
  openSheet(r.id ? 'Edit saved reply' : 'New saved reply', h('form', {onsubmit: run(async (e) => { await api('replies' + (r.id ? '/' + r.id : ''), values(e.target), r.id ? 'PATCH' : 'POST'); closeSheet(); await show(); })},
    field('Short name for the button', {name: 'title', required: true, maxlength: 40, value: r.title}), h('label', {}, 'Text', box),
    h('div.saved', {}, h('span.small', {}, 'Fills itself:'), ['{name}', '{amount}', '{upi}', '{shop}'].map((w) => h('button.chip', {type: 'button', onclick: put(w)}, w))),
    h('p.small', {}, 'Put anything you want to be asked for in square brackets, such as [day].'),
    h('div.row', {}, h('button.main', {}, 'Save'), r.id && h('button.danger', {type: 'button', onclick: run(async () => { await api('replies/' + r.id, null, 'DELETE'); closeSheet(); await show(); })}, 'Delete'))));
}

const addMember = () => openSheet('Add a teammate', h('form', {onsubmit: run(async (e) => { await api('members', values(e.target)); closeSheet(); await show(); })},
  field('Name', {name: 'name', required: true, maxlength: 60}), field('Phone number', {name: 'phone', type: 'tel', required: true}),
  field('6-digit PIN for them', {name: 'pin', inputmode: 'numeric', pattern: '[0-9]{6}', maxlength: 6, required: true, autocomplete: 'off'}), h('div.row', {}, h('button.main', {}, 'Add'))));
const dropMember = (m) => openSheet(`Remove ${m.name}?`, h('p', {}, 'They are signed out at once. Their customers stay.'),
  h('div.row', {}, h('button.danger', {onclick: run(async () => { await api('members/' + m.id, null, 'DELETE'); closeSheet(); await show(); })}, 'Remove'), h('button', {onclick: closeSheet}, 'Keep')));
const keepText = run(async (e) => { const on = e.target.checked; await api('settings', {keep_text: on}); shop.keep_text = on; toast(on ? 'Full chats will be kept from now on' : 'Older chat text removed'); });

export async function shopPage(page, live) {
  await loadShop();
  const [replies, rounds] = await Promise.all([api('replies'), api('rounds')]);
  if (!live()) return;
  const waiting = rounds.recent.filter((r) => r.done < r.total);
  fill(page, h('header.cover', {}, h('p.label', {}, 'Your shop', h('span', {}, shop.me.name)), h('h1', {}, shop.business || 'Name your shop')),
    h('div.page', {},
      h('section', {}, h('h2', {}, 'Send an offer'), h('p', {}, 'Write it once. It opens each person’s chat with their name filled in, and you tap send. Nobody gets two in a week.'),
        waiting.map((r) => h('div.follow', {}, h('span', {}, `${r.done} of ${r.total} done, from ${day(r.ts)}`), h('button', {onclick: run(() => runOffer(r.id))}, 'Continue'))),
        h('button.main', {onclick: () => newOffer(rounds.groups)}, 'Write an offer')),
      h('section', {}, h('h2', {}, 'Saved replies'), h('ul.plain', {}, replies.map((r) => h('li', {}, h('button', {onclick: () => replySheet(r)}, h('b', {}, r.title), h('span', {}, r.body))))), h('button', {onclick: () => replySheet()}, 'Add a saved reply')),
      h('section', {}, h('h2', {}, 'Shop details'), h('form', {onsubmit: saveShop}, field('Shop name', {name: 'business', value: shop.business, maxlength: 80}), field('UPI ID for payment reminders', {name: 'upi', value: shop.upi, placeholder: 'yourshop@okaxis', autocapitalize: 'off', autocomplete: 'off'}), h('div.row', {}, h('button', {}, 'Save')))),
      h('section', {}, h('h2', {}, 'Team'), h('ul.plain', {}, shop.members.map((m) => h('li.member', {}, h('b', {}, m.name), h('span', {}, '+' + m.phone), m.id !== shop.me.id && h('button.link', {onclick: () => dropMember(m)}, 'Remove')))), h('button', {onclick: addMember}, 'Add a teammate')),
      h('section', {}, h('h2', {}, 'WhatsApp'), shop.line ? lineSection() : shop.api ? [h('p', {}, `Connected. ${shop.sent} of ${shop.free} free direct replies used this month.`), h('progress', {max: shop.free, value: Math.min(shop.sent, shop.free)})] : h('p', {}, 'Not connected. You add messages yourself, which is free. The README explains how to connect a WhatsApp Business number.'),
        shop.brain === 'rules' && h('div.notice', {}, h('b', {}, 'Reading messages by keywords only. '), 'The trained model is not installed, so more messages will show “Not sure”.')),
      h('section', {}, h('h2', {}, 'Privacy'), h('label.pick', {}, h('input', {type: 'checkbox', checked: shop.keep_text, onchange: keepText}), 'Keep full chat text'), h('p.small', {}, 'When this is off, message text is removed after 7 days and imported chats are never kept. Only the last thing each person asked stays.')),
      h('div.row', {}, h('a.button', {href: '/api/export.csv', download: true}, 'Download everyone (CSV)'), h('button', {onclick: run(async () => { await api('logout', {}); location.reload(); })}, 'Sign out'), shop.line && h('button.danger', {onclick: closeShop}, 'Close this shop'))));
}
