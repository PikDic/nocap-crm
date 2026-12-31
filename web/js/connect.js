// The one page that loads Facebook's script. No customer is ever shown here.
import {api} from './api.js';
import {$, fill, h, run} from './dom.js';
import {pastChats} from './line.js';

let meta;
let session = {}; // which account and number the owner picked, told by Meta's window

const page = (title, ...kids) => fill($('#list'), h('header.cover', {}, h('a.button.back-link', {href: '/'}, 'Back to my khata'), h('h1', {}, title)), h('div.page', {}, ...kids));

const loadFacebook = () => new Promise((done, fail) => {
  if (window.FB) return done();
  window.fbAsyncInit = () => {
    window.FB.init({appId: meta.app_id, autoLogAppEvents: false, xfbml: false, version: meta.version});
    done();
  };
  const script = h('script', {src: meta.sdk, async: true, crossorigin: 'anonymous'});
  script.onerror = () => fail(Error('Facebook’s sign-up window didn’t load. An ad blocker may be stopping it.'));
  document.head.append(script);
});

window.addEventListener('message', (event) => {
  if (!/^https:\/\/([a-z0-9-]+\.)*facebook\.com$/.test(event.origin)) return;
  try {
    const message = JSON.parse(event.data);
    if (message.type === 'WA_EMBEDDED_SIGNUP') session = {event: message.event, ...message.data};
  } catch { /* Facebook sends other messages too */ }
});

const digits = (value) => (/^\d+$/.test(value || '') ? value : null);

/** Meta's code lives 30 seconds, so it goes to our server at once. */
function signUp() {
  session = {};
  window.FB.login((answer) => {
    const code = answer.authResponse?.code;
    if (!code) return start(session.error_message || 'The sign-up window was closed before the end. Nothing was connected.');
    page('Connecting', h('p', {role: 'status'}, 'Linking your number. Keep WhatsApp Business open on your phone.'));
    api('connect', {code, waba_id: digits(session.waba_id), phone_number_id: digits(session.phone_number_id)}).then(connected, (error) => start(error.message));
  }, {config_id: meta.config_id, response_type: 'code', override_default_response_type: true, extras: {version: 'v5'}});
}

async function connected() {
  const {line, people, today} = await api('connect');
  if (line.state !== 'on') return start(line.why);
  page('Connected', h('p.big', {}, line.display), h('div', {role: 'status'}, pastChats(line),
      people > 0 && h('p', {}, h('b', {}, `${people} ${people === 1 ? 'person' : 'people'}`), today > 0 ? `, ${today} to message today.` : '. Nobody needs a message today.')),
    h('p', {}, 'New messages, and replies you type on your phone, now show up in your khata by themselves.'),
    h('p', {}, 'Family or friends on this number? Open them once and tap “Not a customer”. Nothing they write is kept after that.'),
    h('div.row', {}, h('a.button.main', {href: '/'}, 'Open my khata')));
  if (['waiting', 'coming'].includes(line.history)) setTimeout(() => connected().catch(() => {}), 3000);
}

function start(problem) {
  page('Connect your WhatsApp Business number',
    !meta.approved && h('div.notice', {}, h('p', {}, h('b', {}, 'Not open to every shop yet. '), 'Meta has to approve this service first. Until then only its own test numbers can connect. You can add chats by hand today.')),
    problem && h('div.notice.bad', {role: 'alert'}, h('p', {}, problem)),
    h('p', {}, 'You keep using WhatsApp Business on your phone, with the same number. NoCapCRM gets a copy of your one-to-one chats, so nobody has to paste them.'),
    h('section', {}, h('h2', {}, 'Have ready'), h('ul.steps', {},
      h('li', {}, 'The phone with your WhatsApp Business app, updated from the app store'),
      h('li', {}, 'A Facebook account that manages your business, or a new one'))),
    h('section', {}, h('h2', {}, 'What happens'), h('ol.steps', {},
      h('li', {}, 'A Facebook window opens. Pick your business and type your WhatsApp number.'),
      h('li', {}, 'WhatsApp on your phone asks you to scan a code. It also asks if you want to share past chats. Say yes to bring in up to 6 months.'),
      h('li', {}, 'Keep WhatsApp open on the phone for a few minutes while the chats come in.'))),
    h('section', {}, h('h2', {}, 'What changes on your phone'), h('ul.steps', {},
      h('li', {}, 'Broadcast lists become read-only.'),
      h('li', {}, 'Disappearing, view-once and live location messages are turned off in one-to-one chats.'),
      h('li', {}, 'WhatsApp Web is signed out once. Sign in again. Replies from the WhatsApp app for Windows don’t reach NoCapCRM.'),
      h('li', {}, 'If WhatsApp isn’t opened on the phone for about 14 days, the number is disconnected.'))),
    h('p', {}, 'Groups and calls are never copied. Message text is removed after 7 days unless you choose to keep it.'),
    h('div.row', {}, !meta.approved && h('a.button.main', {href: '/#add'}, 'Add a chat by hand'), h(meta.approved ? 'button.main' : 'button', {id: 'go', disabled: true, onclick: signUp}, 'Connect WhatsApp')), h('p.small', {id: 'wait'}, 'Loading Facebook’s sign-up window…'));
  // Loaded before the tap: a window opened later than the tap is blocked as a pop-up
  loadFacebook().then(() => { $('#go').disabled = false; $('#wait').hidden = true; }, (error) => { $('#wait').textContent = error.message; });
}

run(async () => {
  try {
    meta = await api('connect');
  } catch (error) {
    return page('Please sign in first', h('p', {}, error.message), h('a.button.main', {href: '/'}, 'Sign in'));
  }
  if (meta.line.state === 'on') return connected();
  start(meta.line.state === 'expired' ? 'The connection has run out. Connect once more to reply from here again. Nothing is lost.' : null);
})();
