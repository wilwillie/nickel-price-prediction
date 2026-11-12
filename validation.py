import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

import analysis as A
import komponen
import training as T
from shared import EXTERNAL_FEATURES, HORIZONS, MODEL_DIR, TARGET


def _tata_letak_grafik(fig, **tambahan):
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#F1F6F7"),
        **tambahan,
    )
    return fig


def _bagian_model_final():
    st.subheader("Model Final Saat Ini")

    info = T.muat_model_info()

    st.caption(komponen.teks_versi(info))
    st.table(komponen.tabel_final_terformat(info))
    st.caption(
        "Metrik dihitung pada seluruh data uji tiap horizon. "
        "Penggantian model final hanya dapat dilakukan oleh admin."
    )


def _bagian_ringkasan_antar_horizon(importance_data):
    st.subheader("Ringkasan Antar Horizon")

    ringkasan = A.ringkasan_antar_horizon(importance_data)

    for poin in ringkasan["poin"]:
        st.markdown(f"- {poin}")

    fig_stack = px.bar(
        ringkasan["df_stack"],
        x="Horizon",
        y="Persen",
        color="Kelompok",
        barmode="stack",
        text="Persen",
        title="Komposisi Feature Importance per Horizon",
        labels={"Persen": "Kontribusi (%)", "Kelompok": "Kelompok"},
        color_discrete_map={
            A.NAMA_LAG: "#69C2C7",
            "Variabel eksternal": "#FFD166",
        },
    )
    fig_stack.update_traces(
        texttemplate="%{y:.2f}%",
        textposition="inside",
        textfont=dict(color="#101B21"),
    )
    _tata_letak_grafik(fig_stack)
    st.plotly_chart(fig_stack, use_container_width=True)

    fig_ekst = px.bar(
        ringkasan["df_eksternal"],
        x="Horizon",
        y="Persen",
        color="Variabel",
        barmode="group",
        title="Kontribusi Tiap Variabel Eksternal per Horizon",
        labels={"Persen": "Kontribusi (%)"},
    )
    fig_ekst.update_traces(
        hovertemplate=(
            "%{fullData.name}<br>%{x}: %{y:.2f}%<extra></extra>"
        )
    )
    _tata_letak_grafik(fig_ekst)
    st.plotly_chart(fig_ekst, use_container_width=True)

    st.markdown("**Importance variabel eksternal (%) pada setiap horizon**")
    st.table(ringkasan["tabel_eksternal"])


def _bagian_hasil_kandidat():
    st.markdown("#### Hasil Pelatihan Model Kandidat")

    hasil, meta = T.muat_hasil_kandidat()

    if hasil is None:
        st.caption("Belum ada pelatihan model kandidat.")
        return

    st.caption(komponen.teks_kandidat(meta))

    if T.kandidat_usang(meta):
        st.warning(
            "Data berubah sejak pelatihan terakhir, sehingga hasil di "
            "bawah belum mencerminkan data terbaru."
        )

    st.table(komponen.tabel_evaluasi_terformat(hasil))
    st.caption(komponen.CATATAN_EVALUASI)

    st.info(
        "Model final belum berubah. Penggantian model final hanya dapat "
        "dilakukan admin melalui halaman Admin → Update Model."
    )


def _bagian_tambah_data():
    st.divider()
    st.subheader("Tambah Data Baru")

    ringkas = T.ringkasan_data()

    st.write(
        "Tambahkan data pengamatan terbaru untuk memperbarui model. "
        "Setiap penyimpanan akan melatih 15 model kandidat (skema "
        "70:30, 75:25, dan 80:20 untuk horizon H+1 sampai H+5) "
        "menggunakan seluruh data. Model final yang dipakai halaman "
        "Prediction tidak berubah sampai admin menerapkannya."
    )

    kolom = st.columns(3)
    kolom[0].metric("Total data", f"{ringkas['n_total']:,}")
    kolom[1].metric("Data tambahan", f"{ringkas['n_tambahan']:,}")
    kolom[2].metric(
        "Tanggal data terakhir", f"{ringkas['tanggal_akhir']:%d-%m-%Y}"
    )

    st.caption(
        "Isi satu baris untuk setiap hari perdagangan, dimulai dari "
        "tanggal setelah data terakhir (format tanggal YYYY-MM-DD). "
        "Tambah baris dengan ikon + di kanan atas tabel atau dengan "
        "mengisi baris kosong di bagian bawah. Lag harga nikel (H-1 "
        "sampai H-3) dihitung otomatis. Sumber data ada pada panduan "
        "di halaman Prediction."
    )

    sukses = st.session_state.pop("tambah_sukses", None)
    if sukses:
        st.success(sukses)

    versi = st.session_state.get("tambah_versi", 0)

    template = pd.DataFrame({
        "date": pd.Series(dtype="object"),
        TARGET: pd.Series(dtype="float64"),
        **{f: pd.Series(dtype="float64") for f in EXTERNAL_FEATURES},
    })

    def angka(label, format_angka, bantuan):
        return st.column_config.NumberColumn(
            label, format=format_angka, help=bantuan
        )

    konfigurasi = {
        "date": st.column_config.TextColumn(
            "Tanggal (YYYY-MM-DD)",
            help=(
                "Hari perdagangan setelah tanggal data terakhir, "
                "format YYYY-MM-DD, contoh 2026-10-12."
            ),
            validate=r"^\d{4}-\d{2}-\d{2}$",
        ),
        TARGET: angka(
            "Nickel Price (USD/ton)", "%.2f",
            "LME Nickel Price: harga Cash-Settlement nikel pada tanggal tersebut.",
        ),
        "LME Nickel Stock": angka(
            "Nickel Stock (ton)", "%.0f", "LME Nickel Stock: stok nikel LME."
        ),
        "LME Aluminium Price": angka(
            "Aluminium (USD/ton)", "%.2f",
            "LME Aluminium Price: Cash-Settlement aluminium.",
        ),
        "LME Copper Price": angka(
            "Copper (USD/ton)", "%.2f",
            "LME Copper Price: Cash-Settlement tembaga.",
        ),
        "LME Zinc Price": angka(
            "Zinc (USD/ton)", "%.2f",
            "LME Zinc Price: Cash-Settlement seng.",
        ),
        "Iron Ore Price": angka(
            "Iron Ore (USD/ton)", "%.2f",
            "Iron Ore Price: harga penutupan bijih besi.",
        ),
        "Dollar Index": angka("Dollar Index", "%.4f", "Indeks dolar AS."),
        "WTI Price": angka(
            "WTI (USD/barrel)", "%.2f",
            "WTI Price: harga minyak WTI. Nilai negatif diperbolehkan.",
        ),
    }

    isian = st.data_editor(
        template,
        num_rows="dynamic",
        column_config=konfigurasi,
        hide_index=True,
        use_container_width=True,
        key=f"editor_tambah_{versi}",
    )

    ada_isi = isian is not None and len(isian.dropna(how="all")) > 0

    galat, peringatan, bersih = T.periksa_baris_baru(isian)

    for pesan in galat:
        st.error(pesan)

    for pesan in peringatan:
        st.warning(pesan)

    konfirmasi = False
    if peringatan:
        konfirmasi = st.checkbox(
            "Saya sudah memeriksa peringatan di atas dan data ini benar.",
            key=f"tambah_konfirmasi_{versi}",
        )

    if ada_isi and not galat:
        with st.expander(
            f"Pratinjau {len(bersih)} baris dan lag yang dihitung otomatis"
        ):
            pratinjau = bersih[
                ["date", TARGET,
                 "LME Nickel Price Lag 1",
                 "LME Nickel Price Lag 2",
                 "LME Nickel Price Lag 3"]
            ].copy()
            pratinjau["date"] = pratinjau["date"].dt.strftime("%Y-%m-%d")
            st.table(pratinjau)

    simpan = st.button(
        "Simpan data & latih model baru",
        key="tambah_simpan",
        disabled=(
            not ada_isi
            or bool(galat)
            or (bool(peringatan) and not konfirmasi)
        ),
    )

    if simpan:
        with st.spinner(
            "Menyimpan data dan melatih 15 model kandidat..."
        ):
            try:
                baru, _, _ = T.tambah_dan_latih(
                    isian, konfirmasi_peringatan=konfirmasi
                )
            except T.DataTidakValid as e:
                for pesan in e.pesan:
                    st.error(pesan)
            except TimeoutError as e:
                st.error(str(e))
            except Exception as e:
                st.error(
                    "Penyimpanan atau pelatihan gagal. Data tidak "
                    "diubah. Hubungi admin bila masalah berlanjut."
                )
                st.exception(e)
            else:
                st.session_state.tambah_sukses = (
                    f"{len(baru)} baris data disimpan dan 15 model "
                    "kandidat berhasil dilatih."
                )
                st.session_state.tambah_versi = versi + 1
                st.rerun()

    st.divider()
    _bagian_hasil_kandidat()


def render():
    st.title("Evaluasi Model")

    st.write(
        "Pilih tanggal untuk membandingkan harga aktual dan "
        "prediksi. Metrik evaluasi ditampilkan berdasarkan hasil "
        "pengujian model final terpilih untuk masing-masing horizon."
    )

    st.caption(
        "Ingin menambahkan data terbaru? Lihat bagian Tambah Data Baru "
        "di bagian bawah halaman ini."
    )

    _bagian_model_final()

    st.divider()

    # ----------------------------------------------
    # MEMUAT DATA VALIDASI
    # ----------------------------------------------

    @st.cache_data
    def load_validation_data(path_string):
        return pd.read_csv(path_string)

    validation_data = {}
    importance_data = {}

    try:
        for horizon in HORIZONS:

            pred_path = (
                MODEL_DIR / f"validasi_horizon_{horizon}.csv"
            )

            importance_path = (
                MODEL_DIR
                / f"feature_importance_horizon_{horizon}.csv"
            )

            if not pred_path.exists():
                raise FileNotFoundError(
                    f"Data validasi tidak ditemukan: {pred_path}"
                )

            if not importance_path.exists():
                raise FileNotFoundError(
                    f"Feature importance tidak ditemukan: "
                    f"{importance_path}"
                )

            df = load_validation_data(str(pred_path))
            fi = load_validation_data(str(importance_path))

            required_columns = {
                "Tanggal", "Aktual", "Prediksi"
            }

            if not required_columns.issubset(df.columns):
                raise ValueError(
                    f"Kolom CSV validasi horizon {horizon} "
                    "harus mencakup Tanggal, Aktual, dan Prediksi."
                )

            if not {"Fitur", "Importance"}.issubset(fi.columns):
                raise ValueError(
                    f"Kolom feature importance horizon {horizon} "
                    "harus mencakup Fitur dan Importance."
                )

            df["Tanggal"] = pd.to_datetime(
                df["Tanggal"], errors="coerce"
            ).dt.normalize()

            df["Aktual"] = pd.to_numeric(
                df["Aktual"], errors="coerce"
            )

            df["Prediksi"] = pd.to_numeric(
                df["Prediksi"], errors="coerce"
            )

            df = df.dropna(
                subset=["Tanggal", "Aktual", "Prediksi"]
            )

            if df.empty:
                raise ValueError(
                    f"Tidak ada data valid untuk horizon {horizon}."
                )

            if df["Tanggal"].duplicated().any():
                raise ValueError(
                    f"Terdapat tanggal duplikat pada horizon {horizon}."
                )

            if not np.isfinite(
                df[["Aktual", "Prediksi"]].to_numpy()
            ).all():
                raise ValueError(
                    f"Ditemukan angka tidak valid pada horizon {horizon}."
                )

            validation_data[horizon] = df.sort_values(
                "Tanggal"
            ).reset_index(drop=True)

            fi["Importance"] = pd.to_numeric(
                fi["Importance"], errors="coerce"
            )
            fi = fi.dropna(
                subset=["Fitur", "Importance"]
            )

            importance_data[horizon] = fi.sort_values(
                "Importance", ascending=False
            )

    except Exception as e:
        st.error(
            "Data validasi belum siap atau gagal dimuat. "
            "Pastikan file CSV sudah diekspor dari notebook."
        )
        st.exception(e)
        st.stop()

    # ----------------------------------------------
    # PILIH TANGGAL
    # ----------------------------------------------

    tanggal_tersedia = None

    for horizon in HORIZONS:
        tanggal_horizon = set(
            validation_data[horizon]["Tanggal"]
        )

        if tanggal_tersedia is None:
            tanggal_tersedia = tanggal_horizon
        else:
            tanggal_tersedia &= tanggal_horizon

    tanggal_tersedia = sorted(tanggal_tersedia)

    if not tanggal_tersedia:
        st.error(
            "Tidak ada tanggal yang sama pada seluruh data uji. "
            "Periksa kembali penyelarasan tanggal target."
        )
        st.stop()

    tanggal_default = tanggal_tersedia[-1]

    tanggal_pilihan = st.date_input(
        "Tanggal evaluasi",
        value=tanggal_default.date(),
        min_value=tanggal_tersedia[0].date(),
        max_value=tanggal_tersedia[-1].date()
    )

    tanggal_pilihan = pd.Timestamp(
        tanggal_pilihan
    ).normalize()

    # Pastikan tanggal yang dipilih benar-benar tersedia.
    if tanggal_pilihan not in tanggal_tersedia:
        st.warning(
            "Tanggal tersebut tidak tersedia pada seluruh data uji. "
            "Pilih tanggal yang memiliki observasi untuk semua horizon."
        )
        st.stop()

    
    # ----------------------------------------------
    # GRAFIK AKTUAL VS PREDIKSI
    # ----------------------------------------------

    st.divider()
    st.subheader("Perbandingan Harga Aktual dan Prediksi")

    baris_grafik = []

    for horizon in HORIZONS:
        df = validation_data[horizon]

        baris = df.loc[
            df["Tanggal"] == tanggal_pilihan
        ]

        if baris.empty:
            continue

        aktual = float(baris.iloc[0]["Aktual"])
        prediksi = float(baris.iloc[0]["Prediksi"])

        baris_grafik.extend([
            {
                "Horizon": f"H+{horizon}",
                "Jenis": "Harga Aktual",
                "Harga": aktual,
            },
            {
                "Horizon": f"H+{horizon}",
                "Jenis": "Harga Prediksi",
                "Harga": prediksi,
            },
        ])

    df_grafik = pd.DataFrame(baris_grafik)

    fig_perbandingan = px.bar(
        df_grafik,
        x="Horizon",
        y="Harga",
        color="Jenis",
        barmode="group",
        text="Harga",
        title=(
            "Harga Aktual vs Prediksi (USD/ton) — "
            f"{tanggal_pilihan:%d-%m-%Y}"
        ),
        labels={
            "Horizon": "Horizon Prediksi",
            "Harga": "Harga Nikel",
            "Jenis": "Keterangan",
        },
    )

    # Format angka pada label batang: 2 angka desimal
    fig_perbandingan.update_traces(
        texttemplate="%{y:,.2f}",
        textposition="inside",
        hovertemplate=(
            "Keterangan: %{fullData.name}<br>"
            "Horizon Prediksi: %{x}<br>"
            "Harga Nikel: %{y:,.2f}"
            "<extra></extra>"
        ),
    )

    fig_perbandingan.update_layout(
        yaxis=dict(
            title="Harga Nikel",
            tickformat=",.2f",
        ),
        legend_title_text="Keterangan",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#F1F6F7"),
    )

    st.plotly_chart(
        fig_perbandingan,
        use_container_width=True,
    )

    # ----------------------------------------------
    # METRIK BERDASARKAN TANGGAL YANG DIPILIH
    # ----------------------------------------------

    st.divider()
    st.subheader("Metrik Evaluasi")

    st.caption(
        "Nilai di bawah dihitung ulang untuk tanggal yang dipilih, "
        "dengan membandingkan harga aktual dan prediksi pada setiap horizon. "
        "Karena hanya satu observasi per horizon yang dibandingkan, "
        "MAE dan RMSE akan sama dengan nilai kesalahan absolut, sedangkan "
        "R² tidak dapat dihitung secara bermakna dari satu observasi."
    )

    hasil_metrik_tanggal = []

    for horizon in HORIZONS:
        df_horizon = validation_data[horizon]
        baris = df_horizon.loc[
            df_horizon["Tanggal"] == tanggal_pilihan
        ]

        if baris.empty:
            continue

        aktual = float(baris.iloc[0]["Aktual"])
        prediksi = float(baris.iloc[0]["Prediksi"])
        error = aktual - prediksi
        error_absolut = abs(error)

        if aktual != 0:
            mape = error_absolut / abs(aktual) * 100
        else:
            mape = np.nan

        hasil_metrik_tanggal.append({
            "Horizon": f"H+{horizon}",
            "Tanggal": tanggal_pilihan.strftime("%d-%m-%Y"),
            "Aktual": aktual,
            "Prediksi": prediksi,
            "Error (Aktual - Prediksi)": error,
            "Absolute Error": error_absolut,
            "MAE": error_absolut,
            "RMSE": error_absolut,
            "MAPE (%)": mape,
            "R²": np.nan,
        })

    df_metrik_tanggal = pd.DataFrame(hasil_metrik_tanggal)

    cols = st.columns(len(HORIZONS))

    for col, horizon in zip(cols, HORIZONS):
        row_df = df_metrik_tanggal.loc[
            df_metrik_tanggal["Horizon"] == f"H+{horizon}"
        ]

        with col:
            st.markdown(f"**Horizon H+{horizon}**")

            if row_df.empty:
                st.warning("Tidak ada data pada tanggal ini.")
                continue

            row = row_df.iloc[0]
            st.metric("Harga Aktual (USD/ton)", f"{row['Aktual']:,.2f}")
            st.metric("Harga Prediksi (USD/ton)", f"{row['Prediksi']:,.2f}")
            st.metric("Absolute Error (USD/ton)", f"{row['Absolute Error']:,.2f}")

    with st.expander("Lihat tabel metrik pada tanggal terpilih"):

        st.dataframe(
            df_metrik_tanggal,
            column_config={
                "Aktual": st.column_config.NumberColumn(
                    "Aktual",
                    format="%.2f",
                ),
                "Prediksi": st.column_config.NumberColumn(
                    "Prediksi",
                    format="%.2f",
                ),
                "Error (Aktual - Prediksi)": st.column_config.NumberColumn(
                    "Error (Aktual - Prediksi)",
                    format="%.2f",
                ),
                "Absolute Error": st.column_config.NumberColumn(
                    "Absolute Error",
                    format="%.2f",
                ),
                "MAE": st.column_config.NumberColumn(
                    "MAE",
                    format="%.2f",
                ),
                "RMSE": st.column_config.NumberColumn(
                    "RMSE",
                    format="%.2f",
                ),
                "MAPE (%)": st.column_config.NumberColumn(
                    "MAPE (%)",
                    format="%.2f",
                ),
                "R²": st.column_config.NumberColumn(
                    "R²",
                    format="%.4f",
                ),
            },
            use_container_width=True,
            hide_index=True,
        )

    # ----------------------------------------------
    # FEATURE IMPORTANCE
    # ----------------------------------------------

    st.divider()
    st.subheader("Feature Importance")

    st.write(
        "Grafik menunjukkan tingkat kepentingan relatif setiap "
        "fitur menurut model final pada masing-masing horizon."
    )

    for horizon in HORIZONS:
        fi = importance_data[horizon].copy()

        fig_importance = px.bar(
            fi,
            x="Importance",
            y="Fitur",
            orientation="h",
            text="Importance",
            title=f"Feature Importance — Horizon H+{horizon}",
            labels={
                "Importance": "Feature Importance",
                "Fitur": "Variabel Prediktor",
            },
        )

        fig_importance.update_traces(
            texttemplate="%{x:.4f}",
            textposition="inside",
            insidetextanchor="end",
            textfont=dict(color="#FFFFFF"),
            hovertemplate=(
                "Feature Importance: %{x:.4f}<br>"
                "Variabel Prediktor: %{y}"
                "<extra></extra>"
            ),
        )

        fig_importance.update_layout(
            yaxis={"categoryorder": "total ascending"},
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#F1F6F7"),
            margin=dict(r=80),
        )

        st.plotly_chart(
            fig_importance,
            use_container_width=True
        )

        analisis = A.analisis_horizon(
            horizon,
            importance_data[horizon],
            importance_data.get(horizon - 1),
        )

        with st.container(border=True):
            st.markdown(f"**Analisis Horizon H+{horizon}**")

            for poin in analisis["poin"]:
                st.markdown(f"- {poin}")

            st.markdown("**Rincian variabel eksternal**")
            st.table(analisis["tabel"])

    st.caption(A.CATATAN_ANALISIS)

    st.divider()
    _bagian_ringkasan_antar_horizon(importance_data)

    _bagian_tambah_data()
