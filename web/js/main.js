import {add, chooseMe, pasteSheet} from './add.js';
import {api, loadShop, shop} from './api.js';
import {$, closeSheet, field, fill, h, icon, openSheet, run, sheetOpen, toast, values} from './dom.js';
import {at, goTab, onShow, show} from './go.js';
import {money} from './money.js';
import {people} from './people.js';
import {person} from './person.js';
import {shopPage} from './shop.js';
import {today} from './today.js';

const TABS = {today: ['Today', 'today', today], money: ['Khata', 'rupee', money], people: ['People', 'people', people], shop: ['Shop', 'shop', shopPage]};
const wide = matchMedia('(min-width: 1000px)');
let turn = 0;

/** Phone: one page at a time. Computer: the list on the left page, the open customer on the right. */
async function render() {
  const mine = ++turn;
  const live = () => mine === turn;
  const list = $('#list'), open = $('#open');
  drawNav();
  // A computer has room for a customer beside the list, so the first one is opened there until someone is picked
  if (at.auto) at.person = null;
  at.auto = false;
  const showList = wide.matches || !at.person;
  const jobs = [];
  if (showList) jobs.push(TABS[at.tab][2](list, live));
  if (at.person) jobs.push(person(open, live));
  const results = await Promise.allSettled(jobs);
  if (!live()) return;
  const first = wide.matches && !at.person && results[0].value;
  if (first) {
    at.person = first;
    at.auto = true;
    const [opened] = await Promise.allSettled([person(open, live)]);
    if (!live()) return;
    results.push(opened);
  }
  list.hidden = !showList;
  open.hidden = !at.person && !(wide.matches && at.tab !== 'shop');
  if (!at.person) fill(open, h('div.blank', {}, h('p', {}, 'Whoever you pick from the list opens here.')));
  drawNav();
  for (const r of results) if (r.status === 'rejected') toast(r.reason.message);
}

function drawNav() {
  const nav = $('#nav');
  nav.hidden = false;
  fill(nav, Object.entries(TABS).map(([key, [title, mark]]) => h('button', {'aria-current': at.tab === key && 'page', onclick: () => goTab(key)}, h('span.tab', {}, icon(mark), key === 'today' && at.waiting > 0 && h('b', {}, String(at.waiting))), title)));
}

const pickShop = (shops, typed) => openSheet('Which shop?', h('p', {}, 'Your number and PIN open more than one.'),
  h('div.row', {}, shops.map((s) => h('button', {onclick: run(async () => { await api('login', {...typed, shop: s.id}); closeSheet(); await start(); })}, s.name))));

function gate(opening = false) {
  const fresh = shop.fresh || opening;
  const enter = run(async (e) => {
    const typed = values(e.target);
    const answer = await api(fresh ? 'setup' : 'login', typed);
    if (answer.choose) return pickShop(answer.choose, typed);
    await start();
  });
  $('#nav').hidden = $('#open').hidden = true;
  fill($('#list'), h('header.cover.front', {}, h('p.label', {}, 'NoCapCRM'), h('h1', {}, fresh ? 'Open a new khata for your shop' : 'Who needs a message today?'), h('p', {}, 'Your WhatsApp customers in one short list: who to reply to, who paid, who still owes.')),
    h('div.page', {}, h('form', {onsubmit: enter},
      fresh && field(shop.signup ? 'Joining code, from whoever runs this service' : 'Setup code (shown where the app was started)', {name: 'code', required: true, autocomplete: 'off'}), fresh && field('Your name', {name: 'name', required: true, autocomplete: 'name'}),
      field('Your phone number', {name: 'phone', type: 'tel', required: true, autocomplete: 'username'}),
      field('6-digit PIN', {name: 'pin', type: 'password', inputmode: 'numeric', pattern: '[0-9]{6}', maxlength: 6, required: true, autocomplete: fresh ? 'new-password' : 'current-password'}),
      h('div.row', {}, h('button.main', {}, fresh ? 'Start' : 'Sign in'), shop.signup && h('button', {type: 'button', onclick: () => gate(!opening)}, opening ? 'I already have a shop here' : 'Open a new shop')))));
}

async function start() {
  try {
    await loadShop();
  } catch (error) {
    return fill($('#list'), h('header.cover.front', {}, h('p.label', {}, 'NoCapCRM'), h('h1', {}, 'Can’t open')), h('div.page', {}, h('p', {}, error.message), h('button', {onclick: start}, 'Try again')));
  }
  if (!shop.signed_in) return gate();
  const hash = location.hash;
  if (hash) history.replaceState(null, '', '/');
  await show();
  if (hash.startsWith('#import=')) await run(async () => chooseMe(await api('import/' + encodeURIComponent(hash.slice(8)))))();
  if (hash.startsWith('#paste=')) await pasteSheet(decodeURIComponent(hash.slice(7)));
  if (hash === '#add') add();
  if (hash === '#sharefail') toast("That file isn't a one-to-one WhatsApp chat export.");
}

/** Refresh by itself only when nobody is in the middle of something. */
const idle = () => !document.hidden && shop.signed_in && !sheetOpen() && at.tab !== 'shop' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName) && ![...document.querySelectorAll('textarea')].some((t) => t.value !== (t.dataset.start || ''));

onShow(render);
$('#sheet').addEventListener('click', (e) => { if (e.target === e.currentTarget) closeSheet(); });
document.addEventListener('visibilitychange', () => idle() && show());
setInterval(() => idle() && show(), 30000);
wide.addEventListener('change', () => shop.signed_in && show());
start();
