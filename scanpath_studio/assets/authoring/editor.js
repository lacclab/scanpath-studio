/* The drawing canvas and its tables. An edit shows at once: `state.drawing` is
   the server's last answer (`state.data`) with the edits it has not answered yet
   applied on top. They are sent again with each new one until an answer covers
   them, so a second drag never waits for the first and none is lost. */
function createEditor(parentElement) {
    const get = selector => parentElement.querySelector(selector);
    const root = get('.editor'), svg = get('.authoring-canvas'), viewport = get('.viewport');
    const preview = get('.preview'), popover = get('.duration-popover');
    const state = {
        data: null, drawing: null, component: null, pending: [], number: 0,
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
    const round = value => Math.round(value * 10) / 10;
    const point = e => {
        const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
        return { x: round(p.x), y: round(p.y) };
    };
    const within = (...size) => (x, y) => onCanvas(state.data, { x: round(x), y: round(y) }, ...size);

    const refresh = () => {
        // A press holds on to what it picked up. Draw the answer after it.
        if (cancelPress) return;
        const { words, events, moved_words, canvas_width, canvas_height } = state.data;
        state.drawing = state.pending.reduce(applyEdit,
            { words, events, moved_words, canvas_width, canvas_height });
        const next = JSON.stringify([state.data.document, state.drawing]);
        if (next !== drawn) {
            drawn = next;
            draw();
        }
        syncDownload();
    };
    const emit = edit => {
        edit = { ...edit, number: ++state.number };
        if (edit.type === 'add')
            state.selected = Math.max(0, ...state.drawing.events.map(e => e.fixation_id)) + 1;
        if (edit.type === 'add' || edit.type === 'update') state.inspected = null;
        state.pending.push(edit);
        state.component.setStateValue('edits', { document: state.data.document, edits: state.pending });
        refresh();
    };

    // The download button asks for the draft of the run that drew it. The note
    // drawn right after it names the revision both were drawn for: a click
    // before that matches the canvas is kept, and made once it does and every
    // edit is in. A click kept for long is dropped, so it can't save a file
    // after the user has moved on.
    const DOWNLOAD = '[class*="st-key-author_download_"]';
    let downloadHeld = null;
    const downloadReady = () => !state.pending.length
        && [...document.querySelectorAll('[class*="st-key-author_draft_r"]')].some(note =>
            note.classList.contains('st-key-author_draft_r' + state.data.revision));
    const holdDownload = ev => {
        if (!ev.target.closest?.(DOWNLOAD) || downloadReady()) return;
        ev.preventDefault();
        ev.stopPropagation();
        downloadHeld = performance.now();
    };
    const syncDownload = () => {
        if (!downloadHeld || !downloadReady()) return;
        const recent = performance.now() - downloadHeld < 10000;
        downloadHeld = null;
        if (recent) document.querySelector(DOWNLOAD + ' button')?.click();
    };

    const zoomButtons = [...parentElement.querySelectorAll('.zoom button')];
    const resize = () => {
        const { canvas_width: width, canvas_height: height, letter_scale, right_to_left } = state.data;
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
            get(`.${tab.dataset.table}-panel`).hidden = !active;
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
    get('.reset-words').onclick = () => emit({ type: 'reset_words' });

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
        let text = 'Click to add a fixation. Drag one to move it.';
        if (draw && words.length && !events.length)
            text = 'Click a word to place your first fixation. Use the arrow keys and Enter to draw with the keyboard.';
        else if (!draw && !events.length)
            text = 'Drag a word to move it. Choose Draw to place your first fixation.';
        else if (!draw)
            text = words.length ? 'Drag a fixation or a word to move it. Click a word to see its fixations.'
                : 'Drag a fixation to move it.';
        get('.hint').textContent = text;
        const options = matchMedia('(pointer: coarse)').matches
            ? 'Hold and release for options.' : 'Right-click for options.';
        get('.shortcuts').textContent = draw
            ? 'Hold until the duration appears, then drag to set it. ' + options : options;
    };
    const setMode = value => {
        state.mode = value;
        get('.draw').setAttribute('aria-pressed', value === 'draw');
        get('.edit').setAttribute('aria-pressed', value === 'edit');
        svg.classList.toggle('edit-mode', value === 'edit');
        for (const [id, box] of boxes)
            box.setAttribute('aria-label',
                `${value === 'draw' ? 'Add fixation on word' : 'Select word'} ${id}, ${names.get(id)}`);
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
                else emit({ type: 'add', x: w.x + w.width / 2, y: w.y + w.height / 2,
                    duration_ms: state.data.default_duration_ms });
            } else if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
                ev.preventDefault();
                const step = (ev.key === 'ArrowRight') !== state.data.right_to_left ? 1 : -1;
                boxes.get(w.word_id + step)?.focus();
            }
        };
        const label = make('text', { class: 'word-label', direction: state.data.right_to_left ? 'rtl' : 'ltr',
            'text-anchor': 'middle', x: w.x + w.width / 2, y: w.y + w.height / 2 }, w.text);
        box.move = ({ x, y }) => {
            box.setAttribute('x', x);
            box.setAttribute('y', y);
            label.setAttribute('x', x + w.width / 2);
            label.setAttribute('y', y + w.height / 2);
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
        };
        markers.set(id, { circle, label, event: e, move });
    };
    const draw = () => {
        stop();
        const { data, drawing: { words, events, moved_words } } = state;
        const focused = svg.querySelector(':focus')?.dataset;
        const shown = events.filter(placed);
        svg.replaceChildren();
        svg.setAttribute('viewBox', `0 0 ${data.canvas_width} ${data.canvas_height}`);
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
        get('.tips').hidden = blank;
        viewport.setAttribute('aria-describedby', blank ? 'authoring-empty' : 'authoring-hint');
        get('.edit').disabled = blank;
        get('.layers').hidden = blank;
        preview.disabled = !shown.length;
        get('.reset-words').hidden = !moved_words;
        get('.no-fixations').hidden = Boolean(events.length);
        get('.no-words').hidden = Boolean(words.length);
        tables.draw(state.drawing, new Map(words.map(w => [w.word_id, `${w.word_id}. ${names.get(w.word_id)}`])));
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
    // What a press picks up: a marker, or a word in Select & move. A finger
    // pans the drawing area from a word, and in Draw from a marker too.
    const pickUp = (target, touch) => {
        const marker = markers.get(Number(target.dataset.fixationId));
        const editing = state.mode === 'edit';
        if (marker && (editing || !touch)) {
            const { fixation_id, x, y } = marker.event;
            return {
                x, y, within: within(),
                move: place => { marker.move(place); tables.follow('fixation', fixation_id, place); },
                drop: place => {
                    state.selected = fixation_id;
                    emit({ type: 'update', fixation_id, ...place });
                },
            };
        }
        const word = editing && !touch
            && state.drawing.words.find(w => w.word_id === Number(target.dataset.wordId));
        if (!word) return null;
        const { word_id, x, y, width, height } = word;
        return {
            x, y, within: within(width, height),
            move: place => { boxes.get(word_id).move(place); tables.follow('word', word_id, place); },
            drop: place => {
                emit({ type: 'move_word', word_id, ...place });
                inspect(word_id);
            },
        };
    };
    svg.onpointerdown = ev => {
        // A secondary press (including Control-click on macOS) must never start
        // a drag. A primary press that only dismissed a menu is consumed too.
        tapAllowed = ev.isPrimary && ev.button === 0 && !ev.ctrlKey && !menu.dismissedBy(ev);
        if (!tapAllowed) return;
        const target = ev.target, editing = state.mode === 'edit';
        const fixation = Number(target.dataset.fixationId), word = Number(target.dataset.wordId);
        const item = pickUp(target, ev.pointerType === 'touch');
        const place = { ...point(ev), duration_ms: state.data.default_duration_ms };
        const add = duration_ms => emit({ type: 'add', x: place.x, y: place.y, duration_ms });
        if (editing && !item && !word) return;
        stop();
        cancelPress = canvasPress({
            down: ev, item, point, popover, showPlacement, size: state.data.marker_size,
            placement: editing ? null : { ...place, add },
            tap: () => {
                if (!editing) add(place.duration_ms);
                else if (fixation) select(fixation);
                else inspect(word);
            },
            longPress: (x, y, node) => menus.open(x, y, node),
            previewDuration: ms => showTotal(ms ?? 0, Number(ms !== null)),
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
        const downloadWatch = new MutationObserver(syncDownload);
        downloadWatch.observe(document.body, {
            subtree: true, childList: true, attributes: true, attributeFilter: ['class'],
        });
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
            downloadWatch.disconnect();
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
