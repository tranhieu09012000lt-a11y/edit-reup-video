# app.py
import streamlit as st
import os
import subprocess
import tempfile
import shutil
import zipfile
import yt_dlp
import concurrent.futures
import gc
import random
import cv2
import numpy as np
import time
import re
import json

# ---- Cập nhật yt-dlp tự động ----
os.system("pip install --upgrade yt-dlp")

# ---- Cấu hình trang ----
st.set_page_config(page_title="Ultimate Media Processor", layout="wide", initial_sidebar_state="collapsed")

# ---- CSS tùy chỉnh (Dark Mode CapCut Pro) ----
st.markdown("""
<style>
    body, .stApp { background-color: #121212; color: #ffffff; }
    .stTabs [data-baseweb="tab-list"] { gap: 2px; background-color: #1f1f1f; border-radius: 8px; padding: 5px; }
    .stTabs [data-baseweb="tab"] { border-radius: 8px; padding: 10px 20px; background-color: #1f1f1f; color: white; }
    .stTabs [aria-selected="true"] { background-color: #333333; box-shadow: 0 0 10px #00ffcc; }
    .stButton>button { background-color: #1f1f1f; color: white; border: 1px solid #00ffcc; border-radius: 8px; box-shadow: 0 0 10px rgba(0,255,204,0.5); }
    .stButton>button:hover { background-color: #333333; box-shadow: 0 0 20px #00ffcc; }
    .stFileUploader>div>div { border: 2px dashed #00ffcc; border-radius: 8px; }
    .stProgress > div > div { background-color: #00ffcc; }
    .stSelectbox > div > div, .stTextInput > div > div > input { background-color: #1f1f1f; color: white; }
</style>
""", unsafe_allow_html=True)

# ---- Khởi tạo session ----
if 'access_granted' not in st.session_state:
    st.session_state.access_granted = False
if 'access_code' not in st.session_state:
    st.session_state.access_code = "admin123"
if 'source_files' not in st.session_state:
    st.session_state.source_files = []
if 'processed_files' not in st.session_state:
    st.session_state.processed_files = []
if 'apply_random' not in st.session_state:
    st.session_state.apply_random = True
if 'remove_logo' not in st.session_state:
    st.session_state.remove_logo = False
if 'template' not in st.session_state:
    st.session_state.template = "none"

# ---- Kiểm tra truy cập ----
def check_access():
    if not st.session_state.access_granted:
        code = st.text_input("🔐 Nhập mã truy cập:", type="password")
        if st.button("Xác nhận"):
            if code == st.session_state.access_code:
                st.session_state.access_granted = True
                st.experimental_rerun()
            else:
                st.error("❌ Mã sai!")
        return False
    return True

if not check_access():
    st.stop()

# ---- Các hàm xử lý ----
def download_video(url, output_path):
    """Tải video từ URL bằng yt-dlp."""
    ydl_opts = {
        'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
        'outtmpl': output_path,
        'quiet': True,
        'no_warnings': True,
        'ignoreerrors': True,
        'extract_audio': False,
        'postprocessors': [{'key': 'FFmpegVideoConvertor', 'preferedformat': 'mp4'}],
        'merge_output_format': 'mp4',
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        return output_path
    except Exception as e:
        st.error(f"Lỗi tải video: {e}")
        return None

def detect_logo_region(video_path):
    """Phát hiện vùng logo tự động (dùng OpenCV)."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return None
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total_frames == 0:
        return None
    frame_id = total_frames // 2
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_id)
    ret, frame = cap.read()
    cap.release()
    if not ret:
        return None
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    # Mặt nạ màu trắng sáng (logo thường có chữ trắng)
    lower_white = np.array([0, 0, 200])
    upper_white = np.array([180, 30, 255])
    mask = cv2.inRange(hsv, lower_white, upper_white)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best_rect = None
    best_score = 0
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 100 or area > 0.1 * w * h:
            continue
        x, y, cw, ch = cv2.boundingRect(cnt)
        cx = x + cw/2
        cy = y + ch/2
        # Ưu tiên vùng trên - phải
        score = (cx / w) - (cy / h)
        if score > best_score:
            best_score = score
            best_rect = (x, y, cw, ch)
    if best_rect:
        return best_rect
    # Fallback: dùng vùng mặc định (góc trên phải)
    return (int(0.8*w), 0, int(0.2*w), int(0.15*h))

def apply_universal_template(input_path, output_path):
    """Chuyển đổi video sang 9:16 với nền mờ."""
    # Lấy kích thước gốc
    probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                           '-show_entries', 'stream=width,height',
                           '-of', 'csv=p=0', input_path], capture_output=True, text=True)
    if probe.returncode != 0:
        return None
    w, h = map(int, probe.stdout.strip().split(','))
    target_w, target_h = 1080, 1920
    scale = min(target_w / w, target_h / h)
    new_w = int(w * scale)
    new_h = int(h * scale)
    factor = max(target_w / w, target_h / h)
    bg_w = int(w * factor)
    bg_h = int(h * factor)
    cmd = [
        'ffmpeg', '-i', input_path,
        '-filter_complex',
        f'[0:v]scale={bg_w}:{bg_h},boxblur=20[bg];[0:v]scale={new_w}:{new_h}[fg];[bg][fg]overlay=(main_w-overlay_w)/2:(main_h-overlay_h)/2',
        '-c:v', 'libx264', '-profile:v', 'high', '-level', '4.0', '-crf', '18', '-preset', 'medium',
        '-c:a', 'aac', '-b:a', '128k', '-ar', '44100',
        '-movflags', '+faststart',
        '-metadata:g', 'encoder="Apple iOS 17.5.1 QuickTime"',
        '-metadata:g', 'handler_name="VideoHandler"',
        output_path
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        return output_path
    except subprocess.CalledProcessError as e:
        st.error(f"Lỗi Universal: {e.stderr}")
        return None

def process_video(input_path, output_path, settings):
    """Xử lý video theo cài đặt."""
    # Nếu template universal, xử lý riêng
    if settings.get('template') == 'universal':
        return apply_universal_template(input_path, output_path)

    # Chuẩn bị filter
    vf = []
    af = []

    # 1. Biến thiên ngẫu nhiên
    if settings.get('apply_random', True):
        # Tốc độ
        speed = random.uniform(1.025, 1.045)
        video_speed = 1.0 / speed
        vf.append(f"setpts={video_speed}*PTS")
        af.append(f"atempo={speed}")
        # EQ
        for freq in [100, 300, 1000, 3000, 8000]:
            gain = random.uniform(-0.5, 0.5)
            if gain != 0:
                af.append(f"aequalizer={freq}:width={freq*0.2}:gain={gain}")
        if random.choice([True, False]):
            af.append("aphaser")
        # Dịch chuyển pixel
        shift_x = random.randint(1, 2)
        shift_y = random.randint(1, 2)
        probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                               '-show_entries', 'stream=width,height',
                               '-of', 'csv=p=0', input_path], capture_output=True, text=True)
        if probe.returncode == 0:
            w, h = map(int, probe.stdout.strip().split(','))
            crop_w = w - shift_x
            crop_h = h - shift_y
            vf.append(f"crop={crop_w}:{crop_h}:{shift_x}:{shift_y}")
            vf.append(f"pad={w}:{h}:0:0")
        # Xoay nhẹ
        angle = random.uniform(0.1, 0.3) * (1 if random.choice([True, False]) else -1)
        if angle != 0:
            vf.append(f"rotate={angle}*PI/180:fillcolor=black")
        # Nhiễu hạt
        noise_strength = random.uniform(0, 0.01)
        if noise_strength > 0:
            vf.append(f"noise=alls={noise_strength*100}:allf=t")

    # 2. Xóa logo
    if settings.get('remove_logo', False):
        region = settings.get('logo_region')
        if region is None:
            region = detect_logo_region(input_path)
        if region:
            x, y, w, h = region
            vf.append(f"delogo=x={x}:y={y}:w={w}:h={h}:show=0")

    # 3. Template (cinematic / affiliate)
    template = settings.get('template')
    if template == 'cinematic':
        vf.append("colorchannelmixer=0.4:0.4:0.2:0:0.3:0.5:0.2:0:0.1:0.1:0.6:0")
        vf.append("vignette=angle=PI/4")
        vf.append("unsharp=5:5:1.0:5:5:0.0")
    elif template == 'affiliate':
        vf.append("eq=contrast=1.2:saturation=1.1")
        # Lấy kích thước để chèn text
        probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                               '-show_entries', 'stream=width,height',
                               '-of', 'csv=p=0', input_path], capture_output=True, text=True)
        if probe.returncode == 0:
            w, h = map(int, probe.stdout.strip().split(','))
            fontfile = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
            vf.append(f"drawtext=text='Mua ngay tại Shopee':fontcolor=white:fontsize={int(h*0.05)}:x=(w-text_w)/2:y=h-text_h-10:box=1:boxcolor=black@0.7:boxborderw=5")

    # Xây dựng lệnh FFmpeg
    cmd = ['ffmpeg', '-i', input_path]
    if vf:
        cmd.extend(['-vf', ",".join(vf)])
    if af:
        cmd.extend(['-af', ",".join(af)])
    cmd.extend([
        '-c:v', 'libx264', '-profile:v', 'high', '-level', '4.0', '-crf', '18', '-preset', 'medium',
        '-c:a', 'aac', '-b:a', '128k', '-ar', '44100',
        '-movflags', '+faststart',
        '-metadata:g', 'encoder="Apple iOS 17.5.1 QuickTime"',
        '-metadata:g', 'handler_name="VideoHandler"',
        output_path
    ])
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        return output_path
    except subprocess.CalledProcessError as e:
        st.error(f"Lỗi xử lý: {e.stderr}")
        return None

def process_single_video(input_path, settings, output_dir):
    """Xử lý một video."""
    output_filename = os.path.basename(input_path).rsplit('.', 1)[0] + "_processed.mp4"
    output_path = os.path.join(output_dir, output_filename)
    return process_video(input_path, output_path, settings)

def process_videos_parallel(input_paths, settings, output_dir):
    """Xử lý nhiều video song song."""
    processed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(process_single_video, path, settings, output_dir): path for path in input_paths}
        for future in concurrent.futures.as_completed(futures):
            path = futures[future]
            try:
                result = future.result()
                if result:
                    processed.append(result)
                else:
                    st.warning(f"Xử lý thất bại: {os.path.basename(path)}")
            except Exception as e:
                st.error(f"Lỗi: {os.path.basename(path)} - {e}")
            gc.collect()
    return processed

def create_zip(file_paths, zip_name):
    """Tạo file ZIP."""
    zip_path = os.path.join(tempfile.gettempdir(), zip_name)
    with zipfile.ZipFile(zip_path, 'w') as zipf:
        for file in file_paths:
            zipf.write(file, os.path.basename(file))
    return zip_path

# ---- Giao diện ----
st.title("🎬 SIÊU PHỨC HỢP WEB APP CHUẨN HÓA MEDIA")
st.markdown("---")

tabs = st.tabs(["📥 Tải Xuống & Tối Ưu", "⚙️ Lõi Tinh Chỉnh Biến Thiên", "🧹 Khử Logo", "🎞️ Templates", "🔒 Bảo Mật"])

# Tab 1: Tải xuống & xử lý
with tabs[0]:
    st.header("Tải Xuống Tự Động & Tối Ưu Hàng Loạt")
    url = st.text_input("Nhập URL video (YouTube, TikTok, Douyin,...):")
    uploaded_files = st.file_uploader("Hoặc tải lên nhiều video (tối đa 50 file)", 
                                      accept_multiple_files=True, 
                                      type=['mp4', 'mov', 'avi', 'mkv', 'flv'])
    col1, col2 = st.columns(2)
    with col1:
        process_btn = st.button("🚀 Bắt đầu xử lý", use_container_width=True)
    with col2:
        clear_btn = st.button("🗑️ Xóa danh sách", use_container_width=True)

    if process_btn:
        temp_dir = tempfile.mkdtemp()
        source_paths = []

        # Xử lý URL
        if url:
            with st.spinner("Đang tải video từ URL..."):
                url_filename = f"downloaded_{int(time.time())}.mp4"
                url_output = os.path.join(temp_dir, url_filename)
                downloaded = download_video(url, url_output)
                if downloaded and os.path.exists(downloaded):
                    source_paths.append(downloaded)
                    st.success(f"✅ Đã tải: {url_filename}")
                else:
                    st.error("❌ Không thể tải video từ URL.")

        # Xử lý file upload
        if uploaded_files:
            for file in uploaded_files:
                file_path = os.path.join(temp_dir, file.name)
                with open(file_path, "wb") as f:
                    f.write(file.getbuffer())
                source_paths.append(file_path)
            st.success(f"✅ Đã tải lên {len(uploaded_files)} file.")

        if not source_paths:
            st.warning("⚠️ Vui lòng nhập URL hoặc tải lên file video.")
        else:
            settings = {
                'apply_random': st.session_state.apply_random,
                'remove_logo': st.session_state.remove_logo,
                'template': st.session_state.template,
                'logo_region': None
            }
            output_dir = tempfile.mkdtemp()
            st.info(f"🔄 Đang xử lý {len(source_paths)} video...")
            progress_bar = st.progress(0)
            status_text = st.empty()

            processed = process_videos_parallel(source_paths, settings, output_dir)

            if processed:
                st.session_state.processed_files = processed
                st.success(f"✅ Đã xử lý thành công {len(processed)} video.")
                # Tạo ZIP
                zip_path = create_zip(processed, "processed_videos.zip")
                with open(zip_path, "rb") as f:
                    st.download_button(
                        label="📦 Tải xuống tất cả (ZIP)",
                        data=f,
                        file_name="processed_videos.zip",
                        mime="application/zip"
                    )
                # Từng file riêng
                for p in processed:
                    with open(p, "rb") as f:
                        st.download_button(
                            label=f"⬇️ {os.path.basename(p)}",
                            data=f,
                            file_name=os.path.basename(p),
                            mime="video/mp4"
                        )
            else:
                st.error("❌ Không có video nào được xử lý thành công.")

    if clear_btn:
        st.session_state.processed_files = []
        st.experimental_rerun()

# Tab 2: Biến thiên
with tabs[1]:
    st.header("Lõi Tinh Chỉnh Biến Thiên Kỹ Thuật Số")
    st.session_state.apply_random = st.checkbox("Bật tối ưu biến thiên ngẫu nhiên", value=st.session_state.apply_random)
    st.info("Khi bật, mỗi video sẽ nhận các thay đổi ngẫu nhiên về tốc độ, EQ, pixel shift, xoay, nhiễu hạt để phá vỡ AI, giữ nguyên chất lượng gốc.")

# Tab 3: Khử Logo
with tabs[2]:
    st.header("Khử Vật Thể Và Chữ Chuyển Động AI Inpainting")
    st.session_state.remove_logo = st.checkbox("Bật chế độ khử Logo động AI (dành cho dichvideo)", value=st.session_state.remove_logo)
    if st.session_state.remove_logo:
        st.warning("Hệ thống sẽ tự động phát hiện và xóa logo, nhưng không ảnh hưởng đến phụ đề gốc.")

# Tab 4: Templates
with tabs[3]:
    st.header("Cá Nhân Hóa Kênh & Smart Templates")
    template = st.selectbox(
        "Chọn template:",
        ["none", "cinematic", "affiliate", "universal"],
        format_func=lambda x: {"none": "Không áp dụng", 
                               "cinematic": "Review Phim (Cinematic)", 
                               "affiliate": "Affiliate Shopee/TikTok Shop", 
                               "universal": "Universal Canvas (9:16)"}[x]
    )
    st.session_state.template = template

# Tab 5: Bảo mật
with tabs[4]:
    st.header("Cổng Bảo Mật Nội Bộ")
    new_code = st.text_input("Thay đổi mã truy cập (hiện tại: {})".format(st.session_state.access_code), type="password")
    if st.button("Cập nhật mã"):
        if new_code:
            st.session_state.access_code = new_code
            st.success("✅ Đã cập nhật mã truy cập mới!")
        else:
            st.warning("Vui lòng nhập mã mới.")

st.markdown("---")
st.caption("Ultimate Media Processor v2.0 – Dành cho quản lý nội dung đa kênh, chất lượng cao.")