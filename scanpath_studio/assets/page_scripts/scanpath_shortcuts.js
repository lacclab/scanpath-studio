/*
 * Keyboard shortcuts for the Scanpath page and its same-origin figure.
 *
 * ← and → step the trial (with Shift, the comparison's B trial), and Space
 * plays or pauses the replay. They run in the page, so a rerun can replace the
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

function onKey(event) {
  const {key, target} = event;
  if (!['ArrowLeft', 'ArrowRight', ' '].includes(key) || event.defaultPrevented ||
      event.isComposing || event.altKey || event.ctrlKey || event.metaKey ||
      (key === ' ' && event.shiftKey) || !target.matches) return;
  // Leave keys to the focused widget, including Space on the step buttons.
  const background = target.matches('body, html, main, [data-testid="stMain"], ' +
    '[data-testid="stApp"], [data-testid="stAppViewContainer"], .js-plotly-plot');
  if (!background && (key === ' ' || !target.closest(steps))) return;
  if (target.isContentEditable || !target.ownerDocument.getSelection()?.isCollapsed) return;
  if ([...document.querySelectorAll(overlays)].some(el => el.checkVisibility())) return;

  if (key === ' ') {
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
