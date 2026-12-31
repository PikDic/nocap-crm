import {api, nameOf, quote, rupees, shop} from './api.js';
import {fill, h, icon, toast} from './dom.js';
import {at, openPerson} from './go.js';
import {add} from './add.js';

let filter = 'all';
let words = '';

const markFor = (c) => (c.due > 0 ? 'rupee' : {paid: 'check', lost: 'cross'}[c.stage]);

/** We answered, and they have not written for three days. */
const quiet = (c) => ['talking', 'order'].includes(c.stage) && c.last_out >= c.last_in && Date.now() / 1000 - c.last_out > 3 * 86400;

export async function people(page, live) {
  const list = h('ul');
  const chips = h('div.saved', {role: 'group', 'aria-label': 'Show'});
  let everyone = [];
  let asked = 0;

  const fits = (c) => (filter === 'ignored' ? c.ignored : !c.ignored && (filter === 'all' || (filter === 'owes' ? c.due > 0 : filter === 'quiet' ? quiet(c) : c.stage === filter)));
  function draw() {
    const kinds = [['all', 'Everyone'], ['owes', 'Owes you'], ['quiet', 'Went quiet'], ...Object.entries(shop.stages), everyone.some((c) => c.ignored) && ['ignored', 'Not customers']].filter(Boolean);
    fill(chips, kinds.map(([key, title]) => h('button.chip', {'aria-pressed': String(filter === key), onclick: () => { filter = key; draw(); }}, title)));
    const rows = everyone.filter(fits);
    fill(list, rows.length ? rows.map((c) => h('li.line', {}, markFor(c) && h('span.mark', {}, icon(markFor(c))),
      h('button.who', {'aria-current': at.person === c.id && 'true', onclick: () => openPerson(c.id)}, h('span.name', {}, nameOf(c)),
        (c.due > 0 || c.amount) && h('span.sum', {}, rupees(c.due > 0 ? c.due : c.amount)), h('span.why', {}, c.due > 0 ? 'Owes you' : shop.stages[c.stage]), c.ask && h('span.said', {}, quote(c.ask)))))
      : h('li.empty', {}, words || filter !== 'all' ? 'Nobody matches that.' : 'Nobody here yet.'));
  }
  async function load() {
    const turn = ++asked;
    const found = await api('contacts?q=' + encodeURIComponent(words));
    if (turn === asked && live()) { everyone = found; draw(); }
  }
  let timer;
  const search = h('input', {type: 'search', value: words, placeholder: 'Name or number', 'aria-label': 'Search people', oninput: () => {
    words = search.value;
    clearTimeout(timer);
    timer = setTimeout(() => load().catch((e) => toast(e.message)), 180);
  }});
  await load();
  if (!live()) return;
  fill(page, h('header.cover', {}, h('p.label', {}, 'Everyone', h('span', {}, shop.business || 'NoCapCRM')), h('h1', {}, h('b', {}, String(everyone.filter((c) => !c.ignored).length)), everyone.length === 1 ? ' person' : ' people'), h('div.row', {}, h('button.add', {onclick: add}, icon('plus'), 'Add')), search),
    h('div.page', {}, chips, list));
  return everyone.find(fits)?.id;
}
