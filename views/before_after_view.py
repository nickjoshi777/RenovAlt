# Before & After Visualisation View
"""
Shows the room photo uploaded during Data Collection next to an AI-generated
preview of how the room could look after the planned renovation, with a
drag-to-compare slider.
"""

import base64
import html
from typing import Dict

import streamlit as st
import streamlit.components.v1 as components

from services.before_after_service import (
    build_default_change_description,
    delete_render,
    generate_after_image,
    get_must_keep_elements,
    get_room_facts,
    list_room_photos,
    load_renders,
    read_render_image,
    save_render,
)
from services.questionnaire_service import load_questionnaire_answers

VARIANT_HINTS = [
    "Show a slightly different interpretation of the same renovation.",
    "Try a different arrangement of materials and accents within the same brief.",
    "Show an alternative variant with a different finish of the same materials.",
]


def _data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _render_compare_slider(before_uri: str, after_uri: str, height: int = 520) -> None:
    """Drag-to-compare slider: before on the left, after on the right."""
    components.html(
        f"""
        <style>
          * {{ box-sizing: border-box; }}
          body {{ margin: 0; font-family: "Source Sans Pro", sans-serif; }}
          .cmp {{ position: relative; width: 100%; height: {height - 52}px; overflow: hidden;
                  border-radius: 12px; background: #E2E8F0; user-select: none; touch-action: none; }}
          .cmp img {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }}
          .after {{ clip-path: inset(0 0 0 50%); }}
          .line {{ position: absolute; top: 0; bottom: 0; left: 50%; width: 3px; margin-left: -1.5px;
                   background: #fff; box-shadow: 0 0 4px rgba(0,0,0,.35); pointer-events: none; }}
          .knob {{ position: absolute; top: 50%; left: 50%; width: 36px; height: 36px; margin: -18px 0 0 -18px;
                   border-radius: 50%; background: #fff; box-shadow: 0 1px 6px rgba(0,0,0,.35);
                   display: flex; align-items: center; justify-content: center; color: #1E3A5F;
                   font-size: 15px; font-weight: 700; pointer-events: none; }}
          .tag {{ position: absolute; top: 12px; padding: 5px 12px; border-radius: 999px; color: #fff;
                  font-size: 13px; font-weight: 600; }}
          .tag.b {{ left: 12px; background: #1E293B; }}
          .tag.a {{ right: 12px; background: #B4532A; }}
          .row {{ display: flex; align-items: center; gap: 14px; margin-top: 14px; color: #1E293B;
                  font-size: 14px; font-weight: 600; }}
          input[type=range] {{ flex: 1; accent-color: #1E3A5F; }}
        </style>
        <div class="cmp" id="cmp">
          <img src="{before_uri}" alt="Room before renovation">
          <img src="{after_uri}" class="after" id="after" alt="AI-generated preview after renovation">
          <div class="line" id="line"></div>
          <div class="knob" id="knob">&#8596;</div>
          <span class="tag b">Before · your photo</span>
          <span class="tag a">After · AI-generated preview</span>
        </div>
        <div class="row">
          <label for="pos">Slide to compare</label>
          <input type="range" id="pos" min="0" max="100" value="50" aria-label="Compare before and after">
        </div>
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
          cmp.addEventListener("pointerup", () => dragging = false);
        </script>
        """,
        height=height,
    )


def render_before_after_view(user: Dict, project: Dict) -> None:
    user_email = user.get("email", "")
    user_name = user.get("full_name", "")
    project_id = project.get("id", "")
    project_name = project.get("project_name", "Renovation Project")
    project_number = project.get("project_number", 1)

    answers = load_questionnaire_answers(user_email, project_number, project_name)
    photos = list_room_photos(
        user_email,
        project_number,
        project_name,
        answers,
        user_id=project.get("user_id", ""),
        user_name=user_name,
        project_id=project_id,
    )

    st.markdown("### Before and after")
    st.caption("Pick a room photo from Data Collection, describe the change, and see how it could look.")

    if not photos:
        st.info(
            "No room photos yet. Upload photos of the current room in **Data Collection** "
            "(NowTwin questionnaire or the intake form), then come back here."
        )
        if st.button("Go to Data Collection", type="primary"):
            st.session_state.project_workspace_tab = "data_collection"
            st.rerun()
        return

    state_key = f"before_after_{project_id}"
    ui = st.session_state.setdefault(state_key, {"variant": 0})
    renders = load_renders(user_email, project_number, project_name)

    col_main, col_side = st.columns([0.66, 0.34], gap="large")

    # ------------------------------------------------------------------
    # Side panel: photo choice and change description
    # ------------------------------------------------------------------
    with col_side:
        with st.container(border=True):
            st.markdown("#### Your change")
            photo_labels = [f"{p['name']} · {p['source']}" for p in photos]
            photo_idx = st.selectbox(
                "Room photo",
                range(len(photos)),
                format_func=lambda i: photo_labels[i],
                key=f"{state_key}_photo",
            )
            photo = photos[photo_idx]

            desc_key = f"{state_key}_desc"
            if desc_key not in st.session_state:
                st.session_state[desc_key] = build_default_change_description(project, answers)
            description = st.text_area(
                "Describe the change",
                key=desc_key,
                height=160,
                placeholder="e.g. Light oak parquet floor, warm white walls, built-in wardrobe on the left wall.",
            )

            must_keep = get_must_keep_elements(project, answers)
            facts = get_room_facts(answers)
            if facts:
                for label, value in facts:
                    c1, c2 = st.columns([0.5, 0.5])
                    c1.caption(label)
                    c2.markdown(f"<div style='text-align:right'>{html.escape(value)}</div>", unsafe_allow_html=True)
            if must_keep:
                st.caption(f"Kept unchanged: {must_keep}")

            generate = st.button(
                "Generate preview",
                type="primary",
                use_container_width=True,
                disabled=not description.strip(),
            )

    # Generate a new preview (first variant or another variant)
    variant_clicked = st.session_state.pop(f"{state_key}_variant_clicked", False)
    if generate or variant_clicked:
        hint = ""
        if variant_clicked:
            ui["variant"] += 1
            hint = VARIANT_HINTS[ui["variant"] % len(VARIANT_HINTS)]
        with col_main:
            with st.spinner("Generating the after preview. This can take up to a minute..."):
                image_bytes, result = generate_after_image(
                    photo["bytes"], photo["mime"], description, must_keep, hint
                )
        if image_bytes:
            record = save_render(
                user_email, project_number, project_name,
                photo["name"], image_bytes, result, description,
            )
            ui["selected"] = record["id"]
            st.rerun()
        else:
            col_main.error(f"Could not generate a preview. {result}")

    # ------------------------------------------------------------------
    # Main panel: compare slider
    # ------------------------------------------------------------------
    with col_main:
        matching = [r for r in renders if r.get("before_file") == photo["name"]]
        selected = next((r for r in matching if r["id"] == ui.get("selected")), matching[0] if matching else None)

        if not selected:
            with st.container(border=True):
                st.image(photo["bytes"], caption="Before · your photo", width="stretch")
                st.caption("Describe the change on the right and click **Generate preview**.")
            return

        after_bytes = read_render_image(user_email, project_number, project_name, selected["after_file"])
        with st.container(border=True):
            _render_compare_slider(
                _data_uri(photo["bytes"], photo["mime"]),
                _data_uri(after_bytes, selected.get("after_mime", "image/png")),
            )
            st.caption(
                "AI-generated preview. Colours and proportions can differ from the real products."
            )
            with st.expander("Change used for this preview"):
                st.text(selected.get("change_description", ""))

            b1, b2, b3 = st.columns(3)
            if b1.button("Show another variant", use_container_width=True):
                st.session_state[f"{state_key}_variant_clicked"] = True
                st.rerun()
            b2.download_button(
                "Download preview",
                data=after_bytes,
                file_name=selected["after_file"],
                mime=selected.get("after_mime", "image/png"),
                use_container_width=True,
            )
            if b3.button("Discard", use_container_width=True):
                delete_render(user_email, project_number, project_name, selected["id"])
                ui.pop("selected", None)
                st.rerun()

        if len(matching) > 1:
            st.markdown("##### Earlier previews of this photo")
            cols = st.columns(4)
            for i, r in enumerate(matching):
                thumb = read_render_image(user_email, project_number, project_name, r["after_file"])
                with cols[i % 4]:
                    st.image(thumb, width="stretch")
                    is_current = r["id"] == selected["id"]
                    if st.button(
                        "Showing" if is_current else "Show",
                        key=f"{state_key}_pick_{r['id']}",
                        disabled=is_current,
                        use_container_width=True,
                    ):
                        ui["selected"] = r["id"]
                        st.rerun()
