/* The Fixations and Words tables beside the canvas. A row is kept for as long
   as its fixation or word exists, so an answer from the server never takes the
   field someone is typing in. */
function drawingTables({ root, select, inspect, emit }) {
    const get = selector => root.querySelector(selector);
    const isFocused = node => node.getRootNode().activeElement === node;
    const shown = value => value === null ? '' : String(Math.round(value * 10) / 10);
    const scroller = get('.rows');
    let words = [], wordNames = new Map();

    const numberField = (label, commit, min) => {
        const input = document.createElement('input');
        Object.assign(input, { type: 'number', step: 'any', required: true });
        if (min) input.min = min;
        input.ariaLabel = label;
        input.show = value => {
            const typing = isFocused(input) && input.value !== input.saved && input.value !== input.sent;
            input.savedValue = value;
            input.saved = shown(value);
            if (!typing) input.value = input.saved;
            input.sent = null;
        };
        input.onchange = () => {
            if (!input.reportValidity()) {
                input.value = input.saved;
                return;
            }
            input.sent = input.value;
            commit(input.valueAsNumber);
            // An edit that changes nothing, such as one past the edge the word
            // is already at, draws nothing either.
            if (input.sent !== null) input.show(input.savedValue);
        };
        input.onkeydown = ev => {
            if (ev.key !== 'Escape') return;
            input.value = input.saved;
            input.blur();
        };
        return input;
    };
    // A long text has hundreds of words, so a row lists them all only when its
    // field is about to open.
    const wordField = commit => {
        const field = document.createElement('select');
        const fill = () => {
            const value = field.value;
            field.replaceChildren(new Option('No word', ''),
                ...words.map(w => new Option(wordNames.get(w.word_id), w.word_id)));
            field.value = value;
        };
        field.onpointerdown = field.onfocus = fill;
        field.show = word_id => {
            const name = wordNames.get(word_id);
            field.replaceChildren(name ? new Option(name, word_id) : new Option('No word', ''));
            if (isFocused(field)) fill();
        };
        field.onchange = () => commit(field.value ? Number(field.value) : null);
        return field;
    };
    const cell = (row, content, className = '') => {
        const td = row.insertCell();
        td.className = className;
        td.append(content);
        return td;
    };
    const fixationRow = id => {
        const row = document.createElement('tr');
        const update = field => value => emit({ type: 'update', fixation_id: id, [field]: value });
        const fields = {
            order_in_trial: numberField('Order', value => update('order_in_trial')(Math.round(value)), 1),
            word_id: wordField(update('word_id')),
            x: numberField('X', update('x')),
            y: numberField('Y', update('y')),
            duration_ms: numberField('Duration (ms)', update('duration_ms'), 1),
        };
        fields.word_id.ariaLabel = 'Word';
        for (const [name, field] of Object.entries(fields))
            cell(row, field, name);
        const remove = document.createElement('button');
        Object.assign(remove, { type: 'button', className: 'remove', textContent: '✕', title: 'Delete this fixation' });
        remove.onclick = ev => { ev.stopPropagation(); emit({ type: 'delete', fixation_id: id }); };
        cell(row, remove);
        row.onclick = () => select(id);
        row.addEventListener('focusin', () => select(id));
        row.fill = e => {
            for (const [name, field] of Object.entries(fields)) field.show(e[name]);
            row.ariaLabel = `Fixation ${e.order_in_trial}`;
            remove.ariaLabel = `Delete fixation ${e.order_in_trial}`;
        };
        row.fields = fields;
        return row;
    };
    const wordRow = id => {
        const row = document.createElement('tr');
        let word;
        const move = place => emit({ type: 'move_word', word_id: id, x: word.x, y: word.y, ...place });
        const number = cell(row, '', 'number'), text = cell(row, '', 'word');
        const x = numberField('X', value => move({ x: value })), y = numberField('Y', value => move({ y: value }));
        cell(row, x, 'x');
        cell(row, y, 'y');
        const count = cell(row, '', 'number'), total = cell(row, '', 'number');
        row.onclick = () => inspect(id);
        row.addEventListener('focusin', () => inspect(id));
        row.fill = (w, visits) => {
            word = w;
            number.textContent = w.word_id;
            text.textContent = text.title = w.text;
            text.dir = 'auto';
            x.show(w.x);
            y.show(w.y);
            count.textContent = visits.length;
            total.textContent = visits.reduce((sum, e) => sum + e.duration_ms, 0).toLocaleString();
            row.ariaLabel = `Word ${w.word_id}, ${w.text}`;
        };
        row.fields = { x, y };
        return row;
    };
    const table = (body, make) => {
        const rows = new Map();
        return {
            rows,
            draw(items, key, fill) {
                const ids = new Set(items.map(item => item[key]));
                for (const [id, row] of rows)
                    if (!ids.has(id)) {
                        row.remove();
                        rows.delete(id);
                    }
                items.forEach((item, index) => {
                    let row = rows.get(item[key]);
                    if (!row) rows.set(item[key], row = make(item[key]));
                    // Moving a row takes the focus off its field.
                    if (body.rows[index] !== row) {
                        const focused = row.getRootNode().activeElement;
                        body.insertBefore(row, body.rows[index] ?? null);
                        if (focused && row.contains(focused)) focused.focus();
                    }
                    fill(row, item);
                });
            },
        };
    };
    const fixations = table(get('.fixation-table tbody'), fixationRow);
    const wordRows = table(get('.word-table tbody'), wordRow);
    const mark = (rows, current) => {
        for (const [id, row] of rows)
            row.ariaSelected = String(id === current);
    };
    return {
        draw(drawing, names) {
            words = drawing.words;
            wordNames = names;
            fixations.draw(drawing.events, 'fixation_id', (row, e) => row.fill(e));
            const visits = Map.groupBy(drawing.events, e => e.word_id);
            wordRows.draw(words, 'word_id', (row, w) => row.fill(w, visits.get(w.word_id) ?? []));
        },
        mark(selected, inspected) {
            mark(fixations.rows, selected);
            mark(wordRows.rows, inspected);
        },
        // Where a drag has taken a marker or a word, before it is released.
        follow(kind, id, { x, y }) {
            const fields = (kind === 'fixation' ? fixations : wordRows).rows.get(id)?.fields;
            if (!fields) return;
            fields.x.value = shown(x);
            fields.y.value = shown(y);
        },
        // Scroll the table only: scrolling the page would move the canvas.
        reveal(kind, id) {
            const row = (kind === 'fixation' ? fixations : wordRows).rows.get(id);
            if (!row?.offsetParent) return;
            const head = row.closest('table').tHead.offsetHeight;
            const top = row.offsetTop - head, bottom = row.offsetTop + row.offsetHeight;
            if (top < scroller.scrollTop) scroller.scrollTop = top;
            else if (bottom > scroller.scrollTop + scroller.clientHeight)
                scroller.scrollTop = bottom - scroller.clientHeight;
        },
        editDuration(id) {
            const field = fixations.rows.get(id)?.fields.duration_ms;
            field?.focus();
            field?.select();
        },
    };
}
