"""Swap the captions of the compare-trials and corpus figures in sn-article.tex.

Run from the Overleaf folder: python3 update_captions.py sn-article.tex
Each figure's \\caption line is replaced only when it still holds the caption
that went in with the first version of the figure; otherwise nothing is
written and the current caption is printed.
"""

import re
import sys
from pathlib import Path

TEX = Path(sys.argv[1] if len(sys.argv) > 1 else "sn-article.tex")
tex = TEX.read_text(encoding="utf-8")

CAPTIONS = {
    "compare-trials": (
        r"Four readings of the same text, overlaid, with the words shown as gray "
        r"boxes. Participant~1 rereads lines, Participant~2 reads the text once, "
        r"and Participants~3 and~4 skim.",
        r"Reading and skimming the same text. Two readers' scanpaths over one "
        r"passage, overlaid. The reader who reads for comprehension fixates most "
        r"words; the reader who skims fixates fewer words and makes longer forward "
        r"saccades.",
    ),
    "corpus-features": (
        r"Reading time and word characteristics.",
        r"Summaries of reading time in Corpus Analysis. Reading time is the total "
        r"fixation duration of a word, from six readers of four texts. (a)~Mean "
        r"reading time per word in each text, $\pm 1$~SD across readers. (b)~The "
        r"first 25 words of Text~3 for native and non-native readers (three each), "
        r"mean $\pm 1$~SD. (c, d)~Each word of Text~3, averaged over the six "
        r"readers, against its length in letters and its frequency on the Zipf "
        r"scale \citep{speer2022wordfreq}, with a least-squares line. Longer words "
        r"are read longer ($r = 0.78$) and more frequent words shorter "
        r"($r = -0.62$).",
    ),
}

failed = False
for label, (old_start, new) in CAPTIONS.items():
    hits = [m.start() for m in re.finditer(re.escape(f"\\label{{fig:{label}}}"), tex)]
    if len(hits) != 1:
        print(f"STOP fig:{label}: label found {len(hits)} times")
        failed = True
        continue
    begin = tex.rfind("\\begin{figure}", 0, hits[0])
    end = tex.find("\\end{figure}", hits[0])
    block = tex[begin:end]
    lines = [ln for ln in block.splitlines() if ln.lstrip().startswith("\\caption{")]
    if len(lines) != 1 or old_start not in lines[0]:
        print(f"STOP fig:{label}: caption is not the expected one:")
        print("  " + (lines[0] if lines else "(no \\caption line)"))
        failed = True
        continue
    old_line = lines[0]
    indent = old_line[: len(old_line) - len(old_line.lstrip())]
    new_line = f"{indent}\\caption{{\\claudeedit{{{new}}}}}"
    tex = tex[:begin] + block.replace(old_line, new_line, 1) + tex[end:]
    print(f"fig:{label}\n  - {old_line.strip()}\n  + {new_line.strip()}")

if failed:
    print("Nothing written.")
    sys.exit(1)
TEX.write_text(tex, encoding="utf-8")
print("Wrote", TEX)
