/*
 * Keyboard shortcuts for the Scanpath page and its same-origin figure.
 *
 * ← and → step the trial (with Shift, the comparison's B trial), Space
 * plays or pauses the replay, and Cmd/Ctrl+Z undoes a plot change
 * (Shift+Cmd/Ctrl+Z or Ctrl+Y redoes it) from anywhere but a text field.
 * They run in the page, so a rerun can replace the
 * buttons and the figure while the shortcuts still operate the current
 * reading. Keys pressed in a figure's document don't bubble to the page, so
 * each figure in the plot stage (`__STAGE__`) is listened to as well, as it
 * draws (`__DRAWN__`, dispatched by the figure's page).
 */
const stage = __STAGE__;
const steps = '.st-key-single_prev_trial, .st-key-single_next_trial, ' +
  '.st-key-single_compare_prev, .st-key-single_compare_next';
const overlays = '[role="dialog"], [role="listbox"], [role="menu"], ' +
  '[data-testid="stPopoverBody"], .st-key-tour_card';

const background = 'body, html, main, [data-testid="stMain"], ' +
  '[data-testid="stApp"], [data-testid="stAppViewContainer"], .js-plotly-plot';

// Fields whose own undo the history keys leave alone.
const editable = 'input:not([type=checkbox], [type=radio], [type=range], ' +
  '[type=button], [type=submit], [type=color]), textarea, select, ' +
  '[role="textbox"], [role="combobox"]';

// The history button a key asks for: Cmd/Ctrl+Z undoes, Shift+Cmd/Ctrl+Z or
// Ctrl+Y redoes. Null for any other key. The physical key stands in for a
// layout whose Z and Y keys type another letter.
function historyButton(event) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return null;
  const typed = (event.key || '').toLowerCase();
  const key = /^[a-z]$/.test(typed) ? typed : (event.code || '').replace('Key', '').toLowerCase();
  if (key === 'z') return event.shiftKey ? 'viz_redo' : 'viz_undo';
  if (key === 'y' && event.ctrlKey && !event.shiftKey) return 'viz_redo';
  return null;
}

function onKey(event) {
  const {key, target} = event;
  const history = historyButton(event);
  if (!history && (!['ArrowLeft', 'ArrowRight', ' '].includes(key) ||
      event.altKey || event.ctrlKey || event.metaKey ||
      (key === ' ' && event.shiftKey))) return;
  if (event.defaultPrevented || event.isComposing || !target.matches) return;
  // Leave keys to the focused widget: Space on the step buttons, arrows in
  // a picker, and the browser's own undo in a text field. The history keys
  // work after a click on any other control.
  if (history ? target.matches(editable) :
      !target.matches(background) && (key === ' ' || !target.closest(steps))) return;
  if (target.isContentEditable || !target.ownerDocument.getSelection()?.isCollapsed) return;
  if ([...document.querySelectorAll(overlays)].some(el => el.checkVisibility())) return;

  if (history) {
    const button = document.querySelector('.st-key-' + history + ' button');
    if (!button || button.disabled) return;
    event.preventDefault();
    if (!event.repeat) button.click();
  } else if (key === ' ') {
    const frame = document.querySelector(stage + ' iframe[tabindex="0"]');
    const bar = frame?.contentDocument?.querySelector('[data-sps-transport]');
    if (!bar) return;
    event.preventDefault();
    if (!event.repeat) bar.dispatchEvent(new Event('sps-toggle-replay'));
  } else {
    const direction = key === 'ArrowLeft' ? 'prev' : 'next';
    const name = event.shiftKey ? 'single_compare_' + direction : 'single_' + direction + '_trial';
    const button = document.querySelector('.st-key-' + name + ' button');
    if (!button || button.disabled || !button.checkVisibility()) return;
    event.preventDefault();
    if (!event.repeat) button.click();
  }
}

function listenToFigure(frame) {
  if (frame?.closest(stage)) frame.contentDocument?.addEventListener('keydown', onKey);
}
document.addEventListener('keydown', onKey);
window.addEventListener(__DRAWN__, event => listenToFigure(event.detail));
listenToFigure(document.querySelector(stage + ' iframe[tabindex="0"]'));
