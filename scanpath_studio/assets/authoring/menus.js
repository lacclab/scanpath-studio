/* Drawing shortcuts. The editor owns the edits and preview. The shared
   Scanpath menu owns keyboard navigation, clipboard and positioning. */
function canvasMenus({
    menu, parentElement, svg, viewport, state, point,
    select, editDuration, replay, emit, beforeOpen,
}) {
    const layers = parentElement.querySelector('.layers');
    let close;
    const show = (x, y, returnFocus, title, items) => {
        beforeOpen();
        close = menu.show({
            x, y, title, items, returnFocus, themeFrom: parentElement,
            trigger: returnFocus === layers ? layers : null,
            onPick: run => run(),
        });
        return true;
    };
    // Display choices belong to this canvas, like zoom. Nothing in the
    // drawing or the saved figure changes when you hide a layer.
    const layerItems = () => {
        const { events, words } = state.drawing;
        const items = [];
        const layer = (label, name) => items.push({
            label, checked: !svg.classList.contains(name),
            action: () => svg.classList.toggle(name),
        });
        if (events.length > 1) layer('Saccades', 'hide-saccades');
        if (events.length) layer('Fixation numbers', 'hide-numbers');
        if (words.length) layer('Word boxes', 'hide-boxes');
        return items;
    };
    layers.onclick = () => {
        if (layers.getAttribute('aria-expanded') === 'true') return close();
        const { left, bottom } = layers.getBoundingClientRect();
        show(left, bottom, layers, 'Show', layerItems());
    };

    const open = (clientX, clientY, target, keyboard = false) => {
        const { events, words } = state.drawing;
        const selected = events.find(e => e.fixation_id === state.selected);
        const items = [];
        const add = (label, action) => items.push({ label, action });
        const copy = text => menu.copy(text, clientX, clientY);
        const pos = point({ clientX, clientY });
        // The handle beside a marker is the marker's.
        const id = Number(target.dataset.fixationId);
        const marker = id ? svg.querySelector(`.fixation[data-fixation-id="${id}"]`) : null;
        const fixation = marker && events.find(e => e.fixation_id === id);
        const word = target === viewport ? null
            : words.find(w => w.word_id === wordAt(words, pos.x, pos.y));
        const place = () => emit({ type: 'add', ...pos, duration_ms: state.data.default_duration_ms });
        let title;
        if (fixation) {
            title = `Fixation ${fixation.order_in_trial} · ${fixation.duration_ms} ms`;
            if (selected !== fixation)
                add('Select fixation', () => select(id));
            add('Edit duration…', () => editDuration(id));
            add('Copy fixation values', () => {
                const values = [fixation.order_in_trial, fixation.x, fixation.y, fixation.duration_ms];
                copy(`${state.data.menu_copy_header}\n${values.join('\t')}\n`);
            });
            add('Replay from this fixation', () => replay(id));
            items.push('-');
            add('Delete fixation', () => emit({ type: 'delete', fixation_id: id }));
        } else if (word) {
            title = `Word “${word.text}”`;
            const word_id = word.word_id;
            add('Add fixation here', place);
            if (selected && selected.word_id !== word_id)
                add(`Assign fixation ${selected.order_in_trial} to this word`,
                    () => emit({ type: 'update', fixation_id: selected.fixation_id, word_id }));
            const visits = events.filter(e => e.word_id === word_id);
            if (visits.length) {
                const next = visits[(visits.indexOf(selected) + 1) % visits.length];
                add(visits.length === 1 ? 'Select its fixation'
                    : `Select next visit (fixation ${next.order_in_trial})`,
                    () => select(next.fixation_id));
            }
            add('Copy word', () => copy(word.text));
        } else {
            title = 'Drawing area';
            // The viewport itself has no pointed location when focused by Tab.
            if (!keyboard && target !== viewport) {
                add('Add fixation here', place);
                if (selected) add(`Move fixation ${selected.order_in_trial} here`,
                    () => emit({ type: 'update', fixation_id: selected.fixation_id, ...pos }));
            }
            if (events.some(placed)) add('Play preview', () => replay());
            const fit = parentElement.querySelector('[data-zoom="fit"]');
            if (fit.getAttribute('aria-pressed') !== 'true')
                add('Reset zoom', () => fit.click());
            const options = layerItems();
            if (options.length) {
                if (items.length) items.push('-');
                items.push({ header: 'Show' }, ...options);
            }
        }
        if (!items.length) return false;
        return show(clientX, clientY, marker || target.closest('.word-box') || viewport, title, items);
    };
    // A still touch opens a menu on release when the same hold could also
    // time or move a fixation. The other targets use the shared menu.
    const timedPress = target => svg.contains(target) &&
        (!svg.classList.contains('edit-mode') || target.closest('.fixation'));
    viewport.oncontextmenu = ev => {
        ev.preventDefault();
        ev.stopPropagation();
        if (ev.pointerType === 'touch' && timedPress(ev.target)) return;
        if (!menu.justLongPressed()) open(ev.clientX, ev.clientY, ev.target);
    };
    viewport.onkeydown = ev => {
        if (ev.key !== 'ContextMenu' && !(ev.shiftKey && ev.key === 'F10')) return;
        ev.preventDefault();
        ev.stopPropagation();
        const r = ev.target.getBoundingClientRect();
        open(r.left + r.width / 2, r.top + r.height / 2, ev.target, true);
    };
    viewport.onscroll = () => close?.();
    const stopListening = menu.longPress(svg, (x, y, target) =>
        !timedPress(target) && open(x, y, target));
    return {
        open,
        dispose() {
            stopListening();
            close?.();
        },
    };
}
