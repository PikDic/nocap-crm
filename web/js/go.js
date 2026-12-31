// Moving between pages without the screens importing each other.
import {closeToast} from './dom.js';

export const at = {tab: 'today', person: null, auto: false, waiting: 0};
let render = async () => {};
export const onShow = (fn) => { render = fn; };
export const show = () => render();

export function goTab(tab) {
  closeToast();
  at.tab = tab;
  at.person = null;
  at.auto = false;
  scrollTo(0, 0);
  return render();
}

export function openPerson(id) {
  closeToast();
  at.person = id;
  at.auto = false;
  scrollTo(0, 0);
  return render();
}
