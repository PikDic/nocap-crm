import {api, loadShop, longDay, memberName, nameOf, quote, rupees, shop} from './api.js';
import {moneySheet, replySheet} from './composer.js';
import {fill, h, icon, run} from './dom.js';
import {at, openPerson, show} from './go.js';
import {add} from './add.js';
import {lineNews} from './line.js';

// Section titles in the order the server ranks the reasons
const SECTIONS = [
  ['Check your account', ['paid'], 'rupee'],
  ['Something went wrong', ['problem'], 'alert'],
  ['Waiting for you', ['reply'], 'reply'],
  ['Follow up', ['due'], 'clock'],
  ['Pick a day', ['date'], 'ask'],
  ['Worth a nudge', ['owes', 'again', 'quiet'], 'nudge'],
  ['Said no', ['no'], 'cross'],
];
let onlyMine = false;
let all = false;

/** The section title already says it. */
const obvious = (c) => ['paid', 'problem'].includes(c.reason) || c.why === 'Waiting for your reply';

function line(c, mark) {
  const owner = shop.members.length > 1 && memberName(c.owner_id);
  const paid = c.reason === 'paid';
  return h('li.line.' + c.reason, {},
    h('span.mark', {}, icon(c.reason === 'again' ? 'again' : mark)),
    h('button.who', {onclick: () => openPerson(c.id)},
      h('span.name', {}, nameOf(c)), (c.claimed || c.amount) && h('span.sum', {}, rupees(c.claimed || c.amount)),
      !obvious(c) && h('span.why', {}, c.why),
      c.ask && h('span.said', {}, quote(c.ask)),
      owner && h('span.by', {}, owner)),
    h('button.act', {onclick: run(async () => (paid ? moneySheet(c) : replySheet(c.id))), 'aria-label': `${paid ? 'Money came from' : 'Reply to'} ${nameOf(c)}`}, paid ? 'Money came' : 'Reply'));
}

const sampleOn = run(async () => { await api('sample', {}); await show(); });
const sampleOff = run(async () => { await api('sample', null, 'DELETE'); at.person = null; await show(); });

const connect = (kind) => h('a.button' + kind, {href: '/connect'}, 'Connect WhatsApp');
const byHand = (kind) => h('button' + kind, {onclick: add}, 'Add one chat by hand');

/** The very first screen: how to get one real chat in, or look around first. */
const welcome = () => shop.line && shop.line.state !== 'on' ? h('section', {},
  h('h2', {}, 'Let WhatsApp fill it for you'),
  h('p', {}, 'Connect your WhatsApp Business number once. Your chats come in by themselves, and you keep using WhatsApp on your phone as before.'),
  !shop.approved && h('p.small', {}, 'This service is still waiting for Meta’s approval, so most numbers can’t connect yet. Start with one chat by hand.'),
  h('div.row', {}, ...(shop.approved ? [connect('.main'), byHand('')] : [byHand('.main'), connect('')]), h('button', {onclick: sampleOn}, 'Look around a sample shop')))
: shop.linked ? h('section', {}, h('h2', {}, 'WhatsApp is connected'), lineNews(), h('p', {}, 'The next person who writes to you shows up here.')) : h('section', {},
  h('h2', {}, 'Bring in one WhatsApp chat'),
  h('ol.steps', {},
    h('li', {}, 'Open a customer’s chat in WhatsApp and tap the menu (⋮, or their name on iPhone).'),
    h('li', {}, 'Tap Export chat, then Without media.'),
    h('li', {}, 'Save the file and pick it here. NoCapCRM works out what they want and when to write back.')),
  h('div.row', {}, h('button.main', {onclick: add}, 'Add a chat or message'), h('button', {onclick: sampleOn}, 'Look around a sample shop')),
  shop.api && h('p.small', {}, 'Your WhatsApp number is connected, so new messages also arrive by themselves.'));

export async function today(page, live) {
  const [people] = await Promise.all([api('today' + (onlyMine ? '?mine=true' : '')), loadShop()]);
  if (!live()) return;
  const shown = all ? people : people.slice(0, 12);
  const n = people.length;
  if (!onlyMine) at.waiting = n;
  const nobody = shop.people === 0 && n === 0;
  fill(page,
    h('header.cover', {},
      h('p.label', {}, shop.business || 'NoCapCRM', h('span', {}, longDay(Date.now() / 1000))),
      h('h1', {}, n ? [h('b', {}, String(n)), n === 1 ? ' person to message' : ' people to message'] : nobody ? 'Add your first customer' : 'All clear'),
      !nobody && h('div.row', {}, h('button.add', {onclick: add}, icon('plus'), 'Add'),
        shop.members.length > 1 && h('label.pick', {}, h('input', {type: 'checkbox', checked: onlyMine, onchange: (e) => { onlyMine = e.target.checked; show(); }}), 'Only mine'))),
    h('div.page', {},
      !nobody && lineNews(),
      nobody && welcome(),
      n === 0 && !nobody && h('div.empty', {}, h('p', {}, 'Nobody is waiting. Reminders and new messages show up here on their day.')),
      shop.sample && h('p.sample', {}, 'Sample customers. ', h('button.link', {onclick: sampleOff}, 'Clear them and start')),
      SECTIONS.map(([title, reasons, mark]) => {
        const group = shown.filter((c) => reasons.includes(c.reason));
        return group.length > 0 && h('section', {}, h('h2', {}, title), h('ul', {}, group.map((c) => line(c, mark))));
      }),
      n > shown.length && h('button', {onclick: () => { all = true; show(); }}, `Show ${n - shown.length} more`)));
  return shown[0]?.id;
}
