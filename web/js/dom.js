// Page building. Text always goes in as text, never as HTML.

export const $ = (selector, root = document) => root.querySelector(selector);

// 0 is dropped too, because the server sends its yes/no fields as 0 and 1. Show a number with String().
const real = (kids) => kids.flat(9).filter((k) => k !== null && k !== undefined && k !== false && k !== '' && k !== 0);

/** h('button.main', {onclick}, 'Save') builds an element. False and empty children are skipped. */
export function h(tag, props, ...kids) {
  const [name, ...classes] = tag.split('.');
  const el = document.createElement(name);
  if (classes.length) el.className = classes.join(' ');
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
    else if (key === 'value' || key === 'checked') el[key] = value;
    else el.setAttribute(key, value === true ? '' : value);
  }
  el.append(...real(kids));
  return el;
}

export const fill = (el, ...kids) => el.replaceChildren(...real(kids));

const PATHS = {
  reply: 'M10 7 4.5 12.5 10 18M5 12.5h9a6 6 0 0 1 6 6',
  alert: 'M12 4.5v9.5M12 18.7v.3',
  clock: 'M12 6.5V12l3.5 2.5M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z',
  ask: 'M8.5 8.8a3.6 3.6 0 1 1 5 3.6c-1 .5-1.5 1.1-1.5 2.4M12 18.7v.3',
  nudge: 'M6 10.5a6 6 0 0 1 12 0c0 5 2 6 2 6H4s2-1 2-6M10 20h4',
  cross: 'M6 6l12 12M18 6 6 18',
  again: 'M19.5 9A8 8 0 0 0 5 8M4.5 15A8 8 0 0 0 19 16M5 3.5V8h4.5M19 20.5V16h-4.5',
  today: 'M4 6h16M4 12h16M4 18h10',
  people: 'M9 11.5a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2.5 20.5c0-3.5 2.6-6 6.5-6s6.5 2.5 6.5 6M16 4a4 4 0 0 1 0 7.3M18 15c2.2.8 3.5 2.8 3.5 5.5',
  shop: 'M4 10v10.5h16V10M3 9.5 5 4h14l2 5.5a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0zM10 20.5v-6h4v6',
  pencil: 'M4 20l1-4.5L16.5 4 20 7.5 8.5 19 4 20zM14.5 6l3.5 3.5',
  check: 'M4.5 12.5l5 5L20 6.5',
  back: 'M14.5 5 7.5 12l7 7',
  plus: 'M12 5v14M5 12h14',
};

export function icon(name) {
  if (name === 'rupee') return h('span.rupee', {'aria-hidden': 'true'}, '₹');
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', PATHS[name]);
  svg.append(path);
  return svg;
}

let toastTimer;
export const closeToast = () => $('#toast').classList.remove('on');
export function toast(text, undo) {
  const el = $('#toast');
  fill(el, h('span', {}, text), undo && h('button', {onclick: () => (closeToast(), undo())}, 'Undo'));
  el.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(closeToast, undo ? 8000 : 4500);
}

/** Wrap a handler: no double taps, and any failure is told to the person. */
export const run = (fn) => async (event) => {
  event?.preventDefault?.();
  const button = event?.submitter || event?.currentTarget;
  const lock = button?.tagName === 'BUTTON';
  if (lock) button.disabled = true;
  try {
    await fn(event);
  } catch (error) {
    toast(error.message);
  } finally {
    if (lock) button.disabled = false;
  }
};

const sheet = () => $('#sheet');
export const sheetOpen = () => Boolean(sheet()?.open);
export const closeSheet = () => sheet().open && sheet().close();

export function openSheet(title, ...kids) {
  closeSheet();
  fill(sheet(), h('header', {}, h('h2', {}, title), h('button.round', {type: 'button', onclick: closeSheet, 'aria-label': 'Close'}, icon('cross'))), ...kids);
  sheet().showModal();
}

export const field = (label, props) => h('label', {}, label, h('input', props));
export const values = (form) => Object.fromEntries(new FormData(form));

/** The rubber stamp, pressed when money is confirmed. */
export function stamp(word) {
  const el = $('#stamp');
  el.textContent = word;
  el.classList.remove('press');
  void el.offsetWidth; // restart the animation
  el.classList.add('press');
}
