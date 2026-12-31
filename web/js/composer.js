import {api, rupees, shop, undoable} from './api.js';
import {$, closeSheet, field, h, icon, openSheet, run, stamp, toast, values} from './dom.js';
import {show} from './go.js';

const gapsIn = (text) => [...new Set(text.match(/\[[^\][\n]{1,30}\]/g) || [])];

/**
 * Where every reply is written: a ready draft, saved replies, and small boxes for whatever only the owner knows.
 * `c` is a contact as the server sends it for its own page.
 */
export function composer(c, {start = '', done = show} = {}) {
  let template = start; // the text before the small boxes are filled in
  let asked = gapsIn(start); // only gaps from a draft or saved reply; [brackets] the owner types are just text
  const box = h('textarea', {rows: 3, maxlength: 4000, placeholder: 'Write a reply', 'aria-label': 'Reply'});
  const gaps = h('div.gaps');
  box.value = box.dataset.start = start;

  function drawGaps() {
    const filled = {};
    gaps.replaceChildren(...asked.filter((gap) => template.includes(gap)).map((gap) => h('label', {}, gap.slice(1, -1), h('input', {
      autocomplete: 'off',
      inputmode: gap === '[amount]' ? 'numeric' : null,
      oninput: (e) => {
        filled[gap] = e.target.value.trim();
        box.value = Object.entries(filled).reduce((text, [g, v]) => (v ? text.replaceAll(g, () => v) : text), template);
      },
    }))));
  }
  const use = (text) => {
    template = box.value = text;
    asked = gapsIn(text);
    drawGaps();
    (gaps.querySelector('input') || box).focus({preventScroll: true});
  };
  box.addEventListener('input', () => { template = box.value; drawGaps(); });
  drawGaps();

  const seen = Math.max(0, ...c.messages.map((m) => m.id));
  function ready() {
    const text = box.value.trim();
    if (!text) { box.focus(); throw Error('Write something first'); }
    const empty = asked.filter((gap) => text.includes(gap));
    if (empty.length) { gaps.querySelector('input')?.focus(); throw Error(`Fill in ${empty.join(' and ')} first`); }
    return text;
  }
  const sendDirect = run(async () => {
    await api(`contacts/${c.id}/send`, {text: ready(), seen});
    closeSheet();
    await done();
    toast('Sent');
  });
  const sendByPhone = run(async () => {
    const text = ready();
    await openWhatsApp(() => api(`contacts/${c.id}/open`, {text, seen}));
    if (shop.linked) { // what is sent from the phone comes back by itself
      closeSheet();
      return toast('It shows up here once you send it');
    }
    askIfSent(async () => { await api(`contacts/${c.id}/replied`, {text}); await done(); });
  });
  const saveNote = run(async () => {
    const text = box.value.trim();
    if (!text) { box.focus(); throw Error('Write the note first'); }
    await api(`contacts/${c.id}/note`, {text});
    closeSheet();
    await done();
    toast('Note saved');
  });

  return h('div.composer', {},
    h('div.saved', {role: 'group', 'aria-label': 'Ready texts'},
      h('button.chip', {type: 'button', onclick: () => use(c.draft)}, icon('pencil'), 'Draft for me'),
      c.replies.map((r) => h('button.chip', {type: 'button', onclick: () => use(r.body)}, r.title))),
    gaps, box,
    h('div.row', {},
      c.can_send && h('button.main', {type: 'button', onclick: sendDirect}, 'Send'),
      c.phone && h(c.can_send ? 'button' : 'button.main', {type: 'button', onclick: sendByPhone}, 'Send on WhatsApp'),
      h('button', {type: 'button', onclick: saveNote}, 'Keep as note')),
    !c.phone && !c.can_send && h('p.small', {}, 'Add their phone number to send from here.'));
}

/** Open the tab before asking the server, or phones block it as a pop-up. */
export async function openWhatsApp(getUrl) {
  const tab = window.open('', '_blank');
  try {
    const {url} = await getUrl();
    if (tab) { tab.opener = null; tab.location = url; } else location.href = url;
  } catch (error) {
    tab?.close();
    throw error;
  }
}

export function askIfSent(yes) {
  openSheet('Did you send it?', h('p', {}, "NoCapCRM can't see what you send from your own phone."),
    h('div.row', {}, h('button.main', {onclick: run(async () => { await yes(); closeSheet(); })}, 'Yes, sent'), h('button', {onclick: closeSheet}, 'No')));
}

/** One tap from the list: their last words, a draft, send. */
export async function replySheet(id) {
  const c = await api('contacts/' + id);
  openSheet(c.name || 'Reply', c.ask && h('blockquote', {}, c.ask), composer(c, {start: c.draft}));
}

/** What the money was for, asked only when the khata can't tell. */
function purpose(c) {
  const advance = /advance/i.test(c.ask || '');
  const total = field('The whole bill, in rupees', {name: 'total', type: 'number', inputmode: 'numeric', min: 1, step: 1});
  total.hidden = true;
  const pick = (value, label, checked) => h('label.pick', {}, h('input', {type: 'radio', name: 'what', value, required: true, checked, onchange: () => {
    total.hidden = value !== 'part';
    $('input', total).required = value === 'part';
  }}), label);
  return h('fieldset', {}, h('legend', {}, 'What is it for?'),
    pick('full', 'All of what they took', c.claimed && !advance), pick('part', 'Part of a bigger bill'), total, pick('advance', 'An advance, nothing given yet', advance));
}

/** Write money into the khata. `kind` is "received" or "gave". */
export function moneySheet(c, kind = 'received') {
  const came = kind === 'received';
  const owes = c.due > 0 && `They owe ${rupees(c.due)}. This is taken off it first.`;
  const warning = h('p.notice', {role: 'alert', hidden: true});
  const save = h('button.main', {}, 'Write it down');
  let written = null; // an amount the server says is already there
  const holds = c.due < 0 && `You hold ${rupees(-c.due)} of theirs in advance.`;
  openSheet(came ? 'Money came' : 'Given on credit',
    h('p', {}, came ? 'Write down only what has reached your account or hand. ' : 'They took it now and will pay later. ', (came && owes) || holds),
    h('form', {onsubmit: run(async (e) => {
      const v = values(e.target);
      const amount = Number(v.amount);
      let r;
      try {
        r = await api(`contacts/${c.id}/money`, {
          kind, amount, note: v.note || null, total: v.what === 'part' ? Number(v.total) : null, advance: v.what ? v.what === 'advance' : null, again: amount === written,
        });
      } catch (error) {
        if (error.status !== 409) throw error;
        written = amount;
        warning.textContent = `${error.message} Is this another one?`;
        warning.hidden = false;
        save.textContent = 'Yes, write another';
        return;
      }
      closeSheet();
      if (came) stamp(r.due > 0 ? 'Part paid' : r.due < 0 ? 'Advance' : 'Paid');
      await show();
      undoable(r.due > 0 ? `${rupees(r.due)} still to come` : r.due < 0 ? `${rupees(-r.due)} kept as advance` : 'Written in their khata', r, show);
    })},
    field('Amount in rupees', {name: 'amount', type: 'number', inputmode: 'numeric', min: 1, step: 1, required: true, value: came ? c.claimed || c.amount || (c.due > 0 ? c.due : '') : c.amount || '', class: 'big'}),
    came && !c.amount && !(c.due > 0) && purpose(c),
    field('Note (optional)', {name: 'note', maxlength: 120, autocomplete: 'off'}),
    warning, h('div.row', {}, save)));
}
