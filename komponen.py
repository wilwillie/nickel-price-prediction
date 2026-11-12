"""Komponen tampilan yang dipakai bersama halaman Validation dan Admin."""

from datetime import datetime, timedelta, timezone

import pandas as pd

import training as T
from shared import HORIZONS

CATATAN_EVALUASI = (
    "MAE, RMSE, MAPE, dan R² dihitung pada data uji masing-masing "
    "skema, sehingga periode ujinya berbeda (skema 70:30 menguji "
    "periode yang lebih panjang). Tanda ★ menandai skema model final "
    "menurut rancangan (MAE validasi terendah saat tuning), bukan skema "
    "dengan metrik uji terbaik: data uji hanya untuk melaporkan hasil, "
    "tidak untuk memilih model."
)

WIB = timezone(timedelta(hours=7), name="WIB")


def fmt_waktu(iso):
    if not iso:
        return "-"
    try:
        waktu = datetime.fromisoformat(iso)
    except ValueError:
        return str(iso)
    if waktu.tzinfo is None:
        waktu = waktu.replace(tzinfo=timezone.utc)
    return f"{waktu.astimezone(WIB):%d-%m-%Y %H:%M} WIB"


def _angka(nilai, desimal=2):
    if nilai is None or pd.isna(nilai):
        return "-"
    return f"{nilai:,.{desimal}f}"


def _bulat(nilai):
    if nilai is None or pd.isna(nilai):
        return "-"
    return f"{int(nilai):,}"


def tabel_final_terformat(info=None):
    """Model final per horizon sebagai tabel teks siap tampil."""
    tabel = T.tabel_model_final(info)

    return pd.DataFrame({
        "Horizon": tabel["Horizon"],
        "Skema": tabel["Skema"],
        "Data Latih": tabel["Data Latih"].map(_bulat),
        "Data Uji": tabel["Data Uji"].map(_bulat),
        "MAE": tabel["MAE"].map(_angka),
        "RMSE": tabel["RMSE"].map(_angka),
        "MAPE (%)": tabel["MAPE (%)"].map(_angka),
        "R²": tabel["R2"].map(lambda x: _angka(x, 4)),
    })


def tabel_evaluasi_terformat(hasil):
    """Evaluasi 15 kandidat sebagai tabel teks siap tampil."""
    rancangan = T.rekomendasi_skema()

    hasil = hasil.sort_values(["Horizon", "Skema"]).reset_index(drop=True)

    return pd.DataFrame({
        "Horizon": hasil["Horizon"].map(lambda h: f"H+{h}"),
        "Skema": hasil["Skema"],
        "Data Latih": hasil["Data Latih"].map(_bulat),
        "Data Uji": hasil["Data Uji"].map(_bulat),
        "MAE": hasil["MAE"].map(_angka),
        "RMSE": hasil["RMSE"].map(_angka),
        "MAPE (%)": hasil["MAPE (%)"].map(_angka),
        "R²": hasil["R2"].map(lambda x: _angka(x, 4)),
        "★ Skema rancangan": [
            "★" if rancangan[int(h)] == s else ""
            for h, s in zip(hasil["Horizon"], hasil["Skema"])
        ],
    })


def teks_versi(info):
    """Satu baris keterangan versi model final."""
    bagian = [f"Versi {info.get('versi', 1)}"]

    if info.get("diperbarui_pada"):
        bagian.append(f"diperbarui {fmt_waktu(info['diperbarui_pada'])}")

    if info.get("keterangan"):
        bagian.append(info["keterangan"])

    return " · ".join(bagian)


def teks_kandidat(meta):
    return (
        f"Dilatih {fmt_waktu(meta['dilatih_pada'])} dengan "
        f"{meta['n_data_total']:,} data "
        f"({meta['n_data_tambahan']:,} di antaranya data tambahan); "
        f"data terakhir {meta['tanggal_data_terakhir']}."
    )