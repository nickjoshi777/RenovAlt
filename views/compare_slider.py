# Before/after slider
"""Drag-to-compare slider: the user's photo on the left, the AI preview on the right."""

import base64
from html import escape

import streamlit.components.v1 as components


def _uri(jpeg: bytes) -> str:
    return f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode('ascii')}"


def compare_slider(before: bytes, after: bytes, height: int, crop: bool = True,
                   before_label: str = "Before", after_label: str = "After · AI preview",
                   before_alt: str = "Your room before the renovation",
                   after_alt: str = "AI-generated preview after the renovation",
                   slider_label: str = "Compare before and after") -> None:
    """
    Both pictures are JPEGs. crop=True fills the frame, crop=False shows the whole picture.
    The labels are passed in already translated (this HTML can't call t() itself).
    """
    fit = "cover" if crop else "contain"
    before_label, after_label, before_alt, after_alt, slider_label = (
        escape(x) for x in (before_label, after_label, before_alt, after_alt, slider_label))
    components.html(
        f"""
        <style>
          * {{ box-sizing: border-box; }}
          body {{ margin: 0; font-family: Inter, "Source Sans Pro", sans-serif; }}
          .cmp {{ position: relative; width: 100%; height: {height - 34}px; overflow: hidden; cursor: ew-resize;
                  border-radius: 10px; background: #E2DFD8; user-select: none; touch-action: pan-y; }}
          .cmp img {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: {fit}; pointer-events: none; }}
          .after {{ clip-path: inset(0 0 0 50%); }}
          .line {{ position: absolute; top: 0; bottom: 0; left: 50%; width: 3px; margin-left: -1.5px;
                   background: #fff; box-shadow: 0 0 4px rgba(0,0,0,.35); pointer-events: none; }}
          .knob {{ position: absolute; top: 50%; left: 50%; width: 32px; height: 32px; margin: -16px 0 0 -16px;
                   border-radius: 50%; background: #fff; box-shadow: 0 1px 6px rgba(0,0,0,.35);
                   display: flex; align-items: center; justify-content: center; color: #0F4C5C;
                   font-size: 14px; font-weight: 700; pointer-events: none; }}
          .tag {{ position: absolute; top: 10px; padding: 4px 10px; border-radius: 999px; color: #fff;
                  font-size: 12px; font-weight: 600; pointer-events: none; }}
          .tag.b {{ left: 10px; background: #14232B; }}
          .tag.a {{ right: 10px; background: #9A4421; }}
          input[type=range] {{ display: block; width: 100%; margin: 12px 0 0; accent-color: #0F4C5C; }}
        </style>
        <div class="cmp" id="cmp">
          <img src="{_uri(before)}" alt="{before_alt}">
          <img src="{_uri(after)}" class="after" id="after" alt="{after_alt}">
          <div class="line" id="line"></div>
          <div class="knob" id="knob">&#8596;</div>
          <span class="tag b">{before_label}</span>
          <span class="tag a">{after_label}</span>
        </div>
        <input type="range" id="pos" min="0" max="100" value="50" aria-label="{slider_label}">
        <script>
          const cmp = document.getElementById("cmp"), range = document.getElementById("pos");
          function setPos(p) {{
            p = Math.max(0, Math.min(100, p));
            document.getElementById("after").style.clipPath = "inset(0 0 0 " + p + "%)";
            document.getElementById("line").style.left = p + "%";
            document.getElementById("knob").style.left = p + "%";
            range.value = p;
          }}
          range.addEventListener("input", e => setPos(+e.target.value));
          let dragging = false;
          const fromEvent = e => {{ const r = cmp.getBoundingClientRect();
                                    setPos((e.clientX - r.left) / r.width * 100); }};
          cmp.addEventListener("pointerdown", e => {{ dragging = true; cmp.setPointerCapture(e.pointerId); fromEvent(e); }});
          cmp.addEventListener("pointermove", e => {{ if (dragging) fromEvent(e); }});
          ["pointerup", "pointercancel"].forEach(n => cmp.addEventListener(n, () => dragging = false));
        </script>
        """,
        height=height,
    )
