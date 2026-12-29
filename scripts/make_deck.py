"""Build a Level 2 draft presentation from docs/SLIDES.md.

    python -m pip install -r requirements.presentation.lock
    python scripts/make_deck.py --output /tmp/Chronicle_Level2_Draft.pptx

This optional dependency lock is separate from the investigator's runtime lock.
Review and refresh the draft against the integrated release before submission.

Each "## N. Title" section becomes a slide: its "On slide:" bullets go on the slide and its
"Speaker notes:" paragraph goes into the slide's notes. A title slide and a closing slide with the
submission details are added. Historical benchmark claims remain scoped in the draft.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "SLIDES.md"
OUT = ROOT / "docs" / "Chronicle_Level2_Draft.pptx"

INK = RGBColor(0x1B, 0x22, 0x2C)
MUTED = RGBColor(0x5B, 0x66, 0x75)
ACCENT = RGBColor(0x4D, 0x14, 0x8C)   # deep purple
ACCENT2 = RGBColor(0xFF, 0x66, 0x00)  # orange
PAPER = RGBColor(0xFF, 0xFF, 0xFF)
BAND = RGBColor(0xF3, 0xF0, 0xF8)
FONT = "Liberation Sans"


def parse(md: str) -> list[dict]:
    slides = []
    for block in re.split(r"(?m)^## ", md)[1:]:
        head, _, body = block.partition("\n")
        m = re.match(r"(\d+)\.\s*(.+)", head.strip())
        title = m.group(2) if m else head.strip()
        on = re.search(r"On slide:\n(.*?)(?:\n\s*\nSpeaker notes:|\Z)", body, re.S)
        notes = re.search(r"Speaker notes:\n(.*?)(?:\n---|\Z)", body, re.S)
        bullets, cur = [], None
        for line in (on.group(1) if on else "").splitlines():
            if line.startswith("- "):
                cur = line[2:].strip()
                bullets.append(cur)
            elif line.startswith("  ") and bullets:
                bullets[-1] += " " + line.strip()
        slides.append({"title": title, "bullets": bullets,
                       "notes": " ".join((notes.group(1) if notes else "").split())})
    return slides


def _text(frame, text, size, color=INK, bold=False, align=PP_ALIGN.LEFT):
    frame.word_wrap = True
    frame.clear()
    p = frame.paragraphs[0]
    p.alignment = align
    _runs(p, text, size, color, bold)
    return p


def _runs(p, text, size, color, bold):
    """Render `code` spans in a monospace face, everything else in the body face."""
    for i, part in enumerate(re.split(r"`([^`]*)`", text)):
        if not part:
            continue
        r = p.add_run()
        r.text = part
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color
        r.font.name = "Liberation Mono" if i % 2 else FONT


def _band(slide, prs, color, top, height):
    shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, top, prs.slide_width, height)
    shp.fill.solid()
    shp.fill.fore_color.rgb = color
    shp.line.fill.background()
    return shp


def content_slide(prs, idx, total, title, bullets, notes):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _band(s, prs, ACCENT, 0, Inches(0.12))
    tb = s.shapes.add_textbox(Inches(0.6), Inches(0.35), prs.slide_width - Inches(1.2), Inches(0.9))
    tb.text_frame.word_wrap = True
    _text(tb.text_frame, title, 30, ACCENT, bold=True)
    body = s.shapes.add_textbox(Inches(0.6), Inches(1.35), prs.slide_width - Inches(1.2), prs.slide_height - Inches(2.0))
    tf = body.text_frame
    tf.word_wrap = True
    n = sum(len(b) for b in bullets)
    size = 24 if n < 300 else 22 if n < 450 else 19 if n < 650 else 16
    first = True
    for b in bullets:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_after = Pt(14 if size >= 19 else 9)
        dot = p.add_run()
        dot.text = "\u25A0  "
        dot.font.size = Pt(size - 4)
        dot.font.color.rgb = ACCENT2
        dot.font.name = FONT
        _runs(p, b, size, INK, False)
    foot = s.shapes.add_textbox(Inches(0.6), prs.slide_height - Inches(0.5), prs.slide_width - Inches(1.2), Inches(0.3))
    _text(foot.text_frame, f"Chronicle  \u00B7  Shaastra FedEx Hackathon 2027, Level 2 draft  \u00B7  {idx}/{total}", 10, MUTED)
    s.notes_slide.notes_text_frame.text = notes
    return s


def title_slide(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg = _band(s, prs, ACCENT, 0, prs.slide_height)
    bg.shadow.inherit = False
    _band(s, prs, ACCENT2, prs.slide_height - Inches(0.18), Inches(0.18))
    t = s.shapes.add_textbox(Inches(0.8), Inches(1.6), prs.slide_width - Inches(1.6), Inches(1.4))
    _text(t.text_frame, "Chronicle", 60, PAPER, bold=True)
    p = t.text_frame.add_paragraph()
    _runs(p, "Evidence-backed incident investigation", 22, PAPER, False)
    sub = s.shapes.add_textbox(Inches(0.8), Inches(3.3), prs.slide_width - Inches(1.6), Inches(1.6))
    sub.text_frame.word_wrap = True
    _text(sub.text_frame, "From one abnormal signal to a located, explained and proven cause, read-only.", 24, PAPER)
    p = sub.text_frame.add_paragraph()
    _runs(p, "Shaastra FedEx Hackathon 2027 \u00B7 Self-Healing Platform track \u00B7 Level 2", 16, PAPER, False)
    team = s.shapes.add_textbox(Inches(0.8), prs.slide_height - Inches(1.3), prs.slide_width - Inches(1.6), Inches(0.6))
    _text(team.text_frame, "Team Maattraan", 16, PAPER)
    s.notes_slide.notes_text_frame.text = ("Chronicle extends the Level 1 entry with advisory human-gated remediation. It takes one signal from a data "
                                           "platform and works out what broke, where and why, with evidence, a computed "
                                           "confidence and a proof where one is possible, without writing to source data. No change is applied.")


def closing_slide(prs, total):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _band(s, prs, ACCENT, 0, Inches(0.12))
    tb = s.shapes.add_textbox(Inches(0.6), Inches(0.35), prs.slide_width - Inches(1.2), Inches(0.9))
    _text(tb.text_frame, "Try it yourself", 30, ACCENT, bold=True)
    body = s.shapes.add_textbox(Inches(0.6), Inches(1.35), prs.slide_width - Inches(1.2), Inches(4.5))
    tf = body.text_frame
    tf.word_wrap = True
    lines = [
        ("Repository: ", "github.com/AlgoQX/Chronicle (verify judge access)"),
        ("Setup: ", "`make setup` (pinned requirements.lock, Python 3.11+)"),
        ("Hero demo: ", "`make demo` (verified proposal; printed report and package paths)"),
        ("Live SQL proof: ", "`make demo SCENARIO=novel_stg` (isolated SQL witness)"),
        ("Judge mode: ", "`python scripts/judge.py seed <any number> --reveal`  (or generate / investigate / reveal)"),
        ("Your own data: ", "`python scripts/judge.py snapshot <runtime dir> --batch-date YYYY-MM-DD`"),
        ("AI usage: ", "docs/AI_USAGE.md  \u00B7  measured and unavailable totals"),
    ]
    for i, (k, v) in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(12)
        _runs(p, k, 18, ACCENT, True)
        _runs(p, v, 18, INK, False)
    foot = s.shapes.add_textbox(Inches(0.6), prs.slide_height - Inches(0.5), prs.slide_width - Inches(1.2), Inches(0.3))
    _text(foot.text_frame, f"Chronicle  \u00B7  every failure leaves a trace  \u00B7  {total}/{total}", 10, MUTED)
    s.notes_slide.notes_text_frame.text = ("Everything on these slides can be rerun from the repository. Judge mode "
                                           "lets you pick the seed or bring your own snapshot; the report and every "
                                           "proof file can be verified offline.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT, help="Draft PPTX output path")
    args = parser.parse_args()
    slides = parse(SRC.read_text())
    if not slides:
        print("no slides found in docs/SLIDES.md")
        return 1
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    total = len(slides) + 2
    title_slide(prs)
    for i, sl in enumerate(slides, start=2):
        content_slide(prs, i, total, sl["title"], sl["bullets"], sl["notes"])
    closing_slide(prs, total)
    prs.save(args.output)
    print(f"wrote draft {args.output} ({total} slides); review against final release before submission")
    return 0


if __name__ == "__main__":
    sys.exit(main())
