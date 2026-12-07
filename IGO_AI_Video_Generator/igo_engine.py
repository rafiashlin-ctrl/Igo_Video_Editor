import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import streamlit as st
from streamlit_sortables import sort_items

# ============================================================
# IGO VIDEO STUDIO
# Multiple clips + manual editing + preview + audio + export
# Requires Python 3.12 and FFmpeg/FFprobe installed on Windows
#
# Install:
#   python -m pip install streamlit streamlit-sortables
#
# Run:
#   python -m streamlit run app.py
# ============================================================

st.set_page_config(
    page_title="IGO Video Studio",
    page_icon="🎬",
    layout="wide",
)

# ----------------------- UI STYLING --------------------------

st.markdown(
    """
    <style>
    .stApp {
        background: #111318;
        color: #FFFFFF;
    }
    [data-testid="stHeader"] { background: #111318; }
    [data-testid="stSidebar"] { background: #191d25; }
    .block-container { padding-top: 1.2rem; max-width: 1600px; }
    .timeline-panel {
        background: #191e28; border: 1px solid #343b49;
        border-radius: 12px; padding: 14px; margin: 8px 0 14px 0;
    }
    .track-label {
        color: #aeb8c8; font-size: 0.78rem; font-weight: 700;
        text-transform: uppercase; letter-spacing: .08em;
        margin: 4px 0 8px 0;
    }
    .stTabs [data-baseweb="tab-list"] { gap: 8px; }
    .stTabs [data-baseweb="tab"] {
        background: #1b202a; border-radius: 8px 8px 0 0; padding: 10px 18px;
    }

    [data-testid="stSidebar"] {
        background: #191919;
    }

    h1 {
        color: #F4C542 !important;
        font-weight: 800;
    }

    h2, h3 {
        color: #FFFFFF !important;
    }

    /* Make action buttons visibly look like buttons */
    div[data-testid="stButton"] > button,
    div[data-testid="stDownloadButton"] > button,
    .stButton > button,
    .stDownloadButton > button {
        background: #F4C542 !important;
        color: #111111 !important;
        border: 2px solid #F4C542 !important;
        border-radius: 9px !important;
        font-weight: 800 !important;
        min-height: 48px !important;
        padding: 0.65rem 1.1rem !important;
        opacity: 1 !important;
        visibility: visible !important;
        box-shadow: 0 2px 8px rgba(244, 197, 66, 0.18) !important;
    }

    div[data-testid="stButton"] > button:hover,
    div[data-testid="stDownloadButton"] > button:hover,
    .stButton > button:hover,
    .stDownloadButton > button:hover {
        background: #FFD966 !important;
        border-color: #FFD966 !important;
        color: #111111 !important;
    }

    div[data-testid="stButton"] > button:disabled {
        opacity: 0.45 !important;
        cursor: not-allowed !important;
    }

    [data-testid="stFileUploader"] {
        background: #1C1C1C;
        border: 1px solid #444444;
        border-radius: 10px;
        padding: 10px;
    }

    hr {
        border-color: #444444;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("IGO Video Studio")
st.caption(
    "Manual video editing • Drag-and-drop clip ordering • Audio tracks • Preview & export"
)

ffmpeg = shutil.which("ffmpeg")
ffprobe = shutil.which("ffprobe")


# ---------------------- HELPER FUNCTIONS ---------------------

def run_ffmpeg(command):
    """Run FFmpeg and report errors if processing fails."""
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        raise RuntimeError(
            result.stderr[-5000:] or "FFmpeg processing failed."
        )


def get_duration(path):
    """Get media duration in seconds."""
    if not ffprobe:
        return 30.0

    result = subprocess.run(
        [
            ffprobe,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )

    try:
        return max(0.1, float(result.stdout.strip()))
    except (ValueError, TypeError):
        return 30.0


def has_audio(path):
    """Check whether a media file contains an audio stream."""
    if not ffprobe:
        return False

    result = subprocess.run(
        [
            ffprobe,
            "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=codec_type",
            "-of", "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
    )

    return result.returncode == 0 and bool(result.stdout.strip())


def save_upload(uploaded_file, folder, fallback_ext):
    """Save an uploaded file to a local working folder."""
    extension = Path(uploaded_file.name).suffix.lower() or fallback_ext
    name = Path(uploaded_file.name).stem[:45]
    destination = Path(folder) / f"{name}{extension}"

    counter = 1

    while destination.exists():
        destination = Path(folder) / f"{name}_{counter}{extension}"
        counter += 1

    destination.write_bytes(uploaded_file.getvalue())
    return destination


def make_video_filter(width, height):
    """Resize while preserving the whole image, adding black padding."""
    return (
        f"scale={width}:{height}:"
        "force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
        "setsar=1"
    )


def render_project(
    clips,
    music_path,
    sound_effects,
    keep_original_audio,
    original_volume,
    music_volume,
    music_loop,
    fade_in,
    fade_out,
    aspect_ratio,
    quality,
    preview=False,
    layout_mode="Sequential clips",
    grid_rows=2,
    grid_cols=2,
):
    """
    Render a temporary preview or final video.
    All clips are normalized before concatenation, unless grid mode is selected.
    """

    if layout_mode == "Grid Collage":
        return render_grid_project(
            clips=clips, music_path=music_path, sound_effects=sound_effects,
            keep_original_audio=keep_original_audio, original_volume=original_volume,
            music_volume=music_volume, music_loop=music_loop, fade_in=fade_in,
            fade_out=fade_out, aspect_ratio=aspect_ratio, quality=quality, preview=preview,
            grid_rows=grid_rows, grid_cols=grid_cols,
        )

    if not clips:
        raise ValueError("Please include at least one valid video clip.")

    with tempfile.TemporaryDirectory(prefix="igo_render_") as temp:
        work = Path(temp)
        normalized_clips = []
        total_duration = 0.0

        # Preview renders at lower resolution for quicker checking.
        if aspect_ratio == "9:16 Portrait":
            width, height = (360, 640) if preview else (1080, 1920)
        elif aspect_ratio == "1:1 Square":
            width, height = (360, 360) if preview else (1080, 1080)
        elif aspect_ratio == "Original":
            width, height = (640, 360) if preview else (1920, 1080)
        else:
            width, height = (640, 360) if preview else (1920, 1080)

        video_filter = make_video_filter(width, height)

        # 1. Trim and normalize every clip.
        for index, clip in enumerate(clips):
            start = float(clip["start"])
            end = float(clip["end"])
            source_duration = end - start
            speed = float(clip.get("speed", 1.0))
            speed = min(6.0, max(0.5, speed))
            duration = source_duration / speed

            if source_duration <= 0.05:
                continue

            source = Path(clip["path"])
            output = work / f"clip_{index:03d}.mp4"
            clip_video_filter = (
                f"setpts=PTS/{speed:.6f},{video_filter}"
                if speed != 1.0
                else video_filter
            )

            command = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-ss", str(start),
                "-i", str(source),
            ]

            source_has_audio = (
                keep_original_audio and has_audio(source)
            )

            # Add silent audio to clips without sound so all clips
            # have compatible streams when concatenated.
            if not source_has_audio:
                command.extend([
                    "-f", "lavfi",
                    "-t", str(duration),
                    "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                ])

            command.extend([
                "-t", str(duration),
                "-vf", clip_video_filter,
                "-r", "30",
                "-c:v", "libx264",
                "-preset", "ultrafast" if preview else "medium",
                "-crf", (
                    "30" if preview
                    else ("20" if quality == "High quality" else "24")
                ),
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-ar", "44100",
                "-ac", "2",
            ])

            if source_has_audio:
                command.extend(["-map", "0:v:0", "-map", "0:a:0"])

                # Match clip audio speed to its video speed.
                if speed != 1.0:
                    remaining_speed = speed
                    audio_filters = []

                    while remaining_speed > 2.0:
                        audio_filters.append("atempo=2.0")
                        remaining_speed /= 2.0

                    while remaining_speed < 0.5:
                        audio_filters.append("atempo=0.5")
                        remaining_speed /= 0.5

                    audio_filters.append(f"atempo={remaining_speed:.6f}")
                    command.extend(["-af", ",".join(audio_filters)])
            else:
                command.extend(["-map", "0:v:0", "-map", "1:a:0"])

            command.extend(["-movflags", "+faststart", str(output)])

            run_ffmpeg(command)

            normalized_clips.append(output)
            total_duration += duration

        if not normalized_clips:
            raise ValueError("No valid clips were available to render.")

        # 2. Join all normalized clips in the chosen order.
        concat_file = work / "concat.txt"

        lines = []

        for clip_path in normalized_clips:
            safe_path = str(clip_path).replace("\\", "/")
            safe_path = safe_path.replace("'", "'\\''")
            lines.append(f"file '{safe_path}'")

        concat_file.write_text(
            "\n".join(lines) + "\n",
            encoding="utf-8",
        )

        joined_video = work / "joined.mp4"

        run_ffmpeg([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_file),
            "-c", "copy",
            str(joined_video),
        ])

        # 3. Add original audio, music and sound effects.
        command = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(joined_video),
        ]

        filter_parts = []
        audio_labels = []
        input_index = 1

        if keep_original_audio:
            filter_parts.append(
                f"[0:a]volume={original_volume:.3f},"
                f"atrim=duration={total_duration:.3f}[original]"
            )
            audio_labels.append("[original]")

        if music_path:
            if music_loop:
                command.extend(["-stream_loop", "-1"])

            command.extend(["-i", str(music_path)])

            music_filters = [
                f"volume={music_volume:.3f}",
                f"atrim=duration={total_duration:.3f}",
            ]

            if fade_in > 0:
                fade_length = min(fade_in, total_duration)
                music_filters.append(
                    f"afade=t=in:st=0:d={fade_length:.3f}"
                )

            if fade_out > 0:
                fade_length = min(fade_out, total_duration)
                fade_start = max(0, total_duration - fade_length)
                music_filters.append(
                    f"afade=t=out:st={fade_start:.3f}:d={fade_length:.3f}"
                )

            filter_parts.append(
                f"[{input_index}:a]"
                + ",".join(music_filters)
                + "[music]"
            )
            audio_labels.append("[music]")
            input_index += 1

        for index, effect in enumerate(sound_effects):
            command.extend(["-i", str(effect["path"])])

            delay_ms = max(0, int(effect["start"] * 1000))

            filter_parts.append(
                f"[{input_index}:a]"
                f"volume={effect['volume']:.3f},"
                f"adelay={delay_ms}|{delay_ms},"
                f"atrim=duration={total_duration:.3f}"
                f"[effect{index}]"
            )

            audio_labels.append(f"[effect{index}]")
            input_index += 1

        output_path = work / (
            "preview.mp4" if preview else "final_video.mp4"
        )

        if audio_labels:
            if len(audio_labels) == 1:
                filter_parts.append(
                    f"{audio_labels[0]}anull[aout]"
                )
            else:
                filter_parts.append(
                    "".join(audio_labels)
                    + f"amix=inputs={len(audio_labels)}:"
                    "duration=longest:dropout_transition=2:"
                    "normalize=0[aout]"
                )

            command.extend([
                "-filter_complex", ";".join(filter_parts),
                "-map", "0:v:0",
                "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac",
                "-b:a", "192k",
                "-t", str(total_duration),
                "-movflags", "+faststart",
            ])
        else:
            command.extend([
                "-map", "0:v:0",
                "-an",
                "-c:v", "copy",
                "-t", str(total_duration),
                "-movflags", "+faststart",
            ])

        command.append(str(output_path))
        run_ffmpeg(command)

        # Read bytes before the temporary directory is deleted.
        output_bytes = output_path.read_bytes()

        return output_bytes, total_duration


def render_grid_project(
    clips, music_path, sound_effects, keep_original_audio, original_volume,
    music_volume, music_loop, fade_in, fade_out, aspect_ratio, quality,
    preview=False, grid_rows=2, grid_cols=2,
):
    """Render 1 to 6 clips simultaneously in a configurable grid collage."""
    grid_rows, grid_cols = int(grid_rows), int(grid_cols)
    cell_count = grid_rows * grid_cols
    if grid_rows < 1 or grid_cols < 1 or cell_count > 6:
        raise ValueError("Grid layout must contain between 1 and 6 cells total.")
    if len(clips) < cell_count:
        raise ValueError(f"This {grid_rows}×{grid_cols} layout needs {cell_count} included clips.")
    grid_clips = clips[:cell_count]
    with tempfile.TemporaryDirectory(prefix="igo_grid_") as temp:
        work = Path(temp)
        if aspect_ratio == "9:16 Portrait":
            width, height = (360, 640) if preview else (1080, 1920)
        elif aspect_ratio == "1:1 Square":
            width, height = (360, 360) if preview else (1080, 1080)
        elif aspect_ratio == "Original":
            width, height = (640, 360) if preview else (1920, 1080)
        else:
            width, height = (640, 360) if preview else (1920, 1080)
        cell_w, cell_h = max(2, width // grid_cols), max(2, height // grid_rows)
        command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        filter_parts = []
        durations = []
        positions = []
        for i, clip in enumerate(grid_clips):
            start, end = float(clip["start"]), float(clip["end"])
            speed = min(6.0, max(0.5, float(clip.get("speed", 1.0))))
            duration = (end - start) / speed
            if duration <= 0.05:
                raise ValueError(f"Grid clip {i+1} has an invalid trim range.")
            durations.append(duration)
            command.extend(["-ss", str(start), "-t", str(end-start), "-i", str(clip["path"])])
            filter_parts.append(
                f"[{i}:v]setpts=PTS/{speed:.6f},"
                f"scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,"
                f"pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2:color=black,"
                f"setsar=1,fps=30,format=yuv420p[v{i}]"
            )
            row, col = divmod(i, grid_cols)
            positions.append(f"{col*cell_w}_{row*cell_h}")
        inputs = "".join(f"[v{i}]" for i in range(cell_count))
        layout = "|".join(positions)
        filter_parts.append(f"{inputs}xstack=inputs={cell_count}:layout={layout}:fill=black[grid]")
        grid_path = work / "grid_base.mp4"
        command.extend([
            "-filter_complex", ";".join(filter_parts), "-map", "[grid]",
            "-t", str(max(durations)), "-an", "-c:v", "libx264",
            "-preset", "ultrafast" if preview else "medium",
            "-crf", "30" if preview else ("20" if quality == "High quality" else "24"),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(grid_path),
        ])
        run_ffmpeg(command)
        total_duration = max(durations)

        # Add audio from the first grid clip, optional music, and sound effects.
        mix_cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(grid_path)]
        mix_filters, audio_labels = [], []
        next_input = 1
        if keep_original_audio and has_audio(grid_clips[0]["path"]):
            first = grid_clips[0]
            speed = min(6.0, max(0.5, float(first.get("speed", 1.0))))
            mix_cmd.extend(["-ss", str(first["start"]), "-t", str(first["end"]-first["start"]), "-i", str(first["path"])])
            af = []
            remaining = speed
            while remaining > 2.0:
                af.append("atempo=2.0"); remaining /= 2.0
            while remaining < 0.5:
                af.append("atempo=0.5"); remaining /= 0.5
            if speed != 1.0:
                af.append(f"atempo={remaining:.6f}")
            af.extend([f"volume={original_volume:.3f}", f"atrim=duration={total_duration:.3f}"])
            mix_filters.append(f"[{next_input}:a]" + ",".join(af) + "[original]")
            audio_labels.append("[original]"); next_input += 1
        if music_path:
            if music_loop:
                mix_cmd.extend(["-stream_loop", "-1"])
            mix_cmd.extend(["-i", str(music_path)])
            mf = [f"volume={music_volume:.3f}", f"atrim=duration={total_duration:.3f}"]
            if fade_in > 0:
                mf.append(f"afade=t=in:st=0:d={min(fade_in,total_duration):.3f}")
            if fade_out > 0:
                fl = min(fade_out,total_duration)
                mf.append(f"afade=t=out:st={max(0,total_duration-fl):.3f}:d={fl:.3f}")
            mix_filters.append(f"[{next_input}:a]" + ",".join(mf) + "[music]")
            audio_labels.append("[music]"); next_input += 1
        for i, effect in enumerate(sound_effects):
            mix_cmd.extend(["-i", str(effect["path"])])
            delay = max(0, int(float(effect["start"])*1000))
            mix_filters.append(f"[{next_input}:a]volume={effect['volume']:.3f},adelay={delay}|{delay},atrim=duration={total_duration:.3f}[effect{i}]")
            audio_labels.append(f"[effect{i}]"); next_input += 1
        output_path = work / ("preview.mp4" if preview else "final_video.mp4")
        if audio_labels:
            if len(audio_labels) == 1:
                mix_filters.append(f"{audio_labels[0]}anull[aout]")
            else:
                mix_filters.append("".join(audio_labels) + f"amix=inputs={len(audio_labels)}:duration=longest:dropout_transition=2:normalize=0[aout]")
            mix_cmd.extend(["-filter_complex", ";".join(mix_filters), "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", str(total_duration), "-movflags", "+faststart", str(output_path)])
        else:
            mix_cmd.extend(["-map", "0:v:0", "-an", "-c:v", "copy", "-t", str(total_duration), "-movflags", "+faststart", str(output_path)])
        run_ffmpeg(mix_cmd)
        return output_path.read_bytes(), total_duration


# =========================== TABS ============================

ai_tab, editor_tab = st.tabs([
    " AI Video Generator",
    " Manual Video Editor",
])


# ===================== AI GENERATOR TAB ======================

with ai_tab:
    st.subheader("AI Video Generator")

    st.info(
        "The AI generation button is available as a placeholder. "
        "Actual video generation will start after you connect a provider API "
        "and add its credits. This button will not spend credits yet."
    )

    ai_image = st.file_uploader(
        "Upload a product image for a future AI workflow",
        type=["png", "jpg", "jpeg", "webp"],
        key="ai_image",
    )

    if ai_image:
        st.image(ai_image, width=350)

    st.text_area(
        "Video prompt",
        value=(
            "Create a premium, photorealistic product video. "
            "Use elegant camera movement and professional lighting. "
            "Preserve the product's exact design, proportions, colours, "
            "gemstones and details."
        ),
        key="ai_prompt",
    )

    st.selectbox(
        "AI provider",
        ["Runway", "Higgsfield"],
        key="ai_provider",
    )

    st.selectbox(
        "Video aspect ratio",
        ["1:1 Square", "9:16 Portrait", "16:9 Landscape"],
        key="ai_aspect",
    )

    ai_generate_clicked = st.button(
        "✨ Generate AI Video",
        type="primary",
        use_container_width=True,
        key="ai_generate_button",
    )

    if ai_generate_clicked:
        st.warning(
            "The button is working, but AI video generation is not connected yet. "
            "Add your Runway or Higgsfield API integration and credits to enable "
            "actual generation. No API request or credit charge was made."
        )


# ====================== MANUAL EDITOR TAB ====================

with editor_tab:
    st.subheader("Manual Video Editor")

    if not ffmpeg:
        st.error(
            "FFmpeg was not found. Install FFmpeg, add its bin folder "
            "to Windows PATH, restart VS Code, and run the app again."
        )
        st.stop()

    if not ffprobe:
        st.warning(
            "FFprobe was not found. Install FFmpeg with FFprobe included "
            "for more accurate video duration detection."
        )

    st.caption(
        "A timeline-style workspace: drag clips to rearrange, trim each clip, "
        "add music and sound effects, preview your edit, and export an MP4."
    )

    # Keep uploaded files available between Streamlit reruns.
    if "project_folder" not in st.session_state:
        st.session_state.project_folder = tempfile.mkdtemp(
            prefix="igo_project_"
        )

    project_folder = Path(st.session_state.project_folder)

    # ------------------ VIDEO CLIP UPLOAD --------------------

    st.markdown("### Import media")
    video_uploads = st.file_uploader(
        "＋ Add video clips",
        type=["mp4", "mov", "mkv", "avi", "webm", "m4v"],
        accept_multiple_files=True,
        key="video_uploads",
        help="Import multiple clips. Drag the clip cards below to change their order.",
    )

    clips = []
    clip_records = []

    if video_uploads:
        st.markdown("### Video track · Drag clips to rearrange")
        st.caption("Drag the clip cards horizontally into the order you want. Open a clip below to trim it or change its speed.")

        for index, uploaded in enumerate(video_uploads):
            signature = f"{index}_{uploaded.name}_{uploaded.size}"
            saved_key = f"video_path_{signature}"
            if saved_key not in st.session_state:
                saved_path = save_upload(uploaded, project_folder, ".mp4")
                st.session_state[saved_key] = str(saved_path)

            video_path = Path(st.session_state[saved_key])
            duration = get_duration(video_path)
            record = {
                "path": str(video_path), "start": 0.0, "end": float(duration),
                "speed": 1.0, "name": uploaded.name,
                "label": f"{index + 1:02d}  ·  {uploaded.name}",
                "signature": signature, "duration": duration,
            }
            clip_records.append(record)

        sorted_labels = sort_items(
            [item["label"] for item in clip_records],
            direction="horizontal",
            key="video_timeline_sort",
        )
        by_label = {item["label"]: item for item in clip_records}
        ordered_records = [by_label[label] for label in sorted_labels if label in by_label]

        st.markdown('<div class="timeline-panel">', unsafe_allow_html=True)
        st.markdown('<div class="track-label">▶ VIDEO TRACK · DRAG TO REORDER</div>', unsafe_allow_html=True)
        st.caption("The order shown here is the playback order in your exported video.")
        st.markdown('</div>', unsafe_allow_html=True)

        for position, record in enumerate(ordered_records):
            signature = record["signature"]
            duration = record["duration"]
            with st.expander(f"🎞️ {position + 1}. {record['name']}  ·  {duration:.1f}s", expanded=False):
                preview_col, edit_col = st.columns([1, 2])
                with preview_col:
                    st.video(Path(record["path"]).read_bytes())
                with edit_col:
                    include = st.checkbox("Include this clip", value=True, key=f"include_{signature}")
                    st.caption(f"Source duration: {duration:.2f} seconds")
                    trim_col1, trim_col2 = st.columns(2)
                    with trim_col1:
                        start = st.number_input(
                            "Trim in (seconds)", min_value=0.0,
                            max_value=max(0.1, duration - 0.05), value=0.0,
                            step=0.1, key=f"start_{signature}",
                        )
                    with trim_col2:
                        end = st.number_input(
                            "Trim out (seconds)", min_value=0.1,
                            max_value=max(0.1, duration), value=float(duration),
                            step=0.1, key=f"end_{signature}",
                        )
                    speed_labels = {
                        "0.5× Slow": 0.5, "1× Normal": 1.0,
                        "2× Fast": 2.0, "3× Fast": 3.0,
                        "4× Fast": 4.0, "6× Fast": 6.0,
                    }
                    speed_label = st.selectbox(
                        "Playback speed", list(speed_labels.keys()), index=1,
                        key=f"speed_{signature}",
                    )
                    if end <= start:
                        st.warning("Trim out must be greater than trim in.")
                    elif include:
                        clips.append({
                            "path": record["path"], "start": float(start),
                            "end": float(end), "speed": float(speed_labels[speed_label]),
                            "order": position, "name": record["name"],
                        })

        clips.sort(key=lambda item: item["order"])
        if clips:
            total_edit_duration = sum((c["end"] - c["start"]) / c["speed"] for c in clips)
            st.success(f"{len(clips)} clip(s) on the timeline · {total_edit_duration:.1f}s total")
        else:
            st.warning("Include at least one valid video clip.")
    else:
        st.info("Import video clips to begin building your timeline.")

    st.divider()

    # ------------------- VIDEO SETTINGS ----------------------

    st.markdown("### 3. Video settings")

    settings_left, settings_right = st.columns(2)

    with settings_left:
        aspect_ratio = st.selectbox(
            "Output format",
            [
                "16:9 Landscape",
                "9:16 Portrait",
                "1:1 Square",
                "Original",
            ],
            key="output_aspect",
        )

    with settings_right:
        quality = st.selectbox(
            "Export quality",
            ["Standard", "High quality"],
            key="export_quality",
        )

    layout_mode = st.selectbox(
        "Video layout",
        ["Sequential clips", "Grid Collage"],
        key="layout_mode",
        help="Sequential clips play one after another. Grid Collage plays clips simultaneously in a custom layout.",
    )
    grid_rows, grid_cols = 2, 2
    grid_invalid = False
    if layout_mode == "Grid Collage":
        st.info("Choose the number of rows and columns. The layout can contain a maximum of 6 video cells.")
        row_col1, row_col2 = st.columns(2)
        with row_col1:
            grid_rows = st.number_input("Grid rows", min_value=1, max_value=6, value=2, step=1, key="grid_rows")
        with row_col2:
            grid_cols = st.number_input("Grid columns", min_value=1, max_value=6, value=2, step=1, key="grid_cols")
        grid_rows, grid_cols = int(grid_rows), int(grid_cols)
        grid_count = grid_rows * grid_cols
        grid_invalid = grid_count > 6
        if grid_invalid:
            st.error(f"{grid_rows}×{grid_cols} makes {grid_count} cells. Maximum is 6. Choose a layout such as 2×3 or 3×2.")
        else:
            st.caption(f"Selected layout: {grid_rows}×{grid_cols} · {grid_count} video cell(s). The first {grid_count} included clips play simultaneously.")
            if len(clips) < grid_count:
                st.warning(f"This layout needs {grid_count} included clip(s); currently {len(clips)} are included.")

    st.divider()

    # ------------------- MUSIC SETTINGS ----------------------

    st.markdown("### 4. Audio tracks")
    st.markdown('<div class="timeline-panel"><div class="track-label">♫ MUSIC TRACK</div><span style="color:#9db6ff">Background music starts at 00:00 and can loop to the end of the video.</span></div>', unsafe_allow_html=True)

    music_upload = st.file_uploader(
        "Upload background music",
        type=["mp3", "wav", "aac", "m4a", "ogg", "flac"],
        key="music_upload",
    )

    music_path = None

    if music_upload:
        music_key = (
            f"music_path_{music_upload.name}_{music_upload.size}"
        )

        if music_key not in st.session_state:
            st.session_state[music_key] = str(
                save_upload(
                    music_upload, project_folder, ".mp3"
                )
            )

        music_path = st.session_state[music_key]
        st.audio(music_upload.getvalue())

    music_left, music_right = st.columns(2)

    with music_left:
        music_volume = st.slider(
            "Music volume",
            0.0, 2.0, 0.25, 0.05,
            disabled=not bool(music_upload),
        )

        music_loop = st.checkbox(
            "Loop music to fill the video",
            value=True,
            disabled=not bool(music_upload),
        )

    with music_right:
        fade_in = st.slider(
            "Music fade-in (seconds)",
            0.0, 5.0, 0.5, 0.1,
            disabled=not bool(music_upload),
        )

        fade_out = st.slider(
            "Music fade-out (seconds)",
            0.0, 5.0, 1.0, 0.1,
            disabled=not bool(music_upload),
        )

    st.divider()

    # ------------------ SOUND EFFECTS ------------------------

    st.markdown('<div class="timeline-panel"><div class="track-label">✦ SOUND EFFECT TRACK</div><span style="color:#e5b7ff">Add multiple effects and place each one at a specific timeline time.</span></div>', unsafe_allow_html=True)

    effect_uploads = st.file_uploader(
        "Upload multiple sound effects",
        type=["mp3", "wav", "aac", "m4a", "ogg", "flac"],
        accept_multiple_files=True,
        key="effect_uploads",
    )

    sound_effects = []

    for index, effect_upload in enumerate(effect_uploads or []):
        effect_key = (
            f"effect_path_{index}_{effect_upload.name}_"
            f"{effect_upload.size}"
        )

        if effect_key not in st.session_state:
            st.session_state[effect_key] = str(
                save_upload(
                    effect_upload, project_folder, ".wav"
                )
            )

        with st.expander(
            f"Effect {index + 1}: {effect_upload.name}"
        ):
            start_at = st.number_input(
                "Place on timeline · start at (seconds)",
                min_value=0.0,
                max_value=600.0,
                value=0.0,
                step=0.5,
                key=f"effect_start_{effect_key}",
            )

            effect_volume = st.slider(
                "Effect volume",
                0.0, 2.0, 0.8, 0.05,
                key=f"effect_volume_{effect_key}",
            )

        sound_effects.append({
            "path": st.session_state[effect_key],
            "start": float(start_at),
            "volume": float(effect_volume),
        })

    st.divider()

    # ------------------ ORIGINAL AUDIO -----------------------

    st.markdown("### 6. Original clip audio")

    keep_original_audio = st.checkbox(
        "Keep audio from the original video clips",
        value=True,
    )

    original_volume = st.slider(
        "Original audio volume",
        0.0, 2.0, 0.8, 0.05,
        disabled=not keep_original_audio,
    )

    st.divider()

    # ------------------ PREVIEW AND EXPORT -------------------

    st.markdown("### 7. Preview & export")

    st.info(
        "Click Refresh Preview after changing clip order, trim points, "
        "format, music, or sound effects. This creates a temporary draft "
        "without exporting the final-quality video or using AI credits."
    )

    preview_col, export_col = st.columns(2)

    with preview_col:
        preview_clicked = st.button(
            "▶ Refresh Preview",
            type="primary",
            disabled=(not bool(clips) or (layout_mode == "Grid Collage" and (grid_invalid or len(clips) < grid_rows * grid_cols))),
            use_container_width=True,
            key="refresh_preview_button",
        )

    with export_col:
        export_clicked = st.button(
            "⬇ Export Final MP4",
            type="primary",
            disabled=(not bool(clips) or (layout_mode == "Grid Collage" and (grid_invalid or len(clips) < grid_rows * grid_cols))),
            use_container_width=True,
            key="export_final_button",
        )

    if preview_clicked:
        try:
            with st.spinner(
                "Rendering preview… Please wait."
            ):
                preview_bytes, preview_duration = render_project(
                    clips=clips,
                    music_path=music_path,
                    sound_effects=sound_effects,
                    keep_original_audio=keep_original_audio,
                    original_volume=original_volume,
                    music_volume=music_volume,
                    music_loop=music_loop,
                    fade_in=fade_in,
                    fade_out=fade_out,
                    aspect_ratio=aspect_ratio,
                    quality=quality,
                    preview=True,
                    layout_mode=layout_mode,
                    grid_rows=grid_rows,
                    grid_cols=grid_cols,
                )

            st.session_state.preview_bytes = preview_bytes
            st.session_state.preview_duration = preview_duration

            st.success("Preview updated!")

        except Exception as error:
            st.error("Preview rendering failed.")
            st.code(str(error))

    if st.session_state.get("preview_bytes"):
        st.markdown("#### Preview player")

        st.video(
            st.session_state.preview_bytes,
            format="video/mp4",
        )

        st.caption(
            "Preview duration: "
            f"{st.session_state.get('preview_duration', 0):.1f} seconds"
        )

        st.download_button(
            "Download Preview Draft",
            data=st.session_state.preview_bytes,
            file_name="igo_preview.mp4",
            mime="video/mp4",
        )

    # -------------------- FINAL EXPORT -----------------------

    if export_clicked:
        try:
            with st.spinner(
                "Exporting final video… Keep this page open."
            ):
                final_bytes, final_duration = render_project(
                    clips=clips,
                    music_path=music_path,
                    sound_effects=sound_effects,
                    keep_original_audio=keep_original_audio,
                    original_volume=original_volume,
                    music_volume=music_volume,
                    music_loop=music_loop,
                    fade_in=fade_in,
                    fade_out=fade_out,
                    aspect_ratio=aspect_ratio,
                    quality=quality,
                    preview=False,
                    layout_mode=layout_mode,
                    grid_rows=grid_rows,
                    grid_cols=grid_cols,
                )

            st.success(
                f"Export complete! Duration: {final_duration:.1f} seconds."
            )

            st.markdown("#### Final video")

            st.video(final_bytes, format="video/mp4")

            st.download_button(
                "Download Final Video",
                data=final_bytes,
                file_name="igo_edited_video.mp4",
                mime="video/mp4",
                use_container_width=True,
                key="download_final",
            )

        except Exception as error:
            st.error("Final export failed.")
            st.code(str(error))


# ============================ FOOTER =========================

st.divider()

st.caption(
    "IGO VIDEO STUDIO • Local manual editing • "
    "AI generation placeholder ready; provider connection required"
)
