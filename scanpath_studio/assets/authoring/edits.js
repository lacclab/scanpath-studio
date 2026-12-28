/* What an edit does to the drawing, as `authoring.edit_drawing` does it on the
   server. The canvas shows an edit at once and the server's answer replaces it,
   so the two have to agree. Undo, redo and `reset_words` need what only the
   server has, so they show once it answers. Fields stay in the server's order, so that an answer
   that changes nothing compares equal and redraws nothing. */
const wordAt = (words, x, y) =>
    words.find(w => w.x <= x && x < w.x + w.width && w.y <= y && y < w.y + w.height)?.word_id ?? null;

const markerDiameter = (ms, { duration: [lo, hi], diameter: [small, large] }) => {
    const root = Math.sqrt(Math.min(hi, Math.max(lo, ms)));
    const ratio = (root - Math.sqrt(lo)) / (Math.sqrt(hi) - Math.sqrt(lo));
    return small + ratio * (large - small);
};

const clamp = (value, low, high) => Math.min(Math.max(value, low), Math.max(low, high));
const tenth = value => Math.round(value * 10) / 10;

/* Kept on the canvas: a marker or a word dropped outside it could not be
   picked up again. */
const onCanvas = ({ canvas_width, canvas_height }, { x, y }, width = 0, height = 0) =>
    ({ x: clamp(x, 0, canvas_width - width), y: clamp(y, 0, canvas_height - height) });

const boxOnCanvas = (drawing, { x, y, width, height }) => {
    width = clamp(width, drawing.min_word_size, drawing.canvas_width);
    height = clamp(height, drawing.min_word_size, drawing.canvas_height);
    return { ...onCanvas(drawing, { x, y }, width, height), width, height };
};

/* The box with some of its edges moved. The others stay where they are, so an
   edge stops before it reaches the opposite one. */
const withEdges = ({ canvas_width, canvas_height, min_word_size: least }, box, edges) => {
    let { x: left, y: top } = box, right = left + box.width, bottom = top + box.height;
    if ('left' in edges) left = clamp(edges.left, 0, right - least);
    if ('right' in edges) right = clamp(edges.right, left + least, canvas_width);
    if ('top' in edges) top = clamp(edges.top, 0, bottom - least);
    if ('bottom' in edges) bottom = clamp(edges.bottom, top + least, canvas_height);
    return { x: tenth(left), y: tenth(top), width: tenth(right - left), height: tenth(bottom - top) };
};

/* Positions set on the canvas are whole pixels. One typed in a table keeps its
   decimals. */
const centerOf = ({ x, y, width, height }) =>
    ({ x: Math.round(x + width / 2), y: Math.round(y + height / 2) });

const newFixation = (id, word_id, x, y, duration_ms) =>
    ({ fixation_id: id, order_in_trial: id, word_id, x, y, duration_ms });

const placed = e => e.x !== null && e.y !== null;

function applyEdit(drawing, edit) {
    const { words } = drawing;
    let { events } = drawing;
    const renumber = rows => rows.map((e, i) => ({ ...e, order_in_trial: i + 1 }));
    if (edit.type === 'add') {
        events = [...events, {
            ...newFixation(edit.fixation_id, wordAt(words, edit.x, edit.y), edit.x, edit.y, edit.duration_ms),
            order_in_trial: Math.max(0, ...events.map(e => e.order_in_trial)) + 1,
        }];
    } else if (edit.type === 'delete') {
        events = renumber(events.filter(e => e.fixation_id !== edit.fixation_id));
    } else if (edit.type === 'update') {
        const index = events.findIndex(e => e.fixation_id === edit.fixation_id);
        if (index < 0) return drawing;
        const { type, number, order_in_trial, ...fields } = edit;
        const row = { ...events[index], ...fields };
        if (('x' in edit || 'y' in edit) && !('word_id' in edit) && placed(row))
            row.word_id = wordAt(words, row.x, row.y);
        events = events.with(index, row);
        if (order_in_trial) {
            events.splice(index, 1);
            events.splice(order_in_trial - 1, 0, row);
            events = renumber(events);
        }
    } else if (edit.type === 'clear') {
        events = [];
    } else if (edit.type === 'one_per_word') {
        events = words.map((w, i) => newFixation(i + 1, w.word_id,
            centerOf(w).x, centerOf(w).y, drawing.default_duration_ms));
    } else if (edit.type === 'place_word') {
        const after = words.map(w => w.word_id === edit.word_id
            ? { ...w, ...boxOnCanvas(drawing, edit) } : w);
        // A fixation given to a word by hand stays with it.
        events = events.map(e => placed(e) && e.word_id === wordAt(words, e.x, e.y)
            ? { ...e, word_id: wordAt(after, e.x, e.y) } : e);
        const bottom = Math.max(...after.map(w => w.y + w.height));
        const canvas_height = Math.max(drawing.min_canvas_height, Math.trunc(bottom + drawing.margin));
        return { ...drawing, words: after, events, placed_words: true, canvas_height };
    }
    return { ...drawing, events };
}
