// How the shop's own WhatsApp number is doing.
import {api, shop} from './api.js';
import {closeSheet, h, openSheet, run} from './dom.js';
import {show} from './go.js';

const PAST = {
  waiting: 'Waiting for your past chats. Keep WhatsApp open on your phone.',
  done: 'Your past chats are in.',
  declined: 'Past chats weren’t shared from the phone, so the list starts with today’s messages. To bring them in, disconnect, connect again and say yes to sharing.',
  missed: 'WhatsApp didn’t send your past chats in time. New messages arrive as normal. To try again, disconnect and connect once more.',
};

export const pastChats = (line) => (line.history === 'coming'
  ? [h('p', {}, `Bringing in past chats: ${line.progress}%`), h('progress', {max: 100, value: line.progress, 'aria-label': 'Past chats'})]
  : h('p', {}, PAST[line.history]));

const disconnect = () => openSheet('Disconnect WhatsApp?',
  h('p', {}, 'New messages stop coming in. Your people and khata stay.'),
  h('p', {}, 'To finish, also open WhatsApp Business on your phone: Settings, Account, Business Platform, Disconnect Account.'),
  h('div.row', {}, h('button.danger', {onclick: run(async () => { await api('connect', null, 'DELETE'); closeSheet(); await show(); })}, 'Disconnect'), h('button', {onclick: closeSheet}, 'Keep it')));

/** The WhatsApp part of the Shop page, when the service can connect numbers. */
export function lineSection() {
  const {line} = shop;
  const connect = (words) => h('a.button.main', {href: '/connect'}, words);
  if (line.state === 'on') {
    return [h('p', {}, h('b', {}, line.display), ' is connected.'), line.history !== 'done' && pastChats(line),
      h('p.small', {}, `${shop.sent} of ${shop.free} free direct replies used this month. Replies from your phone are always free.`), h('button', {onclick: disconnect}, 'Disconnect')];
  }
  if (line.state === 'expired') return [h('p', {}, `The connection to ${line.display} has run out.`), connect('Connect again')];
  return [line.state === 'off' && h('p', {}, `${line.display} is disconnected. ${line.why || ''}`),
    h('p', {}, 'Connect your WhatsApp Business number once, and customers’ messages arrive by themselves. You keep using WhatsApp on your phone.'), connect('Connect WhatsApp')];
}

/** One line on Today, only while there is something to know. */
export function lineNews() {
  const {line} = shop;
  if (!line) return null;
  if (line.state === 'expired') return h('div.notice', {}, h('p', {}, 'The WhatsApp connection has run out. You can’t reply from here until you connect again.'), h('a.button', {href: '/connect'}, 'Connect again'));
  if (line.state === 'off') return h('div.notice', {}, h('p', {}, `WhatsApp is disconnected, so new messages don’t come in. ${line.why || ''}`), h('a.button', {href: '/connect'}, 'Connect again'));
  return line.state === 'on' && ['waiting', 'coming'].includes(line.history) && h('div', {}, pastChats(line));
}

export const closeShop = () => openSheet('Close this shop for good?',
  h('p', {}, 'Every person, message, khata entry and teammate is deleted. This can’t be undone. Download your list first if you want a copy.'),
  h('form', {onsubmit: run(async (e) => { await api('close-shop', {pin: new FormData(e.target).get('pin')}); location.reload(); })},
    h('label', {}, 'Your 6-digit PIN', h('input', {name: 'pin', type: 'password', inputmode: 'numeric', required: true, autocomplete: 'off'})),
    h('div.row', {}, h('button.danger', {}, 'Delete everything'), h('button', {type: 'button', onclick: closeSheet}, 'Keep my shop'))));
