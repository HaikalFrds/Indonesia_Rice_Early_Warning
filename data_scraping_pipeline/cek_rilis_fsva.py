"""Cek apakah FSVA edisi baru sudah rilis, dan apakah semua sumber data bisa dibuka dari mesin ini.

Hanya membaca: tidak mengubah dataset, ramalan, atau website. Dijalankan di GitHub Actions
(.github/workflows/cek-rilis-fsva.yml) untuk tahu apakah situs sumber menerima server GitHub.
"""
import csv
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "data" / "processed" / "dataset_gabungan_kabupaten.csv"
UA = {"User-Agent": "Mozilla/5.0"}
JUMLAH_DAERAH = 514


def edisi_terakhir() -> int:
    """Edisi FSVA terbaru yang sudah ada di dataset."""
    with open(DATASET, encoding="utf-8") as f:
        return max(int(r["tahun"]) for r in csv.DictReader(f) if r["ncpr_metode_baru"])


def ncpr_terisi(tahun: int) -> int:
    """Jumlah daerah yang NCPR-nya sudah terisi di peta FSVA; 0 berarti edisi itu belum rilis."""
    r = requests.get(f"https://fsva.badanpangan.go.id/api/map-data.php?year={tahun}&level=1&code=62", headers=UA, timeout=180)
    r.raise_for_status()
    daerah = [g["properties"] for g in r.json()["vector"]["objects"]["62"]["geometries"]]
    assert len(daerah) == JUMLAH_DAERAH, f"jumlah daerah {len(daerah)}, seharusnya {JUMLAH_DAERAH}"
    return sum(((d.get("indicators") or {}).get("1") or {}).get("value") is not None for d in daerah)


def cek_fsva(edisi: int) -> str:
    lama, baru = ncpr_terisi(edisi), ncpr_terisi(edisi + 1)
    assert lama == JUMLAH_DAERAH, f"FSVA {edisi} hanya terisi {lama}"   # edisi lama wajib lengkap, kalau tidak berarti format situs berubah
    status = "SUDAH RILIS" if baru == JUMLAH_DAERAH else "belum rilis" if baru == 0 else "baru terisi sebagian"
    return f"FSVA {edisi} terisi {lama}, FSVA {edisi + 1} terisi {baru}: {status}"


def cek_bdsp(edisi: int) -> str:
    """Panen padi bulanan Jawa Tengah."""
    form = {"subsektorcd": "01", "level": "03", "prov": "33", "kab": "00", "komoditas": "01059",
            "indikator": "0104", "satuan": "20", "tahun": str(edisi)}
    r = requests.post("https://bdsp2.pertanian.go.id/bdsp/id/bulanan/result", data=form, headers=UA, timeout=120)
    r.raise_for_status()
    n = len(re.findall(r"<td>\d+</td>\s*<td>[^<]+</td>", r.text))
    assert n >= 35, f"hanya {n} baris"   # Jawa Tengah punya 35 kabupaten/kota
    return f"panen bulanan {edisi} Jawa Tengah, {n} baris"


def cek_bps(_) -> str:
    """Tanpa API key, jadi hanya memastikan server BPS menjawab."""
    r = requests.get("https://webapi.bps.go.id/v1/api/domain/type/all/key/tes/", headers=UA, timeout=60)
    assert "status" in r.json(), "jawaban tidak dikenali"
    return "server menjawab (belum memakai API key)"


def cek_pihps(_) -> str:
    sesi, dasar = requests.Session(), "https://www.bi.go.id/hargapangan"
    halaman = f"{dasar}/TabelHarga/PasarTradisionalDaerah"
    sesi.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
                         "X-Requested-With": "XMLHttpRequest", "Accept": "application/json", "Referer": halaman})
    sesi.get(halaman, timeout=60)
    n = len(sesi.get(f"{dasar}/WebSite/TabelHarga/GetRefProvince", timeout=60).json()["data"])
    assert n >= 34, f"hanya {n} provinsi"
    return f"{n} provinsi"


def cek_nasa(_) -> str:
    akhir = date.today() - timedelta(days=30)
    p = {"parameters": "PRECTOTCORR,T2M", "community": "AG", "longitude": 110.2, "latitude": -7.0, "format": "JSON",
         "start": f"{akhir - timedelta(days=6):%Y%m%d}", "end": f"{akhir:%Y%m%d}"}
    r = requests.get("https://power.larc.nasa.gov/api/temporal/daily/point", params=p, timeout=120)
    r.raise_for_status()
    return f"{len(r.json()['properties']['parameter']['T2M'])} hari data"


def cek_noaa(_) -> str:
    r = requests.get("https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt", timeout=60)
    r.raise_for_status()
    musim, tahun, *_rest = r.text.strip().splitlines()[-1].split()
    return f"ONI terakhir {musim} {tahun}"


SUMBER = {"FSVA (Bapanas)": cek_fsva, "BDSP (Kementan)": cek_bdsp, "BPS": cek_bps,
          "PIHPS (Bank Indonesia)": cek_pihps, "NASA POWER": cek_nasa, "NOAA": cek_noaa}


def main() -> int:
    edisi, gagal = edisi_terakhir(), 0
    ringkasan = os.environ.get("GITHUB_STEP_SUMMARY")
    tabel = ["| Sumber | Hasil | Keterangan |", "|---|---|---|"]
    for nama, cek in SUMBER.items():
        try:
            hasil, ket = "OK", cek(edisi)
        except Exception as e:   # satu sumber gagal tidak boleh menghentikan pengecekan sumber lain
            hasil, ket, gagal = "GAGAL", f"{type(e).__name__}: {str(e)[:300]}".replace("|", "/").replace("\n", " "), gagal + 1
        tabel.append(f"| {nama} | {hasil} | {ket} |")
        print(f"{hasil:5} {nama}: {ket}", flush=True)
        if ringkasan:   # anotasi bisa dibaca tanpa login, log tidak
            print(f"::{'notice' if hasil == 'OK' else 'error'} title={nama}::{hasil} - {ket}", flush=True)
    if ringkasan:
        Path(ringkasan).write_text("\n".join(tabel) + "\n", encoding="utf-8")
    return int(gagal > 0)


if __name__ == "__main__":
    sys.exit(main())
