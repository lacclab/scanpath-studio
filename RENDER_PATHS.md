# Which viz settings apply in which render path

Part of the contributor map in [`AGENTS.md`](AGENTS.md), kept in its own file
because it is needed only when a figure option or a builder's parameters change.
Update its notes in the same PR as such a change; `tests/test_mode_parity.py`
checks the code side.

The scanpath rail (`controls.render_plot_controls`) is **one** control set
feeding **three** figure builders, picked by the Animation and Compare trials switches (`single_animate` / `single_compare_toggle`, resolved in `tabs.py`):

| mode | builder | thread |
| --- | --- | --- |
| static, single reading | `plots.make_scanpath_figure` | `rail_settings.build_figure_settings` → `_cached_scanpath_figure` |
| **Animate** | `plots.make_scanpath_animation` | `tabs._build_and_render_animation` |
| **Compare** | `plots.make_comparison_figure` (each reading a `Track` with its `SideStyle`, placed by `_overlay_comparison`, `_split_comparison` or, on reading-chart axes, `_chart_comparison`) | `tabs._render_comparison_figure` |
| **Animate + Compare** | `make_scanpath_animation(fixations_b=…)` — the co-animation | same as Animate |

## Which views each option changes

Each field's `views` in `figure_fields.FIELDS` is the one statement of which of
the four views (single plot, single replay, Compare, Compare + Animate) a figure
option changes; nothing here repeats it. The docs build turns it into the
[figure options reference](https://lacclab.github.io/scanpath-studio/api/#figure-options)
(`docs_support.option_views_reference` gathers the options that skip a view,
`figure_options_reference` names the views row by row), and
`figure_fields.drawn_in` gives the compact Share snippets the same answer. The
rail's gates are set per control (`controls._mode_gate` greys a control in a
mode that does not use it): change a control's gate in the same PR as its
field's views.

## Notes by setting

How the app's controls (by `viz_settings` name) reach the builders, beyond the
views above. A setting that is not a figure option says where it applies.

| setting (`viz_settings` name) | notes |
| --- | --- |
| `word_box_*` (colour, line / fill opacity) | Compare outlines each reading's boxes in its own `cmp{idx}_word_box_color` (its scanpath colour by default); each style can also override the fill and opacities |
| `show_fix` | Hiding fixation markers also hides their indices and highlights. Saccades keep their recorded timing in the replay. A replay can also show timestamped raw gaze alone. |
| `saccade_arrow_position` | At *End* every builder sets the arrowheads back from the landing fixation by half that marker's size plus its outline (`plots._EndArrows`, Plotly's marker standoff, in px), so they touch a round marker at any zoom, and a diamond, triangle or heart only roughly; with fixations hidden the tip is on the saccade's end point. In a replay the radius is the marker's full size, not its growing or current-fixation size. |
| `show_saccade_arrows`, `saccade_arrow_size`, `saccade_opacity` | One figure-wide value in Compare. A reading chart on any axes can connect visible fixations in order, with markers on or off; a fixation with no value on an axis is left out, and the line joins its neighbours. It draws the line with the uniform line colour, dash, width and opacity. Arrows and saccade classes apply to screen coordinates. |
| `legend_layout` | Animate and Compare have no saccade-type legend to place. `plots.apply_legend_layout`; one `legend_<kind>=SPOT[,ARR][,SIZE]` link param per moved legend, `render --legend` |
| Global fixation index color, marker color, opacity and hollow markers, saccade color / style / width | Compare and the co-animation use the per-scanpath `cmp{idx}_*` styles; fixation indices use each scanpath's fixation color |
| `marker_size_range` | A/B controls set each scanpath's range. A style without a range inherits the figure-wide value. |
| `color_by`, `fixation_colorscale`, `fixation_color_range` | Compare colours the fill and makes the scanpath colour the outline; a range is present only when explicit (absent = scale to the data, A+B together) |
| `fixation_symbol` | Glyph shapes (♥) are drawn as text by `plots._glyph_scatter_traces` in every builder |
| `marker_size_scale`, `marker_duration_range`, `show_duration_size_legend` | Relative sizing uses the visible durations of both readings together. Each side keeps its own pixel range. The size key is off by default. In Compare it can be shown when these ranges match. |
| `fixation_index_range` | All three builders. Sliced in `tabs._slice_fix_range`; Compare's B has its own window (`single_compare_fix_range`). The window also limits a saccades-only or fixation-based heatmap view |
| `fixation_flags` (short / long / out-of-bounds / near a blink / flagged / tagged) | Compare applies each scanpath's own (B: `cmp1_fixclass_*`) |
| `illustration_label` / `illustration_text` | All three builders. An authored drawing on either side of a comparison qualifies for the automatic label |
| drift correction (`align_algorithm`) | All three builders. Experimental; `tabs._drift_corrected` runs once above the mode split; "Off" returns the same frame object |
| drift connectors (`align_connectors`) | Static figure only (`show_connectors`): only it has the original→corrected layer |
| `fixation_snap_to_line` / `_position`, Arc saccades | The linear-reading schematic |
| `saccade_source` (Derived / Recorded) | Static figure and Compare (`plots._recorded_saccades`); the replay draws the derived saccades, which it reveals one per fixation pair. Recorded lines follow Snap to line and drift correction through the fixations they join; fixations without the recorded columns draw the derived ones (the API warns) |
| saccade colour by type, `saccade_types` | Reading-class colouring is static-only; Compare filters classes per scanpath |
| heatmap (`show_heatmap`, metric / norm / colour scale / range / opacity) | Compare shows word boxes with a scale shared by A and B. Word counts and dwell use recorded word assignments when mapped, and box geometry otherwise. Logarithmic legends label the original units. |
| raw gaze (`show_raw_gaze`, `raw_gaze_color_mode`, size / opacity, `show_raw_gaze_legend`) | Animate shows the current point, a timed trail, or full history. One reading's samples follow `raw_gaze_color_mode` (time or one colour), in the static figure and the replay. Compare and co-replay use each reading's own colour. The legend entry follows `show_raw_gaze_legend` for one reading and `show_legend` for two; a replay draws it as a swatch outside the animated traces, so a blink cannot drop it. |
| `gaze_history`, `gaze_trail_ms`, `gaze_hold`, `gaze_fade` | Animate and co-animation. Hold applies to the current point, length to the trail, and fading to either history. HTML and movie exports honour the selected display. |
| stimulus image (`stimulus_image*`, opacity / offset / scale) | Split layouts get one image per panel |
| `highlight_column`, `highlight_tags`, `highlight_text_color`, `text_color` | *Mark text* and *Underline* need visible labels. Underlines follow individual words and redaction blocks in the text color. *Mark border* outlines the selected stimulus even with labels and ordinary word boxes hidden. Split panels each draw their own span. A co-replay draws A for Both or A, and B for B. |
| `selected_fixations`, `selected_words` and their style | Static figure only. On screen the app draws the same marks over the figure in the browser (`data_panel._LINK_JS`); Export builds the figure with them (`tabs._exported_static_figure`), unless *Include the selection* is off. |
| `redact_text` | `plots.redact_word_text` masks the words at each builder's entry; the blocks take the text / highlight colour |
| `word_hover_measure` | The measure appears when the word hover includes it. |
| colour bars (`{fixation,heatmap,raw_gaze}_colorbar_*`) | Through `plots._colorbar_dict` |
| `x_field` / `y_field` | Index and elapsed-time presets set these same two fields. Saccades join the fixations in reading order on any chart; on a position chart, elapsed seconds show fixation durations. Sample charts can show position, timestamp, sample number, pupil area, pupil diameter and the number of the word whose box the sample falls in (`word_id`); fixations without a Word ID are put on words the same way. Static comparisons overlay both readings on one pair of axes or use paired panels with shared numeric ranges, with a separate elapsed-time origin per reading; across screens of different sizes only an axis in screen pixels refuses the overlay. Animation uses screen `x` / `y` |
| `reverse_x_axis` / `reverse_y_axis` | Chart axes only: each flips its axis from the usual direction (screen Y already runs top to bottom). The screen view and the replay keep the stimulus as shown |
| `x_axis_title`, `y_axis_title`, `y_axis_title_position`, `{x,y}_tick_step`, `{x,y}_tick_suffix`, `chart_{x,y}_range` | Axes → Titles and ticks. Chart axes only (static and Compare): `plots._style_chart_axes` hands them to `axis_style.style_axes` after the builder titles and ranges the axes, so each default leaves the builder's own. A title is `None` (the field's name) or `""` (hidden); the rail keeps the typed text and a show switch (`global_show_{x,y}_axis_title`), which a link and the settings file carry too. *Above* draws the y title as an annotation over each panel's tick labels, raised over a split comparison's panel names. A step or range is absent while Auto |
| `font_color` | Axes → Titles and ticks (live on every view). The layout font colour in `plots._figure_font` (every builder), written only when it differs from the white template's own, or light on a dark `background_color` while it is unset; legends and the size and highlight keys take it through `plots._legend_text_color`, black while none is written, and the panel behind a legend follows it (`plots._legend_panel`) |
| `fixation_outline_width` / `_color` | A zero width disables the color. Hollow marks and A/B metric or category outlines supply their own rings. |
| `show_compare_legend`, `compare_stimulus` | Widgets in `tabs.py` (⚙ Compare options) |
| `anim_autoplay`, replay grid step / max frames, `playback_speed` | Widgets in `tabs.py` (⚙ Playback) |
| `highlight_current_word` | Playback → Current gaze → Word. Follow each reading's assigned word on the visible stimulus from onset up to the end of its fixation. Hidden labels and redaction suppress the outline. Movie frames sample the same intervals. |
| `grow_fixations`, `fade_fixations`, `grow_start`, `fade_opacity` | ⚙ Playback. The trail's and the flag highlights' marker size and opacity and the numbers' colour per frame (`replay_frames`); fading also dims the saccade line and arrowheads as a whole. A glyph shape (♥) neither grows nor fades, and numbers in a CSS-named colour don't fade |
| `x_range`, `y_range` | Figure → Screen & framing → Axis range. Each replaces that screen axis's range in `plots.compute_axis_ranges` (static, replay, overlay and each split panel), over Crop to data; chart axes ignore them. Absent while the axis is Auto, as the colour ranges are |
| `trail_fixations`, `trail_length` | ⚙ Playback → Earlier fixations → Trail. Each frame hides the fixations older than the trail, with their numbers, flag highlights, saccades and arrowheads (`replay_frames.at_time` and its browser copy); markers are hidden, not restyled, so a glyph shape and a saccades-only replay keep a trail too |
| `gaze_spotlight`, `spotlight_size`, `spotlight_shade` | ⚙ Playback → Current gaze → Spotlight. One filled trace over the stimulus and under the scanpaths, its hole moved per frame (`replay_frames._shade_around` and its browser copy). A reading whose samples play is followed by them, else by its fixations; the word boxes go under the traces (`layer="between"`) so the shade covers them |
| `estimate_onsets` | ⚙ Playback → Start times, or the prompt above the figure. Off, a replay of fixations without a recorded onset raises `plots.MissingOnsetsError`; the app shows the static figure and asks |
| `fixation_gap_ms` | ⚙ Playback → Start times → Gap (ms). Only onsets the data does not record move (`measures.reading_clock`); a recorded replay is the same at any value |
| `canvas_b`, `stimulus_image_b*` | Split layouts only. B's own screen and page; `None` = same as A |
| `labels_extra`, `styles_extra`, `canvases_extra`, `stimulus_images_extra`, `fixation_flags_extra` | Scanpaths C and D, aligned by position, each read as B reads its `*_b` field: `make_comparison_figure(..., extra_trials=)` draws them, and the replay's `fixations_extra` / `words_extra` co-animate them (no samples). The app's Compare fills them from its slots after B |

The canvas / font controls (`app.render_canvas_controls`: line spacing,
scale-to-boxes, base font, canvas size, text colour) reach all three builders.
`app.seed_canvas_state` seeds their keys before any view renders, so the
rail-less Corpus view resolves the same geometry.


## Publication figures

The publication workspace captures a rendered Plotly source from any supported view. Crops in source-figure pixels, labels, caption placement and optional print settings belong to the publication recipe. The source retains its original axes, clock, plot settings when captured from Scanpath, and illustration disclosures. The offline editor, app proof and command-line renderer use the same layout.
