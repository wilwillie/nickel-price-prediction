"""
Analisis feature importance per horizon.

Seluruh teks disusun otomatis dari nilai importance model final yang
sedang aktif, sehingga tetap sesuai ketika model diperbarui admin.
Feature importance adalah kontribusi relatif fitur dalam model,
bukan hubungan sebab-akibat.
"""

import pandas as pd

from shared import EXTERNAL_FEATURES, LAG_FEATURES

NAMA_LAG = "Riwayat harga nikel"

GRUP_EKSTERNAL = {
    "Logam industri": [
        "LME Copper Price",
        "LME Zinc Price",
        "LME Aluminium Price",
    ],
    "Persediaan & bahan baku baja": [
        "LME Nickel Stock",
        "Iron Ore Price",
    ],
    "Makro & energi": [
        "Dollar Index",
        "WTI Price",
    ],
}

KELOMPOK_FITUR = {
    fitur: grup
    for grup, daftar in GRUP_EKSTERNAL.items()
    for fitur in daftar
}
KELOMPOK_FITUR.update({fitur: NAMA_LAG for fitur in LAG_FEATURES})

CATATAN_ANALISIS = (
    "Feature importance menunjukkan kontribusi relatif fitur dalam "
    "model, bukan hubungan sebab-akibat dan bukan arah pengaruh. "
    "Importance yang kecil tidak otomatis berarti variabel tidak "
    "berguna: informasinya dapat tumpang tindih dengan riwayat harga "
    "nikel. Ketiga lag harga nikel saling berkorelasi sangat tinggi, "
    "sehingga pembagian importance di antara ketiganya sebaiknya "
    "dibaca sebagai satu kelompok."
)


def _daftar(item):
    item = list(item)
    if not item:
        return ""
    if len(item) == 1:
        return item[0]
    if len(item) == 2:
        return f"{item[0]} dan {item[1]}"
    return ", ".join(item[:-1]) + f", dan {item[-1]}"


def _kategori(persen):
    # dibulatkan agar konsisten dengan angka yang tampil (2 desimal)
    persen = round(persen, 2)
    if persen >= 3:
        return "Relatif lebih besar"
    if persen >= 1:
        return "Kecil"
    return "Sangat kecil"


def siapkan_importance(fi):
    """Normalisasi ke persen, beri peringkat dan kelompok."""
    d = fi[["Fitur", "Importance"]].copy()
    total = d["Importance"].sum()
    d["Persen"] = d["Importance"] / total * 100
    d = d.sort_values("Persen", ascending=False).reset_index(drop=True)
    d["Peringkat"] = d.index + 1
    d["Kelompok"] = d["Fitur"].map(
        lambda f: KELOMPOK_FITUR.get(f, "Lainnya")
    )
    return d


def _eksternal(d):
    return d[d["Fitur"].isin(EXTERNAL_FEATURES)].copy()


def _total_lag(d):
    return float(d.loc[d["Fitur"].isin(LAG_FEATURES), "Persen"].sum())


def analisis_horizon(horizon, fi, fi_sebelumnya=None):
    """
    Analisis satu horizon.

    Mengembalikan {"poin": [markdown], "tabel": DataFrame teks}.
    fi_sebelumnya: importance horizon sebelumnya (opsional) untuk
    perbandingan.
    """
    d = siapkan_importance(fi)
    n_fitur = len(d)
    ekst = _eksternal(d)

    lag_total = _total_lag(d)
    ekst_total = float(ekst["Persen"].sum())
    teratas = d.iloc[0]

    # ---- 1. gambaran umum ---------------------------------------
    if lag_total >= 80:
        tingkat = "sangat didominasi oleh"
    elif lag_total >= 60:
        tingkat = "didominasi oleh"
    else:
        tingkat = "tidak didominasi oleh"

    poin = [
        f"**Gambaran umum.** Pada H+{horizon}, model {tingkat} riwayat "
        f"harga nikel: ketiga lag bersama-sama menyumbang "
        f"**{lag_total:.2f}%** dari total importance "
        f"(fitur tunggal terbesar: {teratas['Fitur']}, "
        f"{teratas['Persen']:.2f}%). Tujuh variabel eksternal "
        f"menyumbang **{ekst_total:.2f}%** sisanya."
    ]

    # ---- 2. variabel eksternal ----------------------------------
    ekst_urut = ekst.sort_values("Persen", ascending=False)
    tiga = ekst_urut.head(3)

    kalimat = (
        f"**Variabel eksternal.** {tiga.iloc[0]['Fitur']} paling "
        f"besar ({tiga.iloc[0]['Persen']:.2f}%, peringkat "
        f"{int(tiga.iloc[0]['Peringkat'])} dari {n_fitur})"
    )
    if len(tiga) >= 3:
        kalimat += (
            f", diikuti {tiga.iloc[1]['Fitur']} "
            f"({tiga.iloc[1]['Persen']:.2f}%) dan "
            f"{tiga.iloc[2]['Fitur']} ({tiga.iloc[2]['Persen']:.2f}%)."
        )
    else:
        kalimat += "."

    kecil = ekst_urut[ekst_urut["Persen"].round(2) < 1]["Fitur"].tolist()
    if len(kecil) == 1:
        kalimat += f" {kecil[0]} berada di bawah 1%."
    elif kecil:
        kalimat += (
            f" {_daftar(kecil)} masing-masing berada di bawah 1%."
        )
    terkecil = ekst_urut.iloc[-1]
    if len(kecil) != 1:
        kalimat += (
            f" Yang terkecil adalah {terkecil['Fitur']} "
            f"({terkecil['Persen']:.2f}%)."
        )
    poin.append(kalimat)

    # ---- 3. menurut kelompok ------------------------------------
    grup = (
        ekst.groupby("Kelompok")["Persen"].sum()
        .sort_values(ascending=False)
    )
    bagian = [f"{nama} ({nilai:.2f}%)" for nama, nilai in grup.items()]
    poin.append(
        f"**Menurut kelompok.** Di antara variabel eksternal, kelompok "
        f"{bagian[0]} paling besar kontribusinya"
        + (f", disusul {_daftar(bagian[1:])}." if len(bagian) > 1 else ".")
    )

    # ---- 4. perbandingan dengan horizon sebelumnya --------------
    delta = None
    if fi_sebelumnya is None:
        poin.append(
            f"**Perbandingan.** H+{horizon} menjadi acuan untuk "
            "membandingkan horizon berikutnya."
        )
    else:
        prev = siapkan_importance(fi_sebelumnya)
        ekst_prev = _eksternal(prev)
        total_prev = float(ekst_prev["Persen"].sum())

        gabung = ekst.merge(
            ekst_prev[["Fitur", "Persen", "Peringkat"]],
            on="Fitur",
            suffixes=("", "_sebelumnya"),
        )
        gabung["Selisih"] = gabung["Persen"] - gabung["Persen_sebelumnya"]
        delta = gabung.set_index("Fitur")["Selisih"]

        selisih_total = ekst_total - total_prev
        if abs(selisih_total) < 0.1:
            arah = "relatif sama"
        elif selisih_total > 0:
            arah = f"naik {selisih_total:.2f} poin"
        else:
            arah = f"turun {abs(selisih_total):.2f} poin"

        kalimat = (
            f"**Dibanding H+{horizon - 1}.** Total kontribusi variabel "
            f"eksternal {arah} (dari {total_prev:.2f}% menjadi "
            f"{ekst_total:.2f}%)."
        )

        pindah = gabung.loc[gabung["Selisih"].abs().idxmax()]
        if abs(pindah["Selisih"]) >= 0.1:
            naik_turun = "naik" if pindah["Selisih"] > 0 else "turun"
            kalimat += (
                f" Perubahan terbesar ada pada {pindah['Fitur']}: "
                f"{naik_turun} {abs(pindah['Selisih']):.2f} poin "
                f"(peringkat {int(pindah['Peringkat_sebelumnya'])} "
                f"menjadi {int(pindah['Peringkat'])})."
            )
        else:
            kalimat += (
                " Tidak ada variabel eksternal yang berubah lebih "
                "dari 0.1 poin."
            )
        poin.append(kalimat)

    # ---- tabel variabel eksternal -------------------------------
    baris = []
    for _, r in ekst_urut.iterrows():
        isi = {
            "Variabel": r["Fitur"],
            "Kelompok": r["Kelompok"],
            "Importance (%)": f"{r['Persen']:.2f}",
            f"Peringkat (dari {n_fitur})": str(int(r["Peringkat"])),
            "Kontribusi": _kategori(r["Persen"]),
        }
        if delta is not None:
            isi[f"Selisih vs H+{horizon - 1} (poin)"] = (
                f"{delta[r['Fitur']]:+.2f}"
            )
        baris.append(isi)

    return {"poin": poin, "tabel": pd.DataFrame(baris)}


def ringkasan_antar_horizon(data):
    """
    Ringkasan seluruh horizon.

    data: {horizon: DataFrame importance}. Mengembalikan teks,
    tabel variabel eksternal, dan data untuk grafik.
    """
    horizons = sorted(data)
    siap = {h: siapkan_importance(data[h]) for h in horizons}

    h_awal, h_akhir = horizons[0], horizons[-1]

    ekst_total = {h: float(_eksternal(siap[h])["Persen"].sum())
                  for h in horizons}
    lag_total = {h: _total_lag(siap[h]) for h in horizons}

    # ---- data grafik --------------------------------------------
    df_stack = pd.DataFrame([
        {"Horizon": f"H+{h}", "Kelompok": nama, "Persen": nilai}
        for h in horizons
        for nama, nilai in (
            (NAMA_LAG, lag_total[h]),
            ("Variabel eksternal", ekst_total[h]),
        )
    ])

    df_eksternal = pd.DataFrame([
        {"Horizon": f"H+{h}", "Variabel": r["Fitur"],
         "Persen": r["Persen"]}
        for h in horizons
        for _, r in _eksternal(siap[h]).iterrows()
    ])

    lebar = df_eksternal.pivot(
        index="Variabel", columns="Horizon", values="Persen"
    )
    lebar = lebar[[f"H+{h}" for h in horizons]]
    lebar["Rata-rata"] = lebar.mean(axis=1)
    lebar = lebar.sort_values("Rata-rata", ascending=False)

    tabel = lebar.map(lambda x: f"{x:.2f}").reset_index()

    # ---- teks ----------------------------------------------------
    poin = []

    selisih = ekst_total[h_akhir] - ekst_total[h_awal]
    kalimat = (
        f"**Total kontribusi variabel eksternal** bergerak dari "
        f"{ekst_total[h_awal]:.2f}% (H+{h_awal}) menjadi "
        f"{ekst_total[h_akhir]:.2f}% (H+{h_akhir})"
    )
    if abs(selisih) < 1:
        kalimat += ", relatif stabil di semua horizon."
    elif selisih > 0:
        puncak = max(ekst_total, key=ekst_total.get)
        if puncak != h_akhir:
            kalimat += (
                f", dengan puncak {ekst_total[puncak]:.2f}% pada "
                f"H+{puncak}"
            )
        kalimat += (
            f". Secara keseluruhan naik {selisih:.2f} poin, sementara kontribusi riwayat "
            f"harga nikel turun dari {lag_total[h_awal]:.2f}% menjadi "
            f"{lag_total[h_akhir]:.2f}%. Pola ini sejalan dengan dugaan "
            "bahwa pada horizon yang lebih jauh, harga nikel terbaru "
            "kurang informatif sehingga model sedikit lebih bergantung "
            "pada variabel pasar lain. Namun selisihnya kecil dan "
            "berasal dari satu model per horizon, jadi belum cukup "
            "untuk disimpulkan sebagai pola yang pasti."
        )
    else:
        kalimat += (
            f", turun {abs(selisih):.2f} poin, sementara kontribusi "
            f"riwayat harga nikel naik dari {lag_total[h_awal]:.2f}% "
            f"menjadi {lag_total[h_akhir]:.2f}%."
        )
    poin.append(kalimat)

    teratas = {
        h: _eksternal(siap[h]).sort_values(
            "Persen", ascending=False
        ).iloc[0]["Fitur"]
        for h in horizons
    }
    if len(set(teratas.values())) == 1:
        nama = next(iter(teratas.values()))
        poin.append(
            f"**Variabel eksternal teratas konsisten:** {nama} berada "
            f"di posisi pertama di antara variabel eksternal pada "
            f"seluruh horizon (H+{h_awal} sampai H+{h_akhir})."
        )
    else:
        rincian = _daftar(f"H+{h}: {n}" for h, n in teratas.items())
        poin.append(
            f"**Variabel eksternal teratas berbeda antar horizon:** "
            f"{rincian}."
        )

    tiga = lebar.head(3)
    poin.append(
        "**Tiga variabel eksternal dengan rata-rata tertinggi:** "
        + _daftar(
            f"{nama} ({nilai:.2f}%)"
            for nama, nilai in tiga["Rata-rata"].items()
        )
        + "."
    )

    perubahan = lebar[f"H+{h_akhir}"] - lebar[f"H+{h_awal}"]
    naik = perubahan.idxmax()
    turun = perubahan.idxmin()
    bagian = []
    if perubahan[naik] >= 0.1:
        bagian.append(
            f"kenaikan terbesar dari H+{h_awal} ke H+{h_akhir} pada "
            f"{naik} ({lebar.at[naik, f'H+{h_awal}']:.2f}% menjadi "
            f"{lebar.at[naik, f'H+{h_akhir}']:.2f}%)"
        )
    if perubahan[turun] <= -0.1:
        bagian.append(
            f"penurunan terbesar pada {turun} "
            f"({lebar.at[turun, f'H+{h_awal}']:.2f}% menjadi "
            f"{lebar.at[turun, f'H+{h_akhir}']:.2f}%)"
        )
    if bagian:
        poin.append("**Perubahan antar horizon:** " + "; ".join(bagian) + ".")

    selalu_kecil = lebar.drop(columns="Rata-rata")
    selalu_kecil = selalu_kecil[
        (selalu_kecil.round(2) < 1).all(axis=1)
    ].index.tolist()
    if selalu_kecil:
        poin.append(
            f"**Kontribusi selalu di bawah 1%** pada semua horizon: "
            f"{_daftar(selalu_kecil)}."
        )

    return {
        "poin": poin,
        "tabel_eksternal": tabel,
        "df_stack": df_stack,
        "df_eksternal": df_eksternal,
    }
