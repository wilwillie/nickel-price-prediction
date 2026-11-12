from pathlib import Path

import joblib
import pandas as pd
import streamlit as st
from PIL import Image, ImageDraw, ImageOps


BASE_DIR = Path(__file__).resolve().parent

MODEL_DIR = (
    BASE_DIR
    / "hasil_tuning"
    / "evaluasi_final"
)

FEATURES = [
    "LME Nickel Stock",
    "LME Aluminium Price",
    "LME Copper Price",
    "LME Zinc Price",
    "Iron Ore Price",
    "Dollar Index",
    "WTI Price",
    "LME Nickel Price Lag 1",
    "LME Nickel Price Lag 2",
    "LME Nickel Price Lag 3",
]

HORIZONS = [1, 2, 3, 4, 5]

MODEL_FILES = {
    1: MODEL_DIR / "model_final_horizon_1.joblib",
    2: MODEL_DIR / "model_final_horizon_2.joblib",
    3: MODEL_DIR / "model_final_horizon_3.joblib",
    4: MODEL_DIR / "model_final_horizon_4.joblib",
    5: MODEL_DIR / "model_final_horizon_5.joblib",
}

EVALUATION = pd.DataFrame({
    "Horizon (hari)": [1, 2, 3, 4, 5],
    "Skema": ["80:20", "80:20", "80:20", "80:20", "75:25"],
    "Jumlah Data Uji": [595, 595, 594, 594, 742],
    "MAE": [
        536.3788, 662.3807, 827.8417, 929.6537, 1044.7177
    ],
    "RMSE": [
        633.8613, 826.1914, 989.3937, 1137.2799, 1184.7256
    ],
    "MAPE (%)": [
        3.3708, 4.0928, 5.1143, 5.6962, 6.4790
    ],
    "R2": [
        0.6975, 0.4861, 0.2605, 0.0229, 0.1313
    ],
})


# ==================================================
# MEMUAT MODEL
# ==================================================

@st.cache_resource
def load_model(path_string):
    return joblib.load(path_string)


def load_nickel_image(filename):
    with Image.open(BASE_DIR / "img" / filename) as image:
        return ImageOps.pad(
            image.convert("RGB"),
            (900, 600),
            method=Image.Resampling.LANCZOS,
            color="#172A32"
        )


def load_company_image(filename):
    with Image.open(BASE_DIR / "img" / filename) as image:
        company_image = image.convert("RGBA")
        company_image.thumbnail(
            (900, 900),
            resample=Image.Resampling.LANCZOS
        )
        canvas = Image.new("RGB", (900, 900), "#172A32")
        position = (
            (canvas.width - company_image.width) // 2,
            (canvas.height - company_image.height) // 2
        )
        canvas.paste(company_image, position, company_image)
        return canvas


def load_circular_portrait(filename):
    with Image.open(BASE_DIR / "img" / filename) as image:
        portrait = ImageOps.fit(
            image.convert("RGBA"),
            (600, 600),
            method=Image.Resampling.LANCZOS
        )
        circular_mask = Image.new("L", portrait.size, 0)
        ImageDraw.Draw(circular_mask).ellipse(
            (0, 0, portrait.width - 1, portrait.height - 1),
            fill=255
        )
        portrait.putalpha(circular_mask)
        return portrait



# ==================================================
# PATH, KONSTANTA, DAN UTILITAS UNTUK PEMBARUAN MODEL
# ==================================================

DATA_DIR = BASE_DIR / "data"
TUNING_DIR = BASE_DIR / "hasil_tuning"
KANDIDAT_DIR = TUNING_DIR / "kandidat"
RIWAYAT_DIR = TUNING_DIR / "riwayat"

DATASET_DASAR_FILE = DATA_DIR / "dataset_dasar.csv"
DATA_TAMBAHAN_FILE = DATA_DIR / "data_tambahan.csv"
PARAMETER_FILE = DATA_DIR / "parameter_terbaik.json"
MODEL_INFO_FILE = MODEL_DIR / "model_info.json"

TARGET = "LME Nickel Price"
EXTERNAL_FEATURES = FEATURES[:7]
LAG_FEATURES = FEATURES[7:]

# Skema pembagian data latih:uji (kronologis)
SCHEMES = {
    "70:30": 0.70,
    "75:25": 0.75,
    "80:20": 0.80,
}

# Skema model final menurut rancangan: skema dengan MAE validasi (CV)
# terendah pada tuning di notebook uji_program. Aplikasi tidak melakukan
# tuning ulang, jadi peta ini hanya diubah setelah tuning di notebook
# diulang (mis. setelah data bertambah banyak).
SKEMA_FINAL = {
    1: "80:20",
    2: "80:20",
    3: "80:20",
    4: "80:20",
    5: "75:25",
}


def clear_model_caches():
    """Kosongkan cache model dan data setelah model final berubah."""
    st.cache_resource.clear()
    st.cache_data.clear()