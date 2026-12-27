/* One press on the canvas. A press on a marker, or on a word in Select & move,
   picks it up: it moves with the pointer however long it was held first. A
   press in Draw places a fixation, and holding it still sets its duration, as
   the handle beside the selected marker does at once. Only release writes to
   the drawing, so one undo reverses the whole press.

   `item` is what moves: `at(x, y)` is where a pointer at that point takes it,
   `move` shows it there and `drop` writes it. `timed` is the fixation whose
   duration the press sets: `show` draws its marker, `preview` its total. */
function canvasPress({
    down, item, timed, point, tap, longPress, popover, size, ended,
}) {
    const { pointerId, clientX, clientY, target } = down;
    const touch = down.pointerType === 'touch';
    // A stationary touch also opens the menu. Give taps and swipes more time.
    const holdMs = touch ? 400 : 180;
    const start = point(down);
    const listeners = new AbortController();
    const options = { signal: listeners.signal };
    const handle = Boolean(timed?.handle);
    let phase = 'pending', axis, value = timed?.duration_ms;
    let lastPointer = down, shown;
    target.setPointerCapture(pointerId);

    // The same square-root scale the saved marker uses.
    const update = () => {
        popover.querySelector('strong').textContent = value + ' ms';
        shown.circle.setAttribute('r', markerDiameter(value, size) / 2);
        timed.preview(value);
    };
    const holdDuration = () => {
        phase = 'duration';
        shown = timed.show();
        shown.circle.classList.add('timing');
        popover.hidden = false;
        update();
        const board = popover.parentElement.getBoundingClientRect();
        const dot = shown.circle.getBoundingClientRect();
        const center = (dot.left + dot.right) / 2 - board.left;
        const left = Math.min(center - popover.offsetWidth / 2, board.width - popover.offsetWidth - 6);
        const above = dot.top - board.top - popover.offsetHeight - 20;
        popover.style.left = Math.max(6, left) + 'px';
        popover.style.top = (above >= 4 ? above : dot.bottom - board.top + 20) + 'px';
        drag(lastPointer);
    };
    const timer = setTimeout(() => {
        if (timed && !item) holdDuration();
        else if (item && touch) phase = 'held';
    }, holdMs);

    const moved = ev => {
        const { x, y } = point(ev);
        return item.at(item.x + x - start.x, item.y + y - start.y);
    };
    const drag = ev => {
        if (ev.pointerId !== pointerId) return;
        lastPointer = ev;
        const dx = ev.clientX - clientX, dy = ev.clientY - clientY;
        if (item) {
            // A click with a shaky hand is still a click.
            if (phase !== 'move' && Math.hypot(dx, dy) <= (touch ? 8 : 3)) return;
            phase = 'move';
            clearTimeout(timer);
            item.move(moved(ev));
            return;
        }
        // If the hand starts moving a little early, keep waiting for the
        // hold to complete. A touch that moves first pans the drawing area.
        if (!axis && Math.hypot(dx, dy) <= (handle ? 2 : 8)) return;
        if (phase === 'pending') {
            phase = touch ? 'swipe' : 'pending';
            if (touch) clearTimeout(timer);
            return;
        }
        if (phase !== 'duration') return;
        // Keep the first drag direction even if the pointer veers sideways.
        axis ??= Math.abs(dx) >= Math.abs(dy) ? 'x' : 'y';
        const distance = axis === 'x' ? dx : -dy;
        value = Math.max(1, timed.duration_ms + 10 * Math.round(distance / 5));
        popover.classList.toggle('vertical', axis === 'y');
        update();
    };
    const finish = () => {
        clearTimeout(timer);
        listeners.abort();
        shown?.circle.classList.remove('timing');
        shown?.remove();
        popover.hidden = true;
        popover.classList.remove('vertical');
    };
    const cancel = () => {
        if (listeners.signal.aborted) return;
        finish();
        if (phase === 'move') item.move(item.from);
        if (phase === 'duration') timed.preview(null);
        ended(true);
    };
    const release = ev => {
        if (ev.pointerId !== pointerId) return;
        drag(ev);
        const still = Math.hypot(ev.clientX - clientX, ev.clientY - clientY) <= 8;
        if (handle && value === timed.duration_ms) {
            cancel();
            return;
        }
        if (phase === 'held' || (phase === 'duration' && touch && !axis)) {
            cancel();
            longPress(clientX, clientY, target);
            return;
        }
        finish();
        const consumed = phase !== 'pending' || !still;
        ended(consumed);
        if (phase === 'move') item.drop(moved(ev));
        else if (phase === 'duration') timed.set(value);
        else if (!consumed) tap();
    };
    if (handle) {
        clearTimeout(timer);
        holdDuration();
    }
    target.addEventListener('pointermove', drag, options);
    target.addEventListener('pointerup', release, options);
    target.addEventListener('pointercancel', cancel, options);
    target.addEventListener('lostpointercapture', cancel, options);
    window.addEventListener('blur', cancel, options);
    window.addEventListener('keydown', ev => {
        if (ev.key === 'Escape') {
            ev.preventDefault();
            ev.stopPropagation();
            cancel();
        }
    }, { ...options, capture: true });
    return cancel;
}
