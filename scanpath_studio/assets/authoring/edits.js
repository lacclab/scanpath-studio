/* What an edit does to the drawing, as `authoring.edit_drawing` does it on the
   server. The canvas shows an edit at once and the server's answer replaces it,
   so the two have to agree. Fields stay in the server's order, so that an answer
   that changes nothing compares equal and redraws nothing. */
const wordAt = (words, x, y) =>
    words.find(w => w.x <= x && x < w.x + w.width && w.y <= y && y < w.y + w.height)?.word_id ?? null;

const markerDiameter = (ms, { duration: [lo, hi], diameter: [small, large] }) => {
    const root = Math.sqrt(Math.min(hi, Math.max(lo, ms)));
    const ratio = (root - Math.sqrt(lo)) / (Math.sqrt(hi) - Math.sqrt(lo));
    return small + ratio * (large - small);
};

/* Kept on the canvas: a marker or a word dropped outside it could not be
   picked up again. */
const onCanvas = ({ canvas_width, canvas_height }, { x, y }, width = 0, height = 0) => ({
    x: Math.min(Math.max(x, 0), Math.max(0, canvas_width - width)),
    y: Math.min(Math.max(y, 0), Math.max(0, canvas_height - height)),
});

const placed = e => e.x !== null && e.y !== null;

function applyEdit(drawing, edit) {
    const { words } = drawing;
    let { events } = drawing;
    const renumber = rows => rows.map((e, i) => ({ ...e, order_in_trial: i + 1 }));
    if (edit.type === 'add') {
        const next = key => Math.max(0, ...events.map(e => e[key])) + 1;
        events = [...events, {
            fixation_id: next('fixation_id'), order_in_trial: next('order_in_trial'),
            word_id: wordAt(words, edit.x, edit.y), x: edit.x, y: edit.y, duration_ms: edit.duration_ms,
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
    } else if (edit.type === 'move_word') {
        const after = words.map(w => w.word_id === edit.word_id
            ? { ...w, ...onCanvas(drawing, edit, w.width, w.height) } : w);
        // A fixation given to a word by hand stays with it.
        events = events.map(e => placed(e) && e.word_id === wordAt(words, e.x, e.y)
            ? { ...e, word_id: wordAt(after, e.x, e.y) } : e);
        return { ...drawing, words: after, events, moved_words: true };
    }
    return { ...drawing, events };
}
