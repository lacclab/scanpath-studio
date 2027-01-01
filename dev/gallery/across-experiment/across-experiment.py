# Made with Scanpath Studio 0.55.3. Please cite https://doi.org/10.5281/zenodo.22933884 (BibTeX: sps.cite())
import scanpath_studio as sps

from scanpath_studio.analysis.aggregation import metric_by_trial_index
from scanpath_studio.dataio.data import derive_trial_index

words, _ = sps.load_sample_data(names="canonical")
reader = words[
    (words["participant_id"] == "l37_273") & (words["screen_id"] == "Paragraph")
].copy()
reader["trial_index"] = derive_trial_index(reader)
trend = metric_by_trial_index(reader, "total_fixation_duration_ms")
fig = sps.plot_corpus_figure(
    trend,
    kind="trend",
    x_axis_title="Recorded trial order",
    measure_label="Mean total fixation duration per word (ms)",
    chart_title="Across the experiment · Participant A",
    canvas_width=1000,
    base_font_size=18,
    font_family="Arial",
    height=450,
)

sps.save_figure(fig, "across-experiment.html")
