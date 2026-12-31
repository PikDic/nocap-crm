import {toast, run} from './dom.js';

/** What the server said about the shop and who is signed in. */
export const shop = {};

export async function api(path, body, method) {
  const isForm = body instanceof FormData;
  let response;
  try {
    response = await fetch('/api/' + path, {
      method: method || (body ? 'POST' : 'GET'),
      headers: {'x-nocap': '1', ...(body && !isForm ? {'content-type': 'application/json'} : {})},
      body: isForm ? body : body && JSON.stringify(body),
    });
  } catch {
    throw Error('No connection. Check your internet and try again.');
  }
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && shop.signed_in) location.reload();
  if (!response.ok) {
    const error = Error(typeof data.detail === 'string' ? data.detail : 'Please check what you typed and try again.');
    error.status = response.status;
    throw error;
  }
  return data;
}

export async function loadShop() {
  const fresh = await api('me');
  for (const key of Object.keys(shop)) delete shop[key];
  Object.assign(shop, fresh);
}

/** Say what happened and offer to take it back. */
export const undoable = (text, result, refresh) =>
  toast(text, result.event && run(async () => {
    await api(`events/${result.event}/undo`, {});
    await refresh();
  }));

const IST = {timeZone: 'Asia/Kolkata'};
const show = (ts, options) => new Date(ts * 1000).toLocaleString('en-IN', {...options, ...IST});
export const rupees = (n) => '₹' + Number(n).toLocaleString('en-IN');
export const day = (ts) => show(ts, {day: 'numeric', month: 'short'});
export const longDay = (ts) => show(ts, {weekday: 'long', day: 'numeric', month: 'long'});
export const time = (ts) => show(ts, {day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'});
export const nameOf = (c) => c.name || (c.phone ? '+' + c.phone : 'Unknown person');
export const memberName = (id) => shop.members.find((m) => m.id === id)?.name;
export const quote = (text) => `“${text}”`;

export const MEANS = {
  enquiry: 'Asking about something', price: 'Asking the price', order: 'Wants to order', payment: 'Says they paid', status: 'Asking where it is',
  problem: 'Has a problem', later: 'Will decide later', not_interested: 'Not interested', chat: 'Just chatting',
};
