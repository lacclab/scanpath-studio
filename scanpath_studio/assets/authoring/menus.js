/* Drawing shortcuts. The editor owns the edits and preview. The shared
   Scanpath menu owns keyboard navigation, clipboard and positioning. */
function canvasMenus({
    menu, parentElement, svg, viewport, data, selected, point, wordAt,
    select, editDuration, retarget, replay, emit, beforeOpen, ready,
}) {
    const { events, words } = data;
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
    layers.hidden = !events.length && !words.length;
    layers.onclick = () => {
        if (layers.getAttribute('aria-expanded') === 'true') return close();
        const { left, bottom } = layers.getBoundingClientRect();
        show(left, bottom, layers, 'Show', layerItems());
    };

    const open = (clientX, clientY, target, keyboard = false) => {
        // As in the fields below the canvas, don't send the last known
        // selection or coordinates while another edit is being applied.
        const editable = data.editable && ready();
        const items = [];
        const add = (label, action) => items.push({ label, action });
        const copy = text => menu.copy(text, clientX, clientY);
        const pos = point({ clientX, clientY });
        const marker = target.closest('.fixation');
        const index = marker ? events.findIndex(e =>
            e.fixation_id === Number(marker.dataset.fixationId)) : -1;
        const word = target === viewport ? null : wordAt(pos);
        let title;
        if (index >= 0) {
            const e = events[index];
            const id = e.fixation_id;
            title = `Fixation ${e.order_in_trial} · ${e.duration_ms} ms`;
            if (editable) {
                if (selected?.fixation_id !== id)
                    add('Select fixation', () => select(id));
                add('Edit duration…', () => editDuration(id));
            }
            add('Copy fixation values', () => {
                const values = [e.order_in_trial, e.x, e.y, e.duration_ms];
                copy(`${data.menu_copy_header}\n${values.join('\t')}\n`);
            });
            add('Replay from this fixation', () => replay(index));
            if (editable) {
                items.push('-');
                add('Delete fixation', () => emit({ type: 'delete', fixation_id: id }));
            }
        } else if (word) {
            title = `Word “${word.text}”`;
            if (editable) {
                const word_id = word.word_id;
                add('Add fixation here', () => emit({ type: 'add', ...pos, word_id }));
                if (selected && selected.word_id !== word_id)
                    add(`Set as target of fixation ${selected.order_in_trial}`, () => retarget(word_id));
                const visits = events.filter(e => e.word_id === word_id);
                if (visits.length) {
                    const current = visits.indexOf(selected);
                    const next = visits[(current + 1) % visits.length];
                    add(visits.length === 1 ? 'Select its fixation'
                        : `Select next visit (fixation ${next.order_in_trial})`,
                        () => select(next.fixation_id));
                }
            }
            add('Copy word', () => copy(word.text));
        } else {
            title = 'Drawing area';
            // The viewport itself has no pointed location when focused by Tab.
            if (editable && !keyboard && target !== viewport) {
                add('Add fixation here', () => emit({ type: 'add', ...pos, word_id: null }));
                if (selected) add(`Move fixation ${selected.order_in_trial} here`,
                    () => emit({ type: 'move', fixation_id: selected.fixation_id, ...pos }));
            }
            if (events.length) add('Play preview', () => replay(0));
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
    // A still touch opens a menu on release when the same hold could
    // also start a duration drag. The other targets use the shared menu.
    const timedPress = target => data.editable && svg.contains(target) &&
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
