/* The drawing canvas and its tables. An edit shows at once: `state.drawing` is
   the server's last answer (`state.data`) with the edits it has not answered yet
   applied on top. They are sent again with each new one until an answer covers
   them, so a second drag never waits for the first and none is lost. */
function createEditor(parentElement) {
    const get = selector => parentElement.querySelector(selector);
    const root = get('.editor'), svg = get('.authoring-canvas'), viewport = get('.viewport');
    const preview = get('.preview'), popover = get('.duration-popover');
    const state = {
        data: null, drawing: null, component: null, pending: [], number: 0, lastId: 0,
        mode: 'draw', selected: null, inspected: null, panel: 'fixations', zoom: null,
    };
    const menu = installMenu();
    let markers = new Map(), boxes = new Map(), names = new Map();
    let drawn = '', cancelPress = null, tapAllowed = false, attached = null, menus;

    const make = (tag, attrs, text) => {
        const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (const [key, value] of Object.entries(attrs))
            node.setAttribute(key, value);
        if (text != null) node.textContent = text;
        svg.append(node);
        return node;
    };
    const point = e => {
        const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
        return { x: Math.round(p.x), y: Math.round(p.y) };
    };
    const within = (...size) => (x, y) => onCanvas(state.drawing, { x: Math.round(x), y: Math.round(y) }, ...size);

    const refresh = () => {
        // A press holds on to what it picked up. Draw the answer after it.
        if (cancelPress) return;
        const { words, events, placed_words, canvas_width, canvas_height,
            min_canvas_height, margin, min_word_size, default_duration_ms } = state.data;
        state.drawing = state.pending.reduce(applyEdit, { words, events, placed_words,
            canvas_width, canvas_height, min_canvas_height, margin, min_word_size, default_duration_ms });
        const next = JSON.stringify([state.data.document, state.drawing]);
        if (next !== drawn) {
            drawn = next;
            draw();
        }
        const steps = state.pending.reduce(([undo, redo], { type }) =>
            type === 'undo' ? [undo - 1, redo + 1] : type === 'redo' ? [undo + 1, redo - 1] : [undo + 1, 0],
        state.data.history);
        get('.undo').disabled = steps[0] <= 0;
        get('.redo').disabled = steps[1] <= 0;
        syncDownload();
    };
    const emit = edit => {
        edit = { ...edit, number: ++state.number };
        // Never an ID used before: an undo still to be answered can bring back
        // a fixation that is not on the canvas now.
        if (edit.type === 'add') state.selected = edit.fixation_id = ++state.lastId;
        if (edit.type === 'add' || edit.type === 'update') state.inspected = null;
        state.pending.push(edit);
        state.component.setStateValue('edits', { document: state.data.document, edits: state.pending });
        refresh();
    };

    // The download button asks for the draft of the run that drew it, which is
    // the drawing on the canvas once every edit is answered: the button is drawn
    // before the canvas. A click before that is kept, and made then. One kept
    // for long is dropped, so it can't save a file after the user has moved on.
    const DOWNLOAD = '[class*="st-key-author_download_"]';
    let downloadHeld = null;
    const holdDownload = ev => {
        if (!ev.target.closest?.(DOWNLOAD) || !state.pending.length) return;
        ev.preventDefault();
        ev.stopPropagation();
        downloadHeld = performance.now();
    };
    const syncDownload = () => {
        if (!downloadHeld || state.pending.length) return;
        const recent = performance.now() - downloadHeld < 10000;
        downloadHeld = null;
        if (recent) document.querySelector(DOWNLOAD + ' button')?.click();
    };

    const zoomButtons = [...parentElement.querySelectorAll('.zoom button')];
    const resize = () => {
        const { canvas_width: width, letter_scale, right_to_left } = state.data;
        const { canvas_height: height } = state.drawing;
        // Fit as long as the letters stay readable.
        const readable = viewport.clientWidth * letter_scale >= 0.7 * width;
        const value = state.zoom ?? (readable ? 'fit' : '1');
        for (const button of zoomButtons)
            button.setAttribute('aria-pressed', button.dataset.zoom === value);
        svg.style.width = value === 'fit' ? '100%' : `${width * Number(value)}px`;
        svg.style.aspectRatio = `${width} / ${height}`;
        const view = `${right_to_left} ${value}`;
        if (view !== state.view) viewport.scrollLeft = right_to_left ? viewport.scrollWidth : 0;
        state.view = view;
    };
    for (const button of zoomButtons)
        button.onclick = () => { state.zoom = button.dataset.zoom; resize(); };
    // Pan only the drawing area. Scrolling the page would move the controls
    // out of reach when a long passage plays back.
    const reveal = node => {
        const bounds = viewport.getBoundingClientRect(), dot = node.getBoundingClientRect();
        if (dot.left < bounds.left || dot.right > bounds.right)
            viewport.scrollLeft += (dot.left + dot.right - bounds.left - bounds.right) / 2;
        if (dot.top < bounds.top || dot.bottom > bounds.bottom)
            viewport.scrollTop += (dot.top + dot.bottom - bounds.top - bounds.bottom) / 2;
    };

    const tables = drawingTables({
        root, emit,
        placeEdge: ({ word_id, ...box }, edges) =>
            emit({ type: 'place_word', word_id, ...withEdges(state.drawing, box, edges) }),
        select: id => select(id, false), inspect: id => inspect(id, false),
    });
    const setPanel = panel => {
        if (panel) state.lastPanel = panel;
        state.panel = panel;
        get('.panel').hidden = !panel;
        const toggle = get('.panel-toggle');
        toggle.setAttribute('aria-expanded', Boolean(panel));
        toggle.ariaLabel = toggle.title = panel ? 'Hide the tables' : 'Show the tables';
        for (const tab of parentElement.querySelectorAll('[role=tab]')) {
            const active = tab.dataset.table === (panel ?? state.lastPanel);
            tab.setAttribute('aria-selected', active);
            tab.tabIndex = active ? 0 : -1;
            for (const part of ['panel', 'tools'])
                get(`.${tab.dataset.table}-${part}`).hidden = !active;
        }
    };
    get('.panel-toggle').onclick = () => setPanel(state.panel ? null : state.lastPanel);
    for (const tab of parentElement.querySelectorAll('[role=tab]')) {
        tab.onclick = () => setPanel(tab.dataset.table);
        tab.onkeydown = ev => {
            if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
            const other = tab.nextElementSibling ?? tab.previousElementSibling;
            setPanel(other.dataset.table);
            other.focus();
        };
    }
    for (const type of ['undo', 'redo', 'clear', 'one_per_word', 'reset_words'])
        get(`[data-edit=${type}]`).onclick = () => emit({ type });

    // The handles of what is selected: one beside a marker for its duration, and
    // one on each corner of a word's box, in Select & move, for its size.
    let handles = [];
    const placeHandles = () => handles.forEach(handle => handle.place());
    const drawHandles = () => {
        for (const { node } of handles) node.remove();
        const scale = state.data.letter_scale;
        const handle = (tag, attrs, about, place) => {
            const node = make(tag, { ...attrs, class: `handle ${attrs.class}` });
            const title = document.createElementNS('http://www.w3.org/2000/svg', 'title');
            title.textContent = about;
            node.append(title);
            return { node, place: () => place(node) };
        };
        handles = [];
        const circle = markers.get(state.selected)?.circle;
        if (circle && state.inspected === null) handles.push(handle('circle',
            { class: 'duration', r: 6 * scale, 'data-fixation-id': state.selected },
            'Drag to change the duration', node => {
                const x = Number(circle.getAttribute('cx'));
                const away = Number(circle.getAttribute('r')) + 9 * scale;
                // On the other side where the canvas ends.
                const fits = x + away + 7 * scale <= state.data.canvas_width;
                node.setAttribute('cx', fits ? x + away : x - away);
                node.setAttribute('cy', circle.getAttribute('cy'));
            }));
        const box = state.mode === 'edit' && boxes.get(state.inspected);
        const size = 8 * scale;
        if (box) for (const corner of ['left top', 'right top', 'left bottom', 'right bottom']) {
            const [across, down] = corner.split(' ');
            const at = (start, length, far) =>
                Number(box.getAttribute(start)) + (far ? Number(box.getAttribute(length)) : 0) - size / 2;
            handles.push(handle('rect',
                { class: across === 'left' === (down === 'top') ? 'falling' : 'rising',
                    width: size, height: size, 'data-word-id': state.inspected, 'data-corner': corner },
                'Drag to resize the box', node => {
                    node.setAttribute('x', at('x', 'width', across === 'right'));
                    node.setAttribute('y', at('y', 'height', down === 'bottom'));
                }));
        }
        placeHandles();
    };

    // What is selected is this browser's own, so a click on a row or a marker
    // answers without a round trip.
    const mark = () => {
        const { events } = state.drawing;
        const selected = events.find(e => e.fixation_id === state.selected);
        for (const e of events) {
            const circle = markers.get(e.fixation_id)?.circle;
            circle?.setAttribute('aria-pressed', e === selected);
            circle?.classList.toggle('selected', e === selected);
            circle?.classList.toggle('inspected',
                state.inspected !== null && e.word_id === state.inspected);
        }
        for (const [id, box] of boxes) {
            box.classList.toggle('inspected', id === state.inspected);
            box.classList.toggle('assigned', state.inspected === null && id === selected?.word_id);
        }
        tables.mark(state.selected, state.inspected);
        drawHandles();
        hint();
    };
    const select = (id, show = true) => {
        if (state.selected === id && state.inspected === null) return;
        state.selected = id;
        state.inspected = null;
        mark();
        if (show && state.panel) {
            setPanel('fixations');
            tables.reveal('fixation', id);
        }
        const marker = markers.get(id);
        if (marker) reveal(marker.circle);
    };
    const inspect = (id, show = true) => {
        state.inspected = id;
        mark();
        if (show && state.panel) {
            setPanel('words');
            tables.reveal('word', id);
        }
        reveal(boxes.get(id));
    };

    const hint = () => {
        const { events, words } = state.drawing;
        const draw = state.mode === 'draw';
        const touch = matchMedia('(pointer: coarse)').matches;
        const move = 'Drag a fixation to move it, or the handle beside it to change its duration.';
        let text = 'Click to add a fixation, or hold and drag to set its duration. ' + move;
        if (draw && words.length && !events.length)
            text = 'Click a word to place your first fixation, or hold and drag to set its duration. '
                + 'The arrow keys and Enter draw with the keyboard.';
        else if (!draw && !events.length)
            text = 'Drag a word to move it, or click it to resize its box. Choose Draw to place your first fixation.';
        else if (!draw)
            text = move + (words.length ? ' Drag a word to move it, or click it to resize its box and see its fixations.' : '');
        get('.hint').textContent = `${text} ${touch ? 'Hold and release' : 'Right-click'} for options.`;
    };
    const setMode = value => {
        state.mode = value;
        get('.draw').setAttribute('aria-pressed', value === 'draw');
        get('.edit').setAttribute('aria-pressed', value === 'edit');
        svg.classList.toggle('edit-mode', value === 'edit');
        for (const [id, box] of boxes)
            box.setAttribute('aria-label',
                `${value === 'draw' ? 'Add fixation on word' : 'Select word'} ${id}, ${names.get(id)}`);
        drawHandles();
        hint();
    };
    get('.draw').onclick = () => setMode('draw');
    get('.edit').onclick = () => setMode('edit');
    const showTotal = (ms = 0, extra = 0) => {
        const { events } = state.drawing;
        const count = events.length + extra;
        const total = events.reduce((sum, e) => sum + e.duration_ms, ms);
        get('.summary').textContent = `${count} fixation${count === 1 ? '' : 's'}`
            + (count ? ` · ${total.toLocaleString()} ms` : '');
    };

    const drawWord = w => {
        const box = make('rect', { class: 'word-box', x: w.x, y: w.y, width: w.width, height: w.height,
            rx: 4, tabindex: -1, 'data-word-id': w.word_id, role: 'button',
            'aria-haspopup': 'menu', 'aria-keyshortcuts': 'Shift+F10' });
        box.onkeydown = ev => {
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                if (state.mode === 'edit') inspect(w.word_id);
                else emit({ type: 'add', ...centerOf(w),
                    duration_ms: state.data.default_duration_ms });
            } else if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
                ev.preventDefault();
                const step = (ev.key === 'ArrowRight') !== state.data.right_to_left ? 1 : -1;
                boxes.get(w.word_id + step)?.focus();
            }
        };
        const label = make('text', { class: 'word-label', direction: state.data.right_to_left ? 'rtl' : 'ltr',
            'text-anchor': 'middle', x: w.x + w.width / 2, y: w.y + w.height / 2 }, w.text);
        box.move = ({ x, y, width, height }) => {
            for (const [name, value] of Object.entries({ x, y, width, height }))
                box.setAttribute(name, value);
            label.setAttribute('x', x + width / 2);
            label.setAttribute('y', y + height / 2);
            placeHandles();
        };
        boxes.set(w.word_id, box);
    };
    const drawMarker = (e, index, path) => {
        const { fixation_id: id, order_in_trial: order, x, y } = e;
        const description = `${order}. ${names.get(e.word_id) ?? 'No word'} · ${e.duration_ms} ms`;
        const circle = make('circle', { class: 'fixation', cx: x, cy: y, tabindex: 0,
            r: markerDiameter(e.duration_ms, state.data.marker_size) / 2,
            role: 'button', 'aria-haspopup': 'menu', 'aria-keyshortcuts': 'Shift+F10',
            'aria-label': description, 'data-fixation-id': id });
        const title = document.createElementNS('http://www.w3.org/2000/svg', 'title');
        title.textContent = description;
        circle.append(title);
        const label = make('text', { class: 'order', x, y }, order);
        circle.onkeydown = ev => {
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                select(id);
            } else if (ev.key === 'Delete' || ev.key === 'Backspace') {
                ev.preventDefault();
                emit({ type: 'delete', fixation_id: id });
            }
        };
        const move = place => {
            Object.assign(path.points.getItem(index), place);
            circle.setAttribute('cx', place.x);
            circle.setAttribute('cy', place.y);
            label.setAttribute('x', place.x);
            label.setAttribute('y', place.y);
            placeHandles();
        };
        markers.set(id, { circle, label, event: e, move });
    };
    const draw = () => {
        stop();
        const { data, drawing: { words, events, placed_words } } = state;
        const focused = svg.querySelector(':focus')?.dataset;
        const shown = events.filter(placed);
        svg.replaceChildren();
        handles = [];
        svg.setAttribute('viewBox', `0 0 ${data.canvas_width} ${state.drawing.canvas_height}`);
        svg.style.setProperty('--letter-scale', data.letter_scale);
        resize();
        boxes = new Map();
        markers = new Map();
        // Isolate right-to-left words so they don't pull the duration to the
        // other side of the word in a marker's name.
        names = new Map(words.map(w => [w.word_id, data.right_to_left ? `\u2068${w.text}\u2069` : w.text]));
        words.forEach(drawWord);
        const path = make('polyline', { class: 'path', points: shown.map(e => `${e.x},${e.y}`).join(' ') });
        shown.forEach((e, index) => drawMarker(e, index, path));
        if (!events.some(e => e.fixation_id === state.selected)) state.selected = null;
        if (!boxes.has(state.inspected)) state.inspected = null;
        const top = markers.get(state.selected);
        if (top) svg.append(top.circle, top.label);
        const again = focused?.wordId ? boxes.get(Number(focused.wordId))
            : focused && markers.get(Number(focused.fixationId))?.circle;
        again?.focus({ preventScroll: true });

        const blank = !words.length && !events.length;
        get('.empty').hidden = !blank;
        // Keeps its place, so that the tables stay as tall as the canvas.
        get('.hint').style.visibility = blank ? 'hidden' : '';
        viewport.setAttribute('aria-describedby', blank ? 'authoring-empty' : 'authoring-hint');
        get('.edit').disabled = blank;
        get('.layers').hidden = blank;
        preview.disabled = !shown.length;
        get('[data-edit=reset_words]').hidden = !placed_words;
        get('[data-edit=clear]').hidden = !events.length;
        get('[data-edit=one_per_word]').hidden = !words.length;
        get('[data-edit=one_per_word]').textContent = events.length
            ? 'Reset to one fixation per word' : 'Add one fixation per word';
        get('.no-fixations').hidden = Boolean(events.length);
        get('.no-words').hidden = Boolean(words.length);
        tables.draw(state.drawing);
        // The first word is where the Tab key enters the text.
        boxes.values().next().value?.setAttribute('tabindex', 0);
        if (blank || (state.hadEvents && !events.length)) state.mode = 'draw';
        state.hadEvents = Boolean(events.length);
        setMode(state.mode);
        showTotal();
        mark();
        if (state.selected !== null) tables.reveal('fixation', state.selected);
    };

    let playing = null, timer;
    const stop = () => {
        clearTimeout(timer);
        playing?.remove();
        playing = null;
        svg.classList.remove('replaying');
        preview.textContent = 'Play preview';
    };
    const replay = start => {
        stop();
        const order = [...markers.values()].sort((a, b) => a.event.order_in_trial - b.event.order_in_trial);
        const play = i => {
            playing?.remove();
            if (i === order.length) {
                stop();
                return;
            }
            svg.classList.add('replaying');
            const { circle, label, event } = order[i];
            reveal(circle);
            playing = make('g', { 'pointer-events': 'none', 'aria-hidden': true });
            const dot = circle.cloneNode();
            dot.removeAttribute('tabindex');
            dot.removeAttribute('data-fixation-id');
            dot.setAttribute('class', 'fixation playing');
            playing.append(dot, label.cloneNode(true));
            preview.textContent = `Stop preview (${i + 1}/${order.length})`;
            timer = setTimeout(() => play(i + 1), event.duration_ms);
        };
        play(start === undefined ? 0 : order.findIndex(m => m.event.fixation_id === start));
    };
    preview.onclick = () => playing ? stop() : replay();

    const showPlacement = ({ x, y }) => {
        const group = make('g', { class: 'placement', 'aria-hidden': true });
        const last = state.drawing.events.filter(placed).at(-1);
        if (last) group.append(make('line', { class: 'path', x1: last.x, y1: last.y, x2: x, y2: y }));
        const circle = make('circle', { class: 'fixation selected', cx: x, cy: y });
        group.append(circle, make('text', { class: 'order', x, y }, state.drawing.events.length + 1));
        return { circle, remove: () => group.remove() };
    };
    // What a press picks up: a corner of a word's box, a marker, or a word in
    // Select & move. A finger pans the drawing area from a word, and in Draw
    // from a marker too.
    const pickUp = (target, touch) => {
        const { corner } = target.dataset;
        const editing = state.mode === 'edit';
        const marker = markers.get(Number(target.dataset.fixationId));
        if (marker && (editing || !touch)) {
            const { fixation_id, x, y } = marker.event;
            return {
                x, y, from: { x, y }, at: within(),
                move: place => { marker.move(place); tables.follow('fixation', fixation_id, place); },
                drop: place => {
                    state.selected = fixation_id;
                    emit({ type: 'update', fixation_id, ...place });
                },
            };
        }
        const word = editing && (corner || !touch)
            && state.drawing.words.find(w => w.word_id === Number(target.dataset.wordId));
        if (!word) return null;
        const { word_id, x, y, width, height } = word, from = { x, y, width, height };
        const [across, down] = corner?.split(' ') ?? [], move = within(width, height);
        return {
            from,
            x: x + (across === 'right' ? width : 0), y: y + (down === 'bottom' ? height : 0),
            at: corner ? (x, y) => withEdges(state.drawing, from,
                { [across]: Math.round(x), [down]: Math.round(y) })
                : (x, y) => ({ ...from, ...move(x, y) }),
            move: box => { boxes.get(word_id).move(box); tables.follow('word', word_id, box); },
            drop: box => {
                emit({ type: 'place_word', word_id, ...box });
                inspect(word_id);
            },
        };
    };
    // The fixation whose duration a press sets: the marker's whose handle it is
    // on, or in Draw the one it adds.
    const timedBy = (target, place) => {
        const marker = target.matches('.duration') && markers.get(Number(target.dataset.fixationId));
        if (marker) {
            const { circle, event: { fixation_id, duration_ms } } = marker;
            const radius = circle.getAttribute('r');
            const preview = ms => {
                showTotal((ms ?? duration_ms) - duration_ms);
                tables.follow('fixation', fixation_id, { duration_ms: ms ?? duration_ms });
                placeHandles();
            };
            return {
                handle: true, duration_ms, preview,
                show: () => ({ circle, remove: () => circle.setAttribute('r', radius) }),
                set: ms => emit({ type: 'update', fixation_id, duration_ms: ms }),
            };
        }
        if (state.mode === 'edit') return null;
        return {
            duration_ms: state.data.default_duration_ms,
            show: () => showPlacement(place),
            preview: ms => showTotal(ms ?? 0, Number(ms !== null)),
            set: duration_ms => emit({ type: 'add', ...place, duration_ms }),
        };
    };
    svg.onpointerdown = ev => {
        // A secondary press (including Control-click on macOS) must never start
        // a drag. A primary press that only dismissed a menu is consumed too.
        tapAllowed = ev.isPrimary && ev.button === 0 && !ev.ctrlKey && !menu.dismissedBy(ev);
        if (!tapAllowed) return;
        const target = ev.target, editing = state.mode === 'edit';
        const fixation = Number(target.dataset.fixationId), word = Number(target.dataset.wordId);
        const place = point(ev), timed = timedBy(target, place);
        const item = timed?.handle ? null : pickUp(target, ev.pointerType === 'touch');
        if (editing && !item && !timed && !word) return;
        stop();
        cancelPress = canvasPress({
            down: ev, item, timed, point, popover, size: state.data.marker_size,
            tap: () => {
                if (!editing) emit({ type: 'add', ...place, duration_ms: state.data.default_duration_ms });
                else if (fixation) select(fixation);
                else inspect(word);
            },
            longPress: (x, y, node) => menus.open(x, y, node),
            ended: consumed => {
                cancelPress = null;
                if (consumed) tapAllowed = false;
                refresh();
            },
        });
    };
    // Browsers can start scrolling and cancel the pointer even with
    // touch-action on an SVG circle. A quick swipe in Draw should still pan.
    svg.addEventListener('touchmove', ev => {
        if (ev.cancelable && (!popover.hidden ||
            ev.target.matches('.handle') ||
            (state.mode === 'edit' && ev.target.closest('.fixation'))))
            ev.preventDefault();
    }, { passive: false });
    // A touch release can click the menu that just appeared under the finger.
    // Suppress that synthetic click only for a consumed gesture.
    svg.addEventListener('touchend', ev => {
        if (!tapAllowed && ev.cancelable) ev.preventDefault();
    }, { passive: false });

    const attach = () => {
        const listeners = new AbortController();
        const observer = new ResizeObserver(resize);
        observer.observe(viewport);
        document.addEventListener('click', holdDownload, { capture: true, signal: listeners.signal });
        menus = canvasMenus({
            menu, parentElement, svg, viewport, state, point, select, replay, emit,
            editDuration: id => {
                setPanel('fixations');
                select(id);
                tables.editDuration(id);
            },
            beforeOpen: () => {
                cancelPress?.();
                tapAllowed = false;
                stop();
            },
        });
        return () => {
            cancelPress?.();
            stop();
            listeners.abort();
            observer.disconnect();
            menus.dispose();
            attached = null;
        };
    };
    setPanel(state.panel);

    return component => {
        const { data } = component;
        state.component = component;
        const opened = data.document !== state.data?.document;
        if (opened) {
            cancelPress?.();
            state.pending = [];
            state.number = 0;
            state.selected = state.inspected = null;
            // Opening an existing drawing should let the user pick a marker
            // without adding another visit on top of it.
            state.mode = data.events.length ? 'edit' : 'draw';
            state.zoom = null;
            state.hadEvents = false;
        }
        state.data = data;
        state.number = Math.max(state.number, data.applied);
        state.lastId = Math.max(state.lastId, ...data.events.map(e => e.fixation_id));
        state.pending = state.pending.filter(edit => edit.number > data.applied);
        attached ??= attach();
        refresh();
        // Streamlit cleans up the instance it unmounts, sometimes after the
        // next one has started on the same element.
        return () => { if (state.component === component) attached?.(); };
    };
}

export default function (component) {
    const root = component.parentElement.querySelector('.editor');
    root.receive ??= createEditor(component.parentElement);
    return root.receive(component);
}
