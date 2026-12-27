/* A press is anchored to a marker or a new position. Only release writes
   to the drawing, so one undo reverses the whole adjustment. */
function fixationPress({
    down, marker, placement, point, editing, emit, consume, openMenu,
    popover, size, showPlacement, previewDuration,
}) {
    const { pointerId, clientX, clientY, pointerType, target } = down;
    const touch = pointerType === 'touch';
    // A stationary touch also opens the menu. Give taps and swipes more time.
    const holdMs = touch ? 400 : 180;
    const event = marker?.event ?? placement;
    const listeners = new AbortController();
    const options = { signal: listeners.signal };
    let phase = 'pending', axis, value = event.duration_ms;
    let lastPointer = down;
    let circle = marker?.circle, ghost;
    target.setPointerCapture(pointerId);

    // Preview the same square-root scale the saved marker uses.
    const update = () => {
        previewDuration(value);
        popover.querySelector('strong').textContent = value + ' ms';
        const [lo, hi] = size.duration;
        const [small, large] = size.diameter;
        const ms = Math.min(hi, Math.max(lo, value));
        const ratio = (Math.sqrt(ms) - Math.sqrt(lo)) / (Math.sqrt(hi) - Math.sqrt(lo));
        circle.setAttribute('r', (small + ratio * (large - small)) / 2);
    };
    const timer = setTimeout(() => {
        phase = 'duration';
        consume();
        if (!marker) {
            ghost = showPlacement(placement);
            circle = ghost.circle;
        }
        circle.classList.add('timing');
        popover.hidden = false;
        update();
        const board = popover.parentElement.getBoundingClientRect();
        const dot = circle.getBoundingClientRect();
        const center = (dot.left + dot.right) / 2 - board.left;
        const left = Math.min(center - popover.offsetWidth / 2, board.width - popover.offsetWidth - 6);
        const above = dot.top - board.top - popover.offsetHeight - 20;
        popover.style.left = Math.max(6, left) + 'px';
        popover.style.top = (above >= 4 ? above : dot.bottom - board.top + 20) + 'px';
        drag(lastPointer);
    }, holdMs);

    const drag = ev => {
        if (ev.pointerId !== pointerId) return;
        lastPointer = ev;
        const dx = ev.clientX - clientX, dy = ev.clientY - clientY;
        // A little drift should neither cancel the hold nor choose its axis.
        // A quick, precise move in Select & move can still finish on release.
        const tolerance = phase === 'pending' && editing && !touch && ev.type === 'pointerup' ? 3 : 8;
        if (phase !== 'move' && !axis && Math.hypot(dx, dy) <= tolerance) return;
        if (phase === 'pending') {
            // In Draw there is no competing mouse drag. If the hand starts
            // moving a little early, keep waiting for the hold to complete.
            if (!editing && !touch) {
                consume();
                return;
            }
            clearTimeout(timer);
            phase = 'move';
            consume();
        }
        if (phase === 'move') {
            if (editing) {
                const { x, y } = point(ev);
                marker.move(x, y);
            }
            return;
        }
        // Keep the first drag direction even if the pointer veers sideways.
        axis ??= Math.abs(dx) >= Math.abs(dy) ? 'x' : 'y';
        const distance = axis === 'x' ? dx : -dy;
        value = Math.max(1, event.duration_ms + 10 * Math.round(distance / 5));
        popover.classList.toggle('vertical', axis === 'y');
        update();
    };
    const finish = () => {
        clearTimeout(timer);
        listeners.abort();
        circle?.classList.remove('timing');
        popover.hidden = true;
        popover.classList.remove('vertical');
    };
    const cancel = () => {
        if (listeners.signal.aborted) return;
        finish();
        consume();
        if (phase === 'move' && editing) marker.move(event.x, event.y);
        if (phase === 'duration') {
            ghost?.remove();
            if (marker) circle.setAttribute('r', event.diameter / 2);
            previewDuration(null);
        }
    };
    const release = ev => {
        if (ev.pointerId !== pointerId) return;
        drag(ev);
        if (phase === 'duration' && touch && !axis) {
            cancel();
            openMenu(clientX, clientY, target);
            return;
        }
        finish();
        if (phase === 'duration') {
            if (placement)
                emit({ type: 'add', ...placement, duration_ms: value });
            else if (value !== event.duration_ms)
                emit({ type: 'update', fixation_id: event.fixation_id, duration_ms: value });
            else if (editing && !axis)
                emit({ type: 'select', fixation_id: event.fixation_id });
        } else if (editing) {
            const fixation_id = event.fixation_id;
            emit(phase === 'move'
                ? { type: 'move', fixation_id, ...point(ev) }
                : { type: 'select', fixation_id });
        }
    };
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
