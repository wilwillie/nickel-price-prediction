import hmac
import json
import os
import time

import pandas as pd
import streamlit as st

import komponen
import training as T
from shared import DATA_DIR, HORIZONS, SCHEMES, clear_model_caches

THROTTLE_FILE = DATA_DIR / ".admin_throttle.json"
MAKS_GAGAL = 5          # percobaan salah berturut-turut
DURASI_KUNCI = 300      # detik, berlaku untuk semua sesi
SESI_MAKS_IDLE = 3600   # detik tanpa aktivitas sebelum sesi berakhir
PASSWORD_CONTOH = "ganti-dengan-password-anda"


# ==================================================
# AUTENTIKASI
# ==================================================

def _password_admin():
    try:
        nilai = st.secrets.get("admin_password")
    except Exception:
        nilai = None

    nilai = nilai or os.environ.get("ADMIN_PASSWORD")
    return str(nilai) if nilai else None


def _baca_throttle():
    try:
        with open(THROTTLE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"gagal": 0, "terkunci_sampai": 0}


def _tulis_throttle(data):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(THROTTLE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass


def _sisa_kunci():
    return max(0.0, _baca_throttle().get("terkunci_sampai", 0) - time.time())


def _catat_gagal():
    data = _baca_throttle()
    data["gagal"] = data.get("gagal", 0) + 1

    if data["gagal"] >= MAKS_GAGAL:
        data["gagal"] = 0
        data["terkunci_sampai"] = time.time() + DURASI_KUNCI

    _tulis_throttle(data)
    return data


def _reset_throttle():
    _tulis_throttle({"gagal": 0, "terkunci_sampai": 0})


def _sudah_login():
    terakhir = st.session_state.get("admin_aktif")

    if terakhir is None:
        return False

    if time.time() - terakhir > SESI_MAKS_IDLE:
        st.session_state.pop("admin_aktif", None)
        return False

    st.session_state.admin_aktif = time.time()
    return True


def _tampilkan_login():
    st.title("Admin")

    st.write(
        "Halaman ini khusus admin untuk memperbarui model final. "
        "Masukkan password untuk melanjutkan."
    )

    password = _password_admin()

    if password is None or password == PASSWORD_CONTOH:
        st.error(
            "Password admin belum dikonfigurasi. Salin "
            "`.streamlit/secrets.toml.example` menjadi "
            "`.streamlit/secrets.toml`, lalu isi `admin_password` "
            "dengan password Anda (atau set variabel lingkungan "
            "`ADMIN_PASSWORD`). Setelah itu jalankan ulang aplikasi."
        )
        return

    sisa = _sisa_kunci()
    if sisa > 0:
        st.error(
            "Terlalu banyak percobaan yang salah. Coba lagi dalam "
            f"sekitar {int(sisa // 60) + 1} menit."
        )
        return

    with st.form("form_login_admin"):
        isian = st.text_input("Password admin", type="password")
        kirim = st.form_submit_button("Masuk")

    if not kirim:
        return

    if hmac.compare_digest(isian.encode("utf-8"), password.encode("utf-8")):
        _reset_throttle()
        st.session_state.admin_aktif = time.time()
        st.rerun()

    data = _catat_gagal()
    if data.get("terkunci_sampai", 0) > time.time():
        st.error(
            "Password salah. Percobaan dikunci sementara selama "
            f"{DURASI_KUNCI // 60} menit."
        )
    else:
        sisa_coba = MAKS_GAGAL - data["gagal"]
        st.error(f"Password salah. Sisa percobaan: {sisa_coba}.")


# ==================================================
# PESAN SEMENTARA (bertahan satu kali rerun)
# ==================================================

def _flash(jenis, pesan):
    st.session_state.admin_flash = (jenis, pesan)


def _tampilkan_flash():
    flash = st.session_state.pop("admin_flash", None)
    if flash:
        jenis, pesan = flash
        getattr(st, jenis)(pesan)


# ==================================================
# HALAMAN: UPDATE MODEL
# ==================================================

def _bagian_model_final(info):
    st.markdown("### 1. Model final saat ini")

    st.caption(komponen.teks_versi(info))
    st.table(komponen.tabel_final_terformat(info))


def _bagian_data():
    st.markdown("### 2. Data pelatihan")

    ringkas = T.ringkasan_data()
    kolom = st.columns(4)
    kolom[0].metric("Data dasar", f"{ringkas['n_dasar']:,}")
    kolom[1].metric("Data tambahan", f"{ringkas['n_tambahan']:,}")
    kolom[2].metric("Total data", f"{ringkas['n_total']:,}")
    kolom[3].metric(
        "Tanggal data terakhir",
        f"{ringkas['tanggal_akhir']:%d-%m-%Y}",
    )

    st.caption(
        "Pelatihan memakai hyperparameter hasil tuning awal "
        "(data/parameter_terbaik.json); pencarian grid tidak diulang. "
        "Jika data bertambah banyak, pertimbangkan tuning ulang lewat "
        "notebook."
    )

    if st.button(
        "Latih ulang model kandidat dengan semua data",
        key="admin_latih_ulang",
    ):
        with st.spinner("Melatih 15 model (3 skema × 5 horizon)..."):
            try:
                T.latih_semua_skema()
            except Exception as e:
                st.error(f"Pelatihan gagal: {e}")
            else:
                _flash("success", "Model kandidat berhasil dilatih ulang.")
                st.rerun()


def _bagian_kandidat(info):
    st.markdown("### 3. Evaluasi model kandidat")

    hasil, meta = T.muat_hasil_kandidat()

    if hasil is None:
        st.info(
            "Belum ada model kandidat. Klik tombol latih ulang di atas, "
            "atau tunggu pengguna menambah data lewat halaman Validation."
        )
        return None

    usang = T.kandidat_usang(meta)

    st.caption(komponen.teks_kandidat(meta))

    if usang:
        st.warning(
            "Data berubah sejak kandidat ini dilatih (misalnya data "
            "tambahan dihapus). Latih ulang kandidat sebelum "
            "menjadikannya model final."
        )

    st.table(komponen.tabel_evaluasi_terformat(hasil))
    st.caption(komponen.CATATAN_EVALUASI)

    return None if usang else (hasil, meta)


def _bagian_pilih_final(info, hasil, meta):
    st.markdown("### 4. Tentukan model final")

    st.write(
        "Pilih skema untuk setiap horizon. Pilihan awal mengikuti "
        "rancangan: skema dengan MAE validasi terendah pada tuning "
        "di notebook (80:20 untuk H+1 sampai H+4, 75:25 untuk H+5). "
        "Metrik pada tabel di bawah dihitung pada data uji dan hanya "
        "untuk pelaporan, bukan dasar pemilihan skema."
    )

    rekomendasi = T.rekomendasi_skema()
    opsi = list(SCHEMES)
    kolom = st.columns(len(HORIZONS))
    pilihan = {}

    for col, h in zip(kolom, HORIZONS):
        saat_ini = info["horizon"].get(str(h), {}).get("skema", "-")

        with col:
            pilihan[h] = st.selectbox(
                f"Skema H+{h}",
                opsi,
                index=opsi.index(rekomendasi[h]),
                key=f"admin_skema_{h}_{meta['dilatih_pada']}",
            )
            st.caption(f"Saat ini: {saat_ini}")

    ringkasan = []
    for h in HORIZONS:
        saat_ini = info["horizon"].get(str(h), {}).get("skema", "-")
        baris = hasil[
            (hasil["Horizon"] == h) & (hasil["Skema"] == pilihan[h])
        ].iloc[0]

        ringkasan.append({
            "Horizon": f"H+{h}",
            "Skema saat ini": saat_ini,
            "Skema terpilih": pilihan[h],
            "MAE kandidat": f"{baris['MAE']:,.2f}",
            "Sesuai rancangan": (
                "Ya" if pilihan[h] == rekomendasi[h] else "Tidak"
            ),
            "Perubahan": (
                "Skema diganti" if saat_ini != pilihan[h]
                else "Skema sama (model dilatih ulang)"
            ),
        })

    st.table(pd.DataFrame(ringkasan))

    setuju = st.checkbox(
        "Saya memahami model final akan diganti. Versi sebelumnya "
        "otomatis dicadangkan dan dapat dipulihkan.",
        key=f"admin_setuju_{meta['dilatih_pada']}",
    )

    if st.button(
        "Terapkan sebagai model final",
        key="admin_terapkan",
        disabled=not setuju,
    ):
        try:
            baru = T.jadikan_model_final(
                pilihan, "Diperbarui oleh Admin."
            )
        except Exception as e:
            st.error(f"Gagal mengganti model final: {e}")
        else:
            clear_model_caches()
            _flash(
                "success",
                f"Model final diperbarui ke versi {baru['versi']}. "
                "Halaman Prediction dan Validation kini memakai model "
                "yang baru.",
            )
            st.rerun()


def _bagian_riwayat():
    st.markdown("### 5. Riwayat versi dan pemulihan")

    riwayat = T.daftar_riwayat()

    if not riwayat:
        st.caption(
            "Belum ada cadangan. Cadangan dibuat otomatis setiap kali "
            "model final diganti."
        )
        return

    st.caption(
        "Setiap cadangan adalah model final sebelum penggantian."
    )

    st.table(pd.DataFrame([
        {
            "Cadangan": r["nama"],
            "Versi": r["versi"],
            "Diperbarui": komponen.fmt_waktu(r["diperbarui_pada"]),
            "Jumlah data": (
                f"{r['n_data_total']:,}" if r["n_data_total"] else "-"
            ),
            **{f"H+{h}": r["skema"].get(h, "-") for h in HORIZONS},
        }
        for r in riwayat
    ]))

    nama = st.selectbox(
        "Pilih cadangan",
        [r["nama"] for r in riwayat],
        key="admin_pilih_riwayat",
    )
    setuju = st.checkbox(
        "Saya ingin memulihkan model final ke cadangan ini.",
        key="admin_setuju_pulih",
    )

    if st.button(
        "Pulihkan cadangan terpilih",
        key="admin_pulihkan",
        disabled=not setuju,
    ):
        try:
            info = T.pulihkan_riwayat(nama)
        except Exception as e:
            st.error(f"Gagal memulihkan: {e}")
        else:
            clear_model_caches()
            _flash(
                "success",
                f"Model final dipulihkan dari cadangan {nama} "
                f"(sekarang versi {info['versi']}).",
            )
            st.rerun()


def _halaman_update_model():
    st.subheader("Update Model")

    st.write(
        "Model kandidat dilatih otomatis ketika pengguna menambah data "
        "di halaman Validation, atau dapat dilatih ulang dari sini. "
        "Kandidat tidak memengaruhi model final sampai Anda "
        "menerapkannya."
    )

    info = T.muat_model_info()

    _bagian_model_final(info)
    st.divider()
    _bagian_data()
    st.divider()

    kandidat = _bagian_kandidat(info)

    if kandidat is not None:
        st.divider()
        _bagian_pilih_final(info, *kandidat)

    st.divider()
    _bagian_riwayat()


# ==================================================
# HALAMAN: DATA TAMBAHAN
# ==================================================

def _halaman_data_tambahan():
    st.subheader("Data Tambahan")

    st.write(
        "Data yang ditambahkan pengguna dari halaman Validation. "
        "Hapus baris yang salah atau tidak layak. Setelah data berubah, "
        "latih ulang model kandidat di halaman Update Model."
    )

    tambahan = T.baca_tambahan()

    if tambahan.empty:
        st.info("Belum ada data tambahan.")
    else:
        tampil = tambahan.copy()
        tampil["date"] = tampil["date"].dt.strftime("%Y-%m-%d")
        st.dataframe(
            tampil,
            hide_index=True,
            use_container_width=True,
            height=min(400, 60 + 35 * len(tampil)),
        )

        terpilih = st.multiselect(
            "Pilih tanggal yang akan dihapus",
            options=tampil["date"].tolist(),
            key="admin_hapus_tanggal",
        )
        setuju = st.checkbox(
            "Saya yakin ingin menghapus data terpilih.",
            key="admin_setuju_hapus",
        )

        if st.button(
            "Hapus data terpilih",
            key="admin_hapus",
            disabled=not (terpilih and setuju),
        ):
            try:
                jumlah = T.hapus_data_tambahan(terpilih)
            except Exception as e:
                st.error(f"Gagal menghapus: {e}")
            else:
                _flash(
                    "success",
                    f"{jumlah} baris data tambahan dihapus. Latih ulang "
                    "model kandidat agar sesuai dengan data terbaru.",
                )
                st.session_state.pop("admin_hapus_tanggal", None)
                st.session_state.pop("admin_setuju_hapus", None)
                st.rerun()

    st.divider()
    st.download_button(
        "Unduh dataset gabungan (CSV)",
        data=T.dataset_gabungan_csv(),
        file_name="dataset_gabungan.csv",
        mime="text/csv",
    )
    st.caption(
        "Dataset gabungan berisi data dasar dan data tambahan beserta "
        "lag harga nikel. Simpan salinannya jika Anda ingin "
        "memperbarui dataset di notebook."
    )


# ==================================================
# RENDER
# ==================================================

def render():
    if not _sudah_login():
        _tampilkan_login()
        return

    judul, keluar = st.columns([5, 1])

    with judul:
        st.title("Dashboard Admin")

    with keluar:
        if st.button("Keluar", key="admin_keluar"):
            st.session_state.pop("admin_aktif", None)
            st.rerun()

    halaman = st.radio(
        "Halaman admin",
        ["Update Model", "Data Tambahan"],
        horizontal=True,
        key="admin_halaman",
        label_visibility="collapsed",
    )

    _tampilkan_flash()
    st.divider()

    if halaman == "Update Model":
        _halaman_update_model()
    else:
        _halaman_data_tambahan()