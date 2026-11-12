"""
Pengelolaan data tambahan, pelatihan ulang model, dan penggantian
model final.

Alur singkat:
1. Pengguna menambah data baru (halaman Validation).
2. Data digabung dengan dataset dasar, lalu 15 model dilatih
   (3 skema x 5 horizon) sebagai KANDIDAT beserta evaluasinya.
3. Admin memilih skema per horizon dan menjadikannya model final
   (halaman Admin -> Update Model). Versi sebelumnya dicadangkan.

Hyperparameter memakai hasil tuning awal (data/parameter_terbaik.json);
pencarian grid tidak diulang pada setiap penambahan data.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

import catboost
import joblib
import numpy as np
import pandas as pd
from catboost import CatBoostRegressor

from shared import (
    DATA_DIR,
    DATA_TAMBAHAN_FILE,
    DATASET_DASAR_FILE,
    EVALUATION,
    EXTERNAL_FEATURES,
    FEATURES,
    HORIZONS,
    KANDIDAT_DIR,
    LAG_FEATURES,
    MODEL_DIR,
    MODEL_INFO_FILE,
    PARAMETER_FILE,
    RIWAYAT_DIR,
    SCHEMES,
    SKEMA_FINAL,
    TARGET,
)

# Kolom yang diisi pengguna; lag dihitung otomatis.
KOLOM_INPUT = ["date", TARGET] + EXTERNAL_FEATURES

# Urutan kolom dataset lengkap (sama dengan dataset_bersih_lag.xlsx).
KOLOM_DATASET = ["date", TARGET] + EXTERNAL_FEATURES + LAG_FEATURES

KOLOM_TAMBAHAN = KOLOM_INPUT + ["ditambahkan_pada"]

NAMA_METRIK = ["MAE", "RMSE", "MAPE (%)", "R2"]
WIB = timezone(timedelta(hours=7), name="WIB")


class DataTidakValid(Exception):
    """Data yang dimasukkan tidak lolos pemeriksaan."""

    def __init__(self, pesan):
        self.pesan = list(pesan)
        super().__init__("; ".join(self.pesan))


# ==================================================
# UTILITAS BERKAS
# ==================================================

def _sekarang_iso():
    return datetime.now(WIB).isoformat(timespec="seconds")


def _slug(skema):
    return skema.replace(":", "")


@contextmanager
def kunci_data(tunggu=60, basi=900):
    """
    Kunci sederhana berbasis berkas agar penambahan data, pelatihan,
    dan penggantian model tidak berjalan bersamaan.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / ".proses.lock"
    mulai = time.time()

    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(time.time()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > basi:
                    path.unlink(missing_ok=True)
                    continue
            except FileNotFoundError:
                continue

            if time.time() - mulai > tunggu:
                raise TimeoutError(
                    "Sedang ada proses pembaruan lain. "
                    "Coba lagi beberapa saat."
                )
            time.sleep(0.2)

    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def _tulis_csv_atomik(df, path):
    sementara = path.with_name(path.name + ".tmp")
    df.to_csv(sementara, index=False)
    os.replace(sementara, path)


def _tulis_json_atomik(obj, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    sementara = path.with_name(path.name + ".tmp")
    with open(sementara, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
    os.replace(sementara, path)


def _salin_atomik(sumber, tujuan):
    tujuan.parent.mkdir(parents=True, exist_ok=True)
    sementara = tujuan.with_name(tujuan.name + ".tmp")
    shutil.copy2(sumber, sementara)
    os.replace(sementara, tujuan)


# ==================================================
# DATA
# ==================================================

def baca_dasar():
    df = pd.read_csv(DATASET_DASAR_FILE, parse_dates=["date"])
    return df.sort_values("date").reset_index(drop=True)


def baca_tambahan():
    """Data tambahan mentah (tanpa kolom lag)."""
    if (
        not DATA_TAMBAHAN_FILE.exists()
        or DATA_TAMBAHAN_FILE.stat().st_size == 0
    ):
        return pd.DataFrame(columns=KOLOM_TAMBAHAN)

    df = pd.read_csv(DATA_TAMBAHAN_FILE, parse_dates=["date"])
    return df.sort_values("date").reset_index(drop=True)


def muat_dataset_gabungan():
    """
    Dataset dasar + data tambahan. Lag harga nikel data tambahan
    dihitung ulang dari urutan seluruh data sehingga tetap konsisten
    walaupun ada baris tambahan yang dihapus.
    """
    dasar = baca_dasar()
    tambahan = baca_tambahan()

    if tambahan.empty:
        return dasar.copy()

    n_dasar = len(dasar)
    harga = pd.concat(
        [dasar[TARGET], tambahan[TARGET]], ignore_index=True
    ).astype(float)

    tambahan = tambahan.copy()
    for k in (1, 2, 3):
        tambahan[f"LME Nickel Price Lag {k}"] = (
            harga.shift(k).iloc[n_dasar:].to_numpy()
        )

    gabungan = pd.concat(
        [dasar[KOLOM_DATASET], tambahan[KOLOM_DATASET]],
        ignore_index=True,
    )
    gabungan = gabungan.sort_values("date").reset_index(drop=True)

    if gabungan["date"].duplicated().any():
        raise ValueError("Ada tanggal ganda pada data gabungan.")

    return gabungan


def sidik_dataset(df):
    """Sidik jari isi dataset, dipakai untuk mendeteksi kandidat usang."""
    nilai = pd.util.hash_pandas_object(
        df[KOLOM_DATASET], index=False
    ).to_numpy()
    return hashlib.sha256(nilai.tobytes()).hexdigest()[:16]


def ringkasan_data():
    dasar = baca_dasar()
    tambahan = baca_tambahan()
    gabungan = muat_dataset_gabungan()

    return {
        "n_dasar": len(dasar),
        "n_tambahan": len(tambahan),
        "n_total": len(gabungan),
        "tanggal_awal": gabungan["date"].min(),
        "tanggal_akhir": gabungan["date"].max(),
    }


def _ambang_perubahan(dasar):
    """
    Ambang peringatan perubahan harian: 1,5 x persentil ke-99,9 dari
    perubahan harian absolut pada data historis tiap variabel.
    """
    kolom = [TARGET] + EXTERNAL_FEATURES
    perubahan = (
        dasar[kolom].pct_change().abs()
        .replace([np.inf, -np.inf], np.nan)
    )
    return (perubahan.quantile(0.999) * 100 * 1.5).to_dict()


def _urai_tanggal(nilai):
    """Teks harus berformat YYYY-MM-DD; tipe tanggal lain diterima apa adanya."""
    if isinstance(nilai, str):
        try:
            return pd.to_datetime(nilai.strip(), format="%Y-%m-%d")
        except (ValueError, TypeError):
            return pd.NaT
    return pd.to_datetime(nilai, errors="coerce")


def periksa_baris_baru(df_input, acuan=None, hari_ini=None):
    """
    Periksa baris data baru.

    Mengembalikan (galat, peringatan, bersih):
    - galat: masalah yang harus diperbaiki sebelum data disimpan.
    - peringatan: hal yang sebaiknya dicek, perlu konfirmasi pengguna.
    - bersih: baris valid lengkap dengan kolom lag (urut tanggal).
    """
    kosong = pd.DataFrame(columns=KOLOM_DATASET)

    if df_input is None or len(df_input) == 0:
        return [], [], kosong

    kolom_hilang = [k for k in KOLOM_INPUT if k not in df_input.columns]
    if kolom_hilang:
        return (
            [f"Kolom belum lengkap: {', '.join(kolom_hilang)}."],
            [],
            kosong,
        )

    df = df_input[KOLOM_INPUT].copy().reset_index(drop=True)
    df = df.dropna(how="all")

    if df.empty:
        return [], [], kosong

    if acuan is None:
        acuan = muat_dataset_gabungan()

    hari_ini = hari_ini or date.today()
    galat, peringatan = [], []

    # ---- kelengkapan dan tipe data -------------------------------
    angka = df.drop(columns="date").apply(pd.to_numeric, errors="coerce")
    tanggal = pd.Series(
        [_urai_tanggal(v) for v in df["date"]], index=df.index
    )

    for idx in df.index:
        nomor = idx + 1

        if pd.isna(tanggal[idx]):
            galat.append(
                f"Baris {nomor}: tanggal harus diisi dengan format "
                "YYYY-MM-DD (contoh: 2026-10-12)."
            )

        belum = [
            k for k in angka.columns if not np.isfinite(angka.at[idx, k])
        ]
        if belum:
            galat.append(
                f"Baris {nomor}: belum diisi atau bukan angka yang "
                f"valid ({', '.join(belum)})."
            )

    if galat:
        return galat, [], kosong

    # ---- aturan nilai (sama dengan halaman Prediction) -----------
    for idx in df.index:
        nomor = idx + 1
        nol = [k for k in angka.columns if angka.at[idx, k] == 0]
        negatif = [
            k for k in angka.columns
            if angka.at[idx, k] < 0 and k != "WTI Price"
        ]

        if nol:
            galat.append(
                f"Baris {nomor}: nilai tidak boleh nol ({', '.join(nol)})."
            )
        if negatif:
            galat.append(
                f"Baris {nomor}: nilai negatif hanya diperbolehkan pada "
                f"WTI Price ({', '.join(negatif)})."
            )

    # ---- aturan tanggal -----------------------------------------
    terakhir = acuan["date"].max()

    if tanggal.dt.normalize().duplicated().any():
        galat.append("Ada tanggal ganda pada data yang dimasukkan.")

    for idx in df.index:
        nomor = idx + 1
        tgl = tanggal[idx].normalize()

        if tgl.dayofweek >= 5:
            galat.append(
                f"Baris {nomor}: {tgl:%d-%m-%Y} jatuh pada akhir pekan. "
                "Data hanya mencakup hari perdagangan."
            )
        if tgl.date() > hari_ini:
            galat.append(
                f"Baris {nomor}: {tgl:%d-%m-%Y} berada di masa depan."
            )
        if tgl <= terakhir:
            galat.append(
                f"Baris {nomor}: tanggal harus setelah tanggal data "
                f"terakhir ({terakhir:%d-%m-%Y})."
            )

    if galat:
        return galat, [], kosong

    # ---- urutkan, lalu periksa peringatan ------------------------
    df = df.assign(date=tanggal.dt.normalize())
    df[angka.columns] = angka
    df["_nomor"] = df.index + 1  # nomor baris asli di tabel isian
    df = df.sort_values("date").reset_index(drop=True)

    ambang = _ambang_perubahan(baca_dasar())
    sebelumnya = acuan.iloc[-1]
    tgl_sebelumnya = acuan["date"].iloc[-1]

    for _, baris in df.iterrows():
        nomor = int(baris["_nomor"])

        terlewat = int(np.busday_count(
            (tgl_sebelumnya + pd.Timedelta(days=1)).date(),
            baris["date"].date(),
        ))
        if terlewat >= 3:
            peringatan.append(
                f"Baris {nomor}: ada {terlewat} hari kerja antara "
                f"{tgl_sebelumnya:%d-%m-%Y} dan {baris['date']:%d-%m-%Y} "
                "yang tidak ada di data. Pastikan itu memang hari "
                "libur, atau tambahkan data hari tersebut lebih dulu."
            )

        for kolom in [TARGET] + EXTERNAL_FEATURES:
            lama = float(sebelumnya[kolom])
            baru = float(baris[kolom])

            if lama == 0:
                continue

            persen = (baru - lama) / abs(lama) * 100

            if abs(persen) > ambang[kolom]:
                peringatan.append(
                    f"Baris {nomor}: {kolom} berubah {persen:+.1f}% "
                    f"dari {tgl_sebelumnya:%d-%m-%Y}, melebihi ambang "
                    f"{ambang[kolom]:.1f}% (1,5 x perubahan harian "
                    "ekstrem pada data historis). Periksa salah ketik "
                    "atau salah satuan."
                )

        sebelumnya = baris
        tgl_sebelumnya = baris["date"]

    # ---- hitung lag dari harga hari-hari sebelumnya --------------
    harga = pd.concat(
        [acuan[TARGET].astype(float), df[TARGET].astype(float)],
        ignore_index=True,
    )
    n_acuan = len(acuan)

    for k in (1, 2, 3):
        df[f"LME Nickel Price Lag {k}"] = (
            harga.shift(k).iloc[n_acuan:].to_numpy()
        )

    return galat, peringatan, df[KOLOM_DATASET]


def _simpan_tambahan(bersih):
    baru = bersih[KOLOM_INPUT].copy()
    baru[[TARGET] + EXTERNAL_FEATURES] = baru[
        [TARGET] + EXTERNAL_FEATURES
    ].astype(float).round(6)
    baru["ditambahkan_pada"] = _sekarang_iso()

    lama = baca_tambahan()
    gabung = (
        baru if lama.empty
        else pd.concat([lama[KOLOM_TAMBAHAN], baru], ignore_index=True)
    )
    gabung = gabung.sort_values("date").reset_index(drop=True)
    gabung["date"] = pd.to_datetime(gabung["date"]).dt.strftime("%Y-%m-%d")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _tulis_csv_atomik(gabung, DATA_TAMBAHAN_FILE)


def _tambah_internal(df_input, konfirmasi_peringatan):
    acuan = muat_dataset_gabungan()
    galat, peringatan, bersih = periksa_baris_baru(df_input, acuan)

    if galat:
        raise DataTidakValid(galat)

    if bersih.empty:
        raise DataTidakValid(["Belum ada baris data yang diisi."])

    if peringatan and not konfirmasi_peringatan:
        raise DataTidakValid(
            ["Ada peringatan yang belum dikonfirmasi."] + peringatan
        )

    _simpan_tambahan(bersih)
    return bersih


def tambah_data(df_input, konfirmasi_peringatan=False):
    """Simpan baris baru (tanpa melatih model)."""
    with kunci_data():
        return _tambah_internal(df_input, konfirmasi_peringatan)


def hapus_data_tambahan(daftar_tanggal):
    """Hapus data tambahan berdasarkan tanggal (khusus admin)."""
    tanggal = {pd.Timestamp(t).normalize() for t in daftar_tanggal}

    with kunci_data():
        tambahan = baca_tambahan()
        if tambahan.empty:
            return 0

        tersisa = tambahan[~tambahan["date"].isin(tanggal)].copy()
        terhapus = len(tambahan) - len(tersisa)

        tersisa["date"] = pd.to_datetime(
            tersisa["date"]
        ).dt.strftime("%Y-%m-%d")
        _tulis_csv_atomik(tersisa[KOLOM_TAMBAHAN], DATA_TAMBAHAN_FILE)

    return terhapus


def dataset_gabungan_csv():
    df = muat_dataset_gabungan().copy()
    df["date"] = df["date"].dt.strftime("%Y-%m-%d")
    return df.to_csv(index=False).encode("utf-8")


# ==================================================
# PELATIHAN
# ==================================================

def muat_parameter():
    if not PARAMETER_FILE.exists():
        raise FileNotFoundError(
            f"File parameter tuning tidak ditemukan: {PARAMETER_FILE}"
        )

    with open(PARAMETER_FILE, encoding="utf-8") as f:
        mentah = json.load(f)

    parameter = {}
    for kunci, nilai in mentah.items():
        h, skema = kunci.split("|")
        parameter[(int(h), skema)] = nilai

    kurang = [
        (h, s) for h in HORIZONS for s in SCHEMES
        if (h, s) not in parameter
    ]
    if kurang:
        raise ValueError(f"Parameter tuning belum lengkap: {kurang}")

    return parameter


def siapkan_split(df, horizon, skema):
    """
    Pembagian kronologis yang sama dengan notebook uji_program:
    target = harga h hari perdagangan ke depan, dengan jeda sebesar
    horizon antara data latih dan data uji.
    """
    data_h = df.copy()
    data_h["target_horizon"] = df[TARGET].shift(-horizon)
    data_h["tanggal_target"] = df["date"].shift(-horizon)
    data_h = data_h.dropna(subset=["target_horizon"]).reset_index(drop=True)

    n_batas = int(len(data_h) * SCHEMES[skema])
    n_akhir_latih = n_batas - horizon

    if n_akhir_latih <= 0 or n_batas >= len(data_h):
        raise ValueError(
            f"Data tidak cukup untuk horizon {horizon}, skema {skema}."
        )

    X = data_h[FEATURES]
    y = data_h["target_horizon"]

    return {
        "X_latih": X.iloc[:n_akhir_latih],
        "y_latih": y.iloc[:n_akhir_latih],
        "X_uji": X.iloc[n_batas:],
        "y_uji": y.iloc[n_batas:],
        "tgl_target_uji": data_h["tanggal_target"].iloc[n_batas:],
    }


def hitung_metrik(aktual, prediksi):
    aktual = np.asarray(aktual, dtype=float)
    prediksi = np.asarray(prediksi, dtype=float)
    selisih = aktual - prediksi

    sst = float(((aktual - aktual.mean()) ** 2).sum())

    return {
        "MAE": float(np.abs(selisih).mean()),
        "RMSE": float(np.sqrt((selisih ** 2).mean())),
        "MAPE (%)": float(
            (np.abs(selisih) / np.abs(aktual)).mean() * 100
        ),
        "R2": float(1 - (selisih ** 2).sum() / sst) if sst > 0 else np.nan,
    }


def _latih_internal():
    df = muat_dataset_gabungan()
    parameter = muat_parameter()

    sementara = KANDIDAT_DIR.with_name(KANDIDAT_DIR.name + ".__baru__")
    if sementara.exists():
        shutil.rmtree(sementara)
    sementara.mkdir(parents=True)

    baris = []
    validasi = {}

    for h in HORIZONS:
        for skema in SCHEMES:
            sp = siapkan_split(df, h, skema)

            model = CatBoostRegressor(
                loss_function="RMSE",
                random_seed=42,
                verbose=0,
                allow_writing_files=False,
                thread_count=-1,
                **parameter[(h, skema)],
            )
            model.fit(sp["X_latih"], sp["y_latih"])

            prediksi = np.asarray(model.predict(sp["X_uji"])).reshape(-1)
            aktual = sp["y_uji"].to_numpy()
            metrik = hitung_metrik(aktual, prediksi)

            tabel_validasi = pd.DataFrame({
                "Tanggal": pd.to_datetime(
                    sp["tgl_target_uji"]
                ).dt.strftime("%Y-%m-%d").to_numpy(),
                "Aktual": aktual,
                "Prediksi": prediksi,
            })
            validasi[(h, skema)] = tabel_validasi

            tabel_importance = pd.DataFrame({
                "Fitur": list(model.feature_names_),
                "Importance": model.get_feature_importance(
                    type="FeatureImportance"
                ),
            }).sort_values("Importance", ascending=False)

            slug = _slug(skema)
            joblib.dump(model, sementara / f"model_h{h}_{slug}.joblib")
            tabel_validasi.to_csv(
                sementara / f"validasi_h{h}_{slug}.csv", index=False
            )
            tabel_importance.to_csv(
                sementara / f"importance_h{h}_{slug}.csv", index=False
            )

            baris.append({
                "Horizon": h,
                "Skema": skema,
                "Data Latih": len(sp["X_latih"]),
                "Data Uji": len(sp["X_uji"]),
                **metrik,
                "Uji Awal": tabel_validasi["Tanggal"].iloc[0],
                "Uji Akhir": tabel_validasi["Tanggal"].iloc[-1],
            })

    hasil = pd.DataFrame(baris)

    # Pembanding yang adil: semua skema diuji pada jendela tanggal
    # yang sama (tanggal uji yang dimiliki ketiga skema).
    hasil["MAE (jendela sama)"] = np.nan
    hasil["RMSE (jendela sama)"] = np.nan
    hasil["Data Jendela Sama"] = 0

    for h in HORIZONS:
        himpunan = [
            set(validasi[(h, s)]["Tanggal"]) for s in SCHEMES
        ]
        bersama = set.intersection(*himpunan)

        for skema in SCHEMES:
            tabel = validasi[(h, skema)]
            sub = tabel[tabel["Tanggal"].isin(bersama)]
            m = hitung_metrik(sub["Aktual"], sub["Prediksi"])

            mask = (hasil["Horizon"] == h) & (hasil["Skema"] == skema)
            hasil.loc[mask, "MAE (jendela sama)"] = m["MAE"]
            hasil.loc[mask, "RMSE (jendela sama)"] = m["RMSE"]
            hasil.loc[mask, "Data Jendela Sama"] = len(sub)

    ringkas = ringkasan_data()
    meta = {
        "dilatih_pada": _sekarang_iso(),
        "sidik_data": sidik_dataset(df),
        "n_data_total": int(ringkas["n_total"]),
        "n_data_tambahan": int(ringkas["n_tambahan"]),
        "tanggal_data_terakhir": ringkas["tanggal_akhir"].strftime(
            "%Y-%m-%d"
        ),
        "versi_catboost": catboost.__version__,
        "parameter": {
            f"{h}|{s}": parameter[(h, s)] for h in HORIZONS for s in SCHEMES
        },
    }

    hasil.to_csv(sementara / "hasil_evaluasi.csv", index=False)
    _tulis_json_atomik(meta, sementara / "meta.json")

    if KANDIDAT_DIR.exists():
        shutil.rmtree(KANDIDAT_DIR)
    os.replace(sementara, KANDIDAT_DIR)

    return hasil, meta


def latih_semua_skema():
    """Latih 15 model kandidat (3 skema x 5 horizon) dengan semua data."""
    with kunci_data():
        return _latih_internal()


def tambah_dan_latih(df_input, konfirmasi_peringatan=False):
    """
    Simpan data baru lalu latih model kandidat. Jika pelatihan gagal,
    data yang baru disimpan dikembalikan seperti semula.
    """
    with kunci_data():
        muat_parameter()  # gagal lebih awal jika parameter tidak ada

        cadangan = (
            DATA_TAMBAHAN_FILE.read_bytes()
            if DATA_TAMBAHAN_FILE.exists() else None
        )

        try:
            bersih = _tambah_internal(df_input, konfirmasi_peringatan)
            hasil, meta = _latih_internal()
        except DataTidakValid:
            raise
        except Exception:
            if cadangan is None:
                DATA_TAMBAHAN_FILE.unlink(missing_ok=True)
            else:
                DATA_TAMBAHAN_FILE.write_bytes(cadangan)
            raise

        return bersih, hasil, meta


def muat_hasil_kandidat():
    """Hasil pelatihan kandidat terakhir: (tabel evaluasi, meta)."""
    file_hasil = KANDIDAT_DIR / "hasil_evaluasi.csv"
    file_meta = KANDIDAT_DIR / "meta.json"

    if not file_hasil.exists() or not file_meta.exists():
        return None, None

    with open(file_meta, encoding="utf-8") as f:
        meta = json.load(f)

    return pd.read_csv(file_hasil), meta


def kandidat_usang(meta):
    """True bila data berubah sejak kandidat dilatih."""
    return meta.get("sidik_data") != sidik_dataset(muat_dataset_gabungan())


def rekomendasi_skema(hasil=None):
    """
    Skema yang direkomendasikan per horizon = skema model final pada
    rancangan (MAE validasi terendah saat tuning di notebook).

    Sengaja TIDAK dihitung dari metrik data uji: memilih skema dengan
    metrik uji terbaik membuat data uji ikut menentukan model (bocor),
    dan aplikasi tidak menjalankan tuning ulang sehingga MAE validasi
    tidak dapat dihitung di sini. Parameter `hasil` dipertahankan agar
    pemanggil lama tetap berfungsi.
    """
    return dict(SKEMA_FINAL)


# ==================================================
# MODEL FINAL: INFORMASI, PENGGANTIAN, RIWAYAT
# ==================================================

def _nama_berkas_final(h):
    return [
        MODEL_DIR / f"model_final_horizon_{h}.joblib",
        MODEL_DIR / f"validasi_horizon_{h}.csv",
        MODEL_DIR / f"feature_importance_horizon_{h}.csv",
    ]


def _berkas_kandidat(h, skema):
    slug = _slug(skema)
    return [
        KANDIDAT_DIR / f"model_h{h}_{slug}.joblib",
        KANDIDAT_DIR / f"validasi_h{h}_{slug}.csv",
        KANDIDAT_DIR / f"importance_h{h}_{slug}.csv",
    ]


def info_awal_dari_evaluasi():
    """Cadangan bila model_info.json belum ada (model bawaan awal)."""
    horizon = {}
    for _, baris in EVALUATION.iterrows():
        h = int(baris["Horizon (hari)"])
        horizon[str(h)] = {
            "skema": baris["Skema"],
            "n_latih": None,
            "n_uji": int(baris["Jumlah Data Uji"]),
            "MAE": float(baris["MAE"]),
            "RMSE": float(baris["RMSE"]),
            "MAPE (%)": float(baris["MAPE (%)"]),
            "R2": float(baris["R2"]),
        }

    return {
        "versi": 1,
        "diperbarui_pada": None,
        "keterangan": "Model awal hasil notebook uji_program.",
        "n_data_total": None,
        "n_data_tambahan": 0,
        "tanggal_data_terakhir": None,
        "horizon": horizon,
    }


def muat_model_info():
    if MODEL_INFO_FILE.exists():
        with open(MODEL_INFO_FILE, encoding="utf-8") as f:
            return json.load(f)
    return info_awal_dari_evaluasi()


def tabel_model_final(info=None):
    """Ringkasan model final per horizon untuk ditampilkan."""
    info = info or muat_model_info()
    baris = []

    for h in HORIZONS:
        d = info["horizon"].get(str(h))
        if d is None:
            continue

        baris.append({
            "Horizon": f"H+{h}",
            "Skema": d["skema"],
            "Data Latih": d.get("n_latih"),
            "Data Uji": d.get("n_uji"),
            "MAE": d.get("MAE"),
            "RMSE": d.get("RMSE"),
            "MAPE (%)": d.get("MAPE (%)"),
            "R2": d.get("R2"),
        })

    return pd.DataFrame(baris)


def cadangkan_model_final():
    """Salin model final saat ini ke folder riwayat; kembalikan namanya."""
    RIWAYAT_DIR.mkdir(parents=True, exist_ok=True)

    nama = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    tujuan = RIWAYAT_DIR / nama
    urut = 1
    while tujuan.exists():
        urut += 1
        tujuan = RIWAYAT_DIR / f"{nama}_{urut}"
    tujuan.mkdir()

    for h in HORIZONS:
        for berkas in _nama_berkas_final(h):
            if berkas.exists():
                shutil.copy2(berkas, tujuan / berkas.name)

    _tulis_json_atomik(muat_model_info(), tujuan / "model_info.json")

    return tujuan.name


def jadikan_model_final(pilihan, keterangan=""):
    """
    Jadikan kandidat sebagai model final.

    pilihan: {horizon: skema}, harus mencakup seluruh horizon.
    """
    with kunci_data():
        hasil, meta = muat_hasil_kandidat()

        if hasil is None:
            raise ValueError("Belum ada model kandidat.")

        if kandidat_usang(meta):
            raise ValueError(
                "Data berubah sejak kandidat dilatih. "
                "Latih ulang kandidat terlebih dahulu."
            )

        if sorted(pilihan) != sorted(HORIZONS):
            raise ValueError("Skema harus dipilih untuk semua horizon.")

        for h in HORIZONS:
            if pilihan[h] not in SCHEMES:
                raise ValueError(f"Skema tidak dikenal: {pilihan[h]}")
            for berkas in _berkas_kandidat(h, pilihan[h]):
                if not berkas.exists():
                    raise FileNotFoundError(
                        f"Berkas kandidat tidak ditemukan: {berkas.name}"
                    )

        info_lama = muat_model_info()
        nama_cadangan = cadangkan_model_final()

        horizon = {}
        for h in HORIZONS:
            skema = pilihan[h]
            baris = hasil[
                (hasil["Horizon"] == h) & (hasil["Skema"] == skema)
            ].iloc[0]

            for sumber, tujuan in zip(
                _berkas_kandidat(h, skema), _nama_berkas_final(h)
            ):
                _salin_atomik(sumber, tujuan)

            horizon[str(h)] = {
                "skema": skema,
                "n_latih": int(baris["Data Latih"]),
                "n_uji": int(baris["Data Uji"]),
                "MAE": float(baris["MAE"]),
                "RMSE": float(baris["RMSE"]),
                "MAPE (%)": float(baris["MAPE (%)"]),
                "R2": float(baris["R2"]),
                "uji_awal": baris["Uji Awal"],
                "uji_akhir": baris["Uji Akhir"],
                "parameter": meta["parameter"][f"{h}|{skema}"],
            }

        info_baru = {
            "versi": int(info_lama.get("versi", 1)) + 1,
            "diperbarui_pada": _sekarang_iso(),
            "keterangan": keterangan or "Diperbarui oleh admin.",
            "n_data_total": meta["n_data_total"],
            "n_data_tambahan": meta["n_data_tambahan"],
            "tanggal_data_terakhir": meta["tanggal_data_terakhir"],
            "cadangan_sebelumnya": nama_cadangan,
            "horizon": horizon,
        }
        _tulis_json_atomik(info_baru, MODEL_INFO_FILE)

        return info_baru


def daftar_riwayat():
    """Daftar cadangan model final, terbaru lebih dulu."""
    if not RIWAYAT_DIR.exists():
        return []

    hasil = []
    for folder in sorted(RIWAYAT_DIR.iterdir(), reverse=True):
        file_info = folder / "model_info.json"
        if not folder.is_dir() or not file_info.exists():
            continue

        with open(file_info, encoding="utf-8") as f:
            info = json.load(f)

        hasil.append({
            "nama": folder.name,
            "versi": info.get("versi"),
            "diperbarui_pada": info.get("diperbarui_pada"),
            "n_data_total": info.get("n_data_total"),
            "skema": {
                int(h): d["skema"] for h, d in info["horizon"].items()
            },
        })

    return hasil


def pulihkan_riwayat(nama):
    """Kembalikan model final ke salah satu cadangan."""
    with kunci_data():
        asal = RIWAYAT_DIR / nama

        if not asal.is_dir() or not (asal / "model_info.json").exists():
            raise FileNotFoundError("Cadangan tidak ditemukan.")

        for h in HORIZONS:
            for berkas in _nama_berkas_final(h):
                if not (asal / berkas.name).exists():
                    raise FileNotFoundError(
                        f"Cadangan tidak lengkap: {berkas.name}"
                    )

        info_lama = muat_model_info()
        cadangkan_model_final()  # supaya pemulihan pun bisa dibatalkan

        for h in HORIZONS:
            for berkas in _nama_berkas_final(h):
                _salin_atomik(asal / berkas.name, berkas)

        with open(asal / "model_info.json", encoding="utf-8") as f:
            info = json.load(f)

        info["versi"] = int(info_lama.get("versi", 1)) + 1
        info["diperbarui_pada"] = _sekarang_iso()
        info["keterangan"] = f"Dipulihkan dari cadangan {nama}."
        _tulis_json_atomik(info, MODEL_INFO_FILE)

        return info