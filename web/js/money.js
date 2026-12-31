import {api, day, nameOf, rupees, shop} from './api.js';
import {moneySheet, replySheet} from './composer.js';
import {fill, h, icon, run} from './dom.js';
import {goTab, openPerson} from './go.js';

const line = (c, amount, note, mark) => h('li.line', {}, h('span.mark', {}, icon(mark)),
  h('button.who', {onclick: () => openPerson(c.id)}, h('span.name', {}, nameOf(c)), amount && h('span.sum', {}, rupees(amount)), h('span.said', {}, note)),
  c.says_paid ? h('button.act', {onclick: () => moneySheet(c), 'aria-label': `Money came from ${nameOf(c)}`}, 'Money came')
    : h('button.act', {onclick: run(() => replySheet(c.id)), 'aria-label': `Remind ${nameOf(c)}`}, 'Remind'));

export async function money(page, live) {
  const b = await api('khata');
  if (!live()) return;
  fill(page,
    h('header.cover', {}, h('p.label', {}, 'Khata', h('span', {}, shop.business || 'NoCapCRM')), h('h1', {}, h('b', {}, rupees(b.owed)), ' to collect')),
    h('div.page', {},
      h('dl.figures', {}, h('div', {}, h('dt', {}, 'Came in the last 7 days'), h('dd', {}, rupees(b.week))), h('div', {}, h('dt', {}, 'Came this month'), h('dd', {}, rupees(b.month))), h('div', {}, h('dt', {}, 'New people in 7 days'), h('dd', {}, String(b.new_people)))),
      !b.owing.length && !b.recent.length && !b.orders.length && !b.claims.length && h('div.empty', {}, h('p', {}, 'Nothing written yet. Open a person and tap “Money came” or “Given on credit”.')),
      !shop.upi && b.owing.length > 0 && h('div.notice', {}, h('p', {}, 'Add your UPI ID once, and every payment reminder includes it.'), h('button', {onclick: () => goTab('shop')}, 'Add UPI ID')),
      b.claims.length > 0 && h('section', {}, h('h2', {}, 'Check your account'), h('ul', {}, b.claims.map((c) => line(c, c.claimed || c.amount, 'Says they paid', 'rupee')))),
      b.owing.length > 0 && h('section', {}, h('h2', {}, 'Owes you'), h('ul', {}, b.owing.map((c) => line(c, c.due, `Since ${day(c.since)}`, 'rupee')))),
      b.orders.length > 0 && h('section', {}, h('h2', {}, 'Orders not paid yet'), h('ul', {}, b.orders.map((c) => line(c, c.amount, 'Order being discussed', 'clock')))),
      b.recent.length > 0 && h('section', {}, h('h2', {}, 'Latest entries'), h('table.khata', {}, h('thead', {}, h('tr', {}, h('th', {}, 'Date'), h('th', {}, 'Who'), h('th', {}, 'Took'), h('th', {}, 'Paid'))),
        h('tbody', {}, b.recent.map((e) => h('tr', {}, h('td', {}, day(e.ts)), h('td', {}, h('button.link', {onclick: () => openPerson(e.contact_id)}, e.name || 'Unknown'), e.note && h('small', {}, e.note)), h('td', {}, e.kind === 'sale' ? rupees(e.amount) : ''), h('td', {}, e.kind === 'payment' ? rupees(e.amount) : '')))))) ));
  return (b.claims[0] || b.owing[0] || b.orders[0])?.id;
}
